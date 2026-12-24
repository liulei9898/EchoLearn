"""语音对话流水线：音频 -> STT -> 对话大模型 -> TTS -> WAV。"""
from __future__ import annotations

import asyncio
import gc
import io
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from .config import AppConfig
from .keywords import KeywordMatcher
from .llm import ChatLLM
from .model_crypto import cleanup as cleanup_models
from .model_crypto import is_encrypted, prepare_model_path
from .sensitive import SensitiveFilter
from .stt import SAMPLE_RATE, SpeechRecognizer
from .tts import SpeechSynthesizer


def _to_mono(data: np.ndarray) -> np.ndarray:
    if data.ndim > 1:
        data = data.mean(axis=1)
    return data.astype(np.float32)


def _resample(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    if src_rate == dst_rate or data.size == 0:
        return data
    n_dst = int(round(data.size * dst_rate / src_rate))
    x_src = np.linspace(0.0, 1.0, num=data.size, endpoint=False)
    x_dst = np.linspace(0.0, 1.0, num=n_dst, endpoint=False)
    return np.interp(x_dst, x_src, data).astype(np.float32)


def decode_audio(data: bytes, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """解码客户端音频：支持 WAV 文件字节，或 16kHz 单声道 PCM16 裸流。"""
    if not data:
        return np.zeros(0, dtype=np.float32)
    if data[:4] == b"RIFF":
        import soundfile as sf

        audio, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        mono = _to_mono(audio)
        return _resample(mono, int(sr), SAMPLE_RATE)
    pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    return _resample(pcm, sample_rate, SAMPLE_RATE)


def _release_tts(tts) -> None:  # noqa: ANN001
    """释放语音模型占用的显存（CosyVoice 是 torch 模型，换引擎前必须主动清理）。"""
    if tts is None:
        return
    try:
        tts.model = None  # type: ignore[attr-defined]
    except Exception:
        pass
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


@dataclass
class ChatResult:
    session_id: str
    transcript: str
    reply: str
    wav: bytes
    sample_rate: int
    timings: Dict[str, float] = field(default_factory=dict)
    keywords: List[Dict[str, object]] = field(default_factory=list)
    moderation: Dict[str, object] = field(default_factory=dict)


class ConversationEngine:
    """多协议共用的一套推理流水线；会话上下文按 session_id 隔离。"""

    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        self.stt = SpeechRecognizer(cfg.stt)
        self.tts = self._load_tts(cfg)
        self.keywords = KeywordMatcher()  # assets/keywords.yaml：语音指令词
        self.sensitive = SensitiveFilter()  # assets/sensitive_words.yaml：敏感词过滤
        # 加密模型（.elmm）先解密到临时文件，llama.cpp 只看到临时明文
        self.llm = ChatLLM(replace(cfg.llm, model_path=prepare_model_path(cfg.llm.model_path)))
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._sessions_lock = threading.Lock()
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, cfg.server.max_audio_workers),
            thread_name_prefix="pipeline",
        )
        self._warmup()

    def _load_tts(self, cfg: AppConfig):
        """按配置选择 TTS 引擎；CosyVoice2 不可用时自动回退 Piper。"""
        if cfg.tts.engine.lower() == "cosyvoice2":
            try:
                return self._make_tts(cfg.tts)
            except Exception as exc:
                import traceback

                print(f"[tts] CosyVoice2 加载失败（{exc}），回退 Piper", flush=True)
                traceback.print_exc()
        return SpeechSynthesizer(cfg.tts)

    @staticmethod
    def _make_tts(tts_cfg):  # noqa: ANN001, ANN205
        """按配置创建 TTS 引擎（加载失败直接抛异常，由调用方决定是否回退）。"""
        if str(tts_cfg.engine).lower() == "cosyvoice2":
            from .tts_cosyvoice import CosyVoiceSynthesizer

            return CosyVoiceSynthesizer(tts_cfg)
        return SpeechSynthesizer(tts_cfg)

    def _warmup(self) -> None:
        t0 = time.perf_counter()
        try:
            self.stt.warmup()
            self.tts.synthesize_wav("你好")
            self.llm.warmup()
        except Exception:  # 预热失败不影响服务启动
            pass
        self.warmup_seconds = round(time.perf_counter() - t0, 2)
        print(f"[engine] 预热完成 {self.warmup_seconds}s", flush=True)

    # ------------------------------------------------------------------
    # 会话上下文
    # ------------------------------------------------------------------
    def _session(self, session_id: str) -> Dict[str, Any]:
        with self._sessions_lock:
            now = time.time()
            # 清理过期会话
            for sid in [s for s, v in self._sessions.items() if now - v["seen"] > self.cfg.server.session_ttl]:
                self._sessions.pop(sid, None)
            sess = self._sessions.get(session_id)
            if sess is None:
                sess = {"history": [], "seen": now, "lock": threading.Lock()}
                self._sessions[session_id] = sess
            sess["seen"] = now
            return sess

    def reset_session(self, session_id: str) -> None:
        with self._sessions_lock:
            self._sessions.pop(session_id, None)

    # ------------------------------------------------------------------
    # 推理流水线（在线程池中串行执行，避免显存竞争）
    # ------------------------------------------------------------------
    def _run_audio(self, session_id: str, audio: np.ndarray, voice: Optional[str] = None) -> ChatResult:
        sess = self._session(session_id)
        timings: Dict[str, float] = {}
        with sess["lock"]:
            t0 = time.perf_counter()
            transcript = self.stt.transcribe(audio)
            timings["stt"] = round(time.perf_counter() - t0, 3)
            if not transcript:
                timings["total"] = round(time.perf_counter() - t0, 3)
                return ChatResult(session_id, "", "", b"", self.tts.sample_rate, timings)

            transcript, in_hits, blocked = self.sensitive.check(transcript, "user")
            moderation: Dict[str, object] = {"input": in_hits, "output": []}
            if blocked:  # 输入命中且 mode=refuse：直接给固定话术，不调大模型
                reply = self.sensitive.refuse_reply
                timings["llm"] = 0.0
            else:
                reply, timings_llm = self._generate(sess, transcript)
                timings.update(timings_llm)
                reply, out_hits, out_blocked = self.sensitive.check(reply, "reply")
                moderation["output"] = out_hits
                if out_blocked:
                    reply = self.sensitive.refuse_reply
            keywords = self.match_keywords(transcript, reply)

            t2 = time.perf_counter()
            wav, sr = self.tts.synthesize_wav(reply, voice)
            timings["tts"] = round(time.perf_counter() - t2, 3)
            timings["total"] = round(time.perf_counter() - t0, 3)
            return ChatResult(session_id, transcript, reply, wav, sr, timings, keywords, moderation)

    def match_keywords(self, transcript: str = "", reply: str = "") -> List[Dict[str, object]]:
        """识别文本 + 回复文本里的关键词（用户说的优先，方便游戏侧先处理指令）。"""
        return self.keywords.match_many({"user": transcript, "reply": reply})

    def _remember(self, sess: Dict[str, Any], user_text: str, reply: str) -> None:
        sess["history"].append({"role": "user", "content": user_text})
        sess["history"].append({"role": "assistant", "content": reply})
        max_msgs = self.cfg.server.history_turns * 2
        if len(sess["history"]) > max_msgs:
            del sess["history"][: len(sess["history"]) - max_msgs]

    def _generate(self, sess: Dict[str, Any], user_text: str) -> tuple[str, Dict[str, float]]:
        t1 = time.perf_counter()
        reply = self.llm.complete(sess["history"], user_text)
        cost = round(time.perf_counter() - t1, 3)
        self._remember(sess, user_text, reply)
        return reply, {"llm": cost}

    # ------------------------------------------------------------------
    # 对外异步接口
    # ------------------------------------------------------------------
    async def chat_audio(self, session_id: str, audio_bytes: bytes, sample_rate: int = SAMPLE_RATE,
                        voice: Optional[str] = None) -> ChatResult:
        limit = self.cfg.server.max_audio_seconds
        if len(audio_bytes) > limit * sample_rate * 2 + 1024 * 1024:
            raise ValueError(f"音频超过 {limit} 秒上限")
        audio = decode_audio(audio_bytes, sample_rate)
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._run_audio, session_id, audio, voice)

    async def chat_text(self, session_id: str, text: str, voice: Optional[str] = None,
                        tts: bool = True) -> ChatResult:
        text = (text or "").strip()
        if not text:
            raise ValueError("text 不能为空")

        def _job() -> ChatResult:
            sess = self._session(session_id)
            timings: Dict[str, float] = {}
            with sess["lock"]:
                t0 = time.perf_counter()
                clean, in_hits, blocked = self.sensitive.check(text, "user")
                moderation: Dict[str, object] = {"input": in_hits, "output": []}
                if blocked:  # 输入命中且 mode=refuse：固定话术，不调大模型
                    reply = self.sensitive.refuse_reply
                    t = {"llm": 0.0}
                else:
                    reply, t = self._generate(sess, clean)
                    reply, out_hits, out_blocked = self.sensitive.check(reply, "reply")
                    moderation["output"] = out_hits
                    if out_blocked:
                        reply = self.sensitive.refuse_reply
                keywords = self.match_keywords(clean, reply)
                timings.update(t)
                if not tts:  # 只要文字：跳过语音合成，省掉整段 TTS 耗时
                    timings["total"] = round(time.perf_counter() - t0, 3)
                    return ChatResult(session_id, clean, reply, b"", self.tts.sample_rate,
                                      timings, keywords, moderation)
                wav, sr = self.tts.synthesize_wav(reply, voice)
                timings["tts"] = round(time.perf_counter() - t0 - t["llm"], 3)
                timings["total"] = round(time.perf_counter() - t0, 3)
                return ChatResult(session_id, clean, reply, wav, sr, timings, keywords, moderation)

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, _job)

    # ------------------------------------------------------------------
    # 人声列表 / 默认人声
    # ------------------------------------------------------------------
    def voices(self) -> List[Dict[str, object]]:
        return self.tts.voices()

    def set_default_voice(self, voice: str) -> bool:
        """设置默认人声（服务端界面切换用）；返回是否设置成功。"""
        ids = {str(v["id"]) for v in self.tts.voices()}
        if voice not in ids or not hasattr(self.tts, "default_voice"):
            return False
        self.tts.default_voice = voice
        self.cfg.tts.voice = voice
        return True

    # ------------------------------------------------------------------
    # 纯文本转语音（TTS 导出，不经过 LLM）
    # ------------------------------------------------------------------
    def _run_tts(self, text: str, voice: Optional[str] = None) -> ChatResult:
        t0 = time.perf_counter()
        wav, sr = self.tts.synthesize_wav(text, voice)
        cost = round(time.perf_counter() - t0, 3)
        return ChatResult("tts", "", text, wav, sr, {"tts": cost, "total": cost})

    async def tts_wav(self, text: str, voice: Optional[str] = None) -> ChatResult:
        """一次性合成整段文本，返回 WAV 字节（导出/下载用）。"""
        text = (text or "").strip()[: self.cfg.tts.max_chars]
        if not text:
            raise ValueError("text 不能为空")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._run_tts, text, voice)

    async def stream_tts(self, text: str, voice: Optional[str] = None):
        """分段合成任意文本：事件流只有 audio -> done（无识别、无 LLM）。"""
        text = (text or "").strip()[: self.cfg.tts.max_chars]
        if not text:
            raise ValueError("text 不能为空")
        loop = asyncio.get_running_loop()
        queue: "asyncio.Queue[Optional[dict]]" = asyncio.Queue()

        def emit(event: dict) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def worker() -> None:
            t0 = time.perf_counter()
            try:
                sr = self.tts.sample_rate
                for seg in self._split_segments(text):
                    pcm, sr = self.tts.synthesize_pcm(seg, voice)
                    if pcm.size:
                        emit({"type": "audio", "pcm": pcm.tobytes(), "sample_rate": sr})
                cost = round(time.perf_counter() - t0, 3)
                emit({"type": "done", "text": text, "sample_rate": sr,
                      "timings": {"tts": cost, "total": cost}})
            except Exception as exc:
                emit({"type": "error", "error": str(exc)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        loop.run_in_executor(self._pool, worker)
        while True:
            event = await queue.get()
            if event is None:
                break
            yield event

    @staticmethod
    def _split_segments(text: str, max_len: int = 40) -> List[str]:
        """把回复切成句子，逐句合成（句子别再切太碎，否则语速被拖慢、听感发木）。"""
        segments: List[str] = []
        for sentence in re.split(r"(?<=[。！？!?；;])", text):
            rest = sentence.strip()
            while len(rest) > max_len:
                cut = max(rest.rfind(c, 0, max_len) for c in "，,、：:")
                cut = cut + 1 if cut >= 4 else max_len
                segments.append(rest[:cut].strip())
                rest = rest[cut:].strip()
            if rest:
                segments.append(rest)
        return segments or ([text.strip()] if text.strip() else [])

    async def stream_chat(self, session_id: str, audio_bytes: Optional[bytes] = None,
                          text: Optional[str] = None, sample_rate: int = SAMPLE_RATE,
                          voice: Optional[str] = None):
        """流式对话：依次产出 transcript / reply / audio / done / error 事件。

        audio 事件携带 int16 PCM 分片，客户端可边接收边播放。
        """
        sess = self._session(session_id)
        loop = asyncio.get_running_loop()
        queue: "asyncio.Queue[Optional[dict]]" = asyncio.Queue()

        def emit(event: dict) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, event)

        def worker() -> None:
            t_start = time.perf_counter()
            timings: Dict[str, float] = {}
            try:
                with sess["lock"]:
                    if audio_bytes is not None:
                        t0 = time.perf_counter()
                        transcript = self.stt.transcribe(decode_audio(audio_bytes, sample_rate))
                        timings["stt"] = round(time.perf_counter() - t0, 3)
                    else:
                        transcript = (text or "").strip()
                    transcript, in_hits, blocked = self.sensitive.check(transcript, "user")
                    moderation: Dict[str, object] = {"input": in_hits, "output": []}
                    emit({"type": "transcript", "text": transcript,
                          "keywords": self.keywords.match(transcript, "user")})
                    if not transcript:
                        timings["total"] = round(time.perf_counter() - t_start, 3)
                        emit({"type": "done", "reply": "", "timings": timings,
                              "sample_rate": self.tts.sample_rate, "keywords": [],
                              "moderation": moderation})
                        return

                    if blocked:  # 输入命中且 mode=refuse：固定话术，不调大模型
                        reply = self.sensitive.refuse_reply
                        timings["llm"] = 0.0
                    else:
                        t1 = time.perf_counter()
                        reply = self.llm.complete(sess["history"], transcript)
                        timings["llm"] = round(time.perf_counter() - t1, 3)
                        self._remember(sess, transcript, reply)
                        reply, out_hits, out_blocked = self.sensitive.check(reply, "reply")
                        moderation["output"] = out_hits
                        if out_blocked:
                            reply = self.sensitive.refuse_reply
                    sr = self.tts.sample_rate
                    reply_keywords = self.keywords.match(reply, "reply")
                    emit({"type": "reply", "text": reply, "sample_rate": sr,
                          "timings": dict(timings), "keywords": reply_keywords,
                          "moderation": moderation})

                    t2 = time.perf_counter()
                    segments = [s for s in self._split_segments(reply) if s.strip()]
                    total = len(segments)
                    for index, seg in enumerate(segments):
                        pcm, sr = self.tts.synthesize_pcm(seg, voice)
                        if not pcm.size:
                            continue
                        # 逐句同步：先发本句文字，紧跟着发这句的语音，客户端可边播边上屏
                        emit({"type": "sentence", "text": seg, "index": index,
                              "total": total, "sample_rate": sr})
                        emit({"type": "audio", "pcm": pcm.tobytes(), "sample_rate": sr,
                              "index": index})
                    timings["tts"] = round(time.perf_counter() - t2, 3)
                    timings["total"] = round(time.perf_counter() - t_start, 3)
                    emit({"type": "done", "reply": reply, "timings": timings, "sample_rate": sr,
                          "keywords": self.keywords.match(transcript, "user") + reply_keywords,
                          "moderation": moderation})
            except Exception as exc:  # 交给调用方转成协议错误
                emit({"type": "error", "error": str(exc)})
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        loop.run_in_executor(self._pool, worker)
        while True:
            event = await queue.get()
            if event is None:
                break
            yield event

    async def stream_text(self, session_id: str, text: str):
        """流式文本回复（SSE 用），逐片段产出 LLM 输出。"""
        sess = self._session(session_id)
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def _worker() -> None:
            pieces = []
            try:
                with sess["lock"]:
                    clean, _hits, blocked = self.sensitive.check(text, "user")
                    if blocked:  # 命中敏感词：直接给固定话术
                        loop.call_soon_threadsafe(queue.put_nowait,
                                                  ("delta", self.sensitive.refuse_reply))
                        loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
                        return
                    for piece in self.llm.stream(sess["history"], clean):
                        pieces.append(piece)
                        loop.call_soon_threadsafe(queue.put_nowait, ("delta", piece))
                    self._remember(sess, clean, "".join(pieces))
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
            except Exception as exc:  # 交给消费端抛出
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

        loop.run_in_executor(self._pool, _worker)
        while True:
            kind, value = await queue.get()
            if kind == "delta":
                yield value
            elif kind == "error":
                raise value
            else:
                break

    # ------------------------------------------------------------------
    # 模型清单 / 热切换（客户端与服务端界面的下拉菜单都走这里）
    # ------------------------------------------------------------------
    def current_tts_engine(self) -> str:
        """当前实际生效的语音模型：cosyvoice2 / piper。"""
        return "cosyvoice2" if self.tts.info().get("engine") == "cosyvoice2" else "piper"

    def tts_models(self) -> List[Dict[str, object]]:
        """可选语音模型（TTS 引擎）清单，附带本地是否就绪。"""
        cur = self.current_tts_engine()
        cosy_ready = (Path(self.cfg.tts.cosyvoice_dir) / "cosyvoice").exists() and \
            Path(self.cfg.tts.cosyvoice_model).exists()
        piper_ready = Path(self.cfg.tts.voice_model).exists()
        return [
            {"id": "cosyvoice2", "name": "CosyVoice2-0.5B", "ready": cosy_ready,
             "active": cur == "cosyvoice2"},
            {"id": "piper", "name": "Piper", "ready": piper_ready, "active": cur == "piper"},
        ]

    def llm_models(self) -> List[Dict[str, object]]:
        """推荐对话模型清单（已下载的 ready=True），当前加载的标记 active。"""
        from .models_registry import load_catalog, local_model_path

        active = Path(self.cfg.llm.model_path)
        try:
            active_key = str(active.resolve()).lower()
        except OSError:
            active_key = str(active).lower()
        items: List[Dict[str, object]] = []
        for entry in load_catalog()[0]:
            path = local_model_path(entry)
            key = ""
            if path:
                try:
                    key = str(Path(path).resolve()).lower()
                except OSError:
                    key = path.lower()
            items.append({
                "id": entry.id, "name": entry.name, "path": path, "params": entry.params,
                "quant": entry.quant, "size_gb": entry.size_gb, "ready": bool(path),
                "active": bool(path) and key == active_key,
            })
        if not any(i["active"] for i in items) and active.exists():
            # 配置文件指定或手工放进 models/ 的自定义 GGUF
            items.insert(0, {
                "id": "", "name": active.name, "path": str(active), "params": "", "quant": "",
                "size_gb": round(active.stat().st_size / 1024 ** 3, 2), "ready": True, "active": True,
            })
        return items

    def models_catalog(self) -> Dict[str, object]:
        return {"llm": self.llm_models(), "tts": self.tts_models()}

    async def switch_llm(self, path: str) -> Dict[str, object]:
        """切换对话大模型（运行期重载 llama.cpp，会短暂占用显存）。"""
        path = str(Path(path))
        if not Path(path).exists():
            raise FileNotFoundError(f"模型文件不存在: {path}")
        loop = asyncio.get_running_loop()
        # 复用推理线程池：max_workers=1，天然保证切换与推理不会并发
        return await loop.run_in_executor(self._pool, self._swap_llm, path)

    def _swap_llm(self, path: str) -> Dict[str, object]:
        old_path, old_llm = self.cfg.llm.model_path, self.llm
        if hasattr(old_llm, "close"):
            try:
                old_llm.close()  # 先还显存，否则 8GB 机器叠两个模型会 OOM
            except Exception:
                pass
        try:
            self.llm = ChatLLM(replace(self.cfg.llm, model_path=prepare_model_path(path)))
        except Exception:
            self.cfg.llm.model_path = old_path
            try:  # 新模型不可用：尽量恢复原模型，服务不至于彻底瘫掉
                self.llm = ChatLLM(replace(self.cfg.llm,
                                           model_path=prepare_model_path(old_path)))
            except Exception:
                pass
            raise
        self.cfg.llm.model_path = path
        print(f"[llm] 已切换模型: {path}", flush=True)
        return self.llm.info()

    async def switch_tts(self, engine_id: str) -> Dict[str, object]:
        """切换语音模型（cosyvoice2 / piper），运行期重载。"""
        engine_id = str(engine_id or "").strip().lower()
        if engine_id not in ("cosyvoice2", "piper"):
            raise ValueError(f"未知语音模型: {engine_id}")
        if engine_id == self.current_tts_engine():
            return self.tts.info()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._swap_tts, engine_id)

    def _swap_tts(self, engine_id: str) -> Dict[str, object]:
        old_engine = self.cfg.tts.engine
        _release_tts(self.tts)
        try:
            new = self._make_tts(replace(self.cfg.tts, engine=engine_id))
        except Exception:
            self.cfg.tts.engine = old_engine
            try:  # 回滚到原引擎
                self.tts = self._make_tts(replace(self.cfg.tts, engine=old_engine))
            except Exception:
                pass
            raise
        self.tts = new
        self.cfg.tts.engine = engine_id
        print(f"[tts] 已切换语音模型: {engine_id}", flush=True)
        return self.tts.info()

    def info(self) -> Dict[str, Any]:
        llm_info = dict(self.llm.info())
        llm_info["path"] = self.cfg.llm.model_path
        llm_info["encrypted"] = is_encrypted(self.cfg.llm.model_path)
        if llm_info["encrypted"]:  # 显示加密文件名，而不是临时解出的 .gguf
            llm_info["model"] = Path(self.cfg.llm.model_path).name
        return {
            "llm": llm_info,
            "stt": self.stt.info(),
            "tts": self.tts.info(),
            "voices": self.tts.voices(),
            "sessions": len(self._sessions),
            "keywords": {"enabled": self.keywords.enabled,
                         "count": len(self.keywords.keywords),
                         "scan": sorted(self.keywords.scan)},
            "moderation": self.sensitive.stats(),
        }

    def close(self) -> None:
        with self._sessions_lock:  # 释放会话上下文，避免退出时仍持有历史
            self._sessions.clear()
        llm = getattr(self, "llm", None)
        if llm is not None and hasattr(llm, "close"):
            try:
                llm.close()  # 及时还给显存，进程随后退出也不会留下僵尸上下文
            except Exception:
                pass
        cleanup_models()  # 删除解密出来的临时明文模型
        self._pool.shutdown(wait=False, cancel_futures=True)