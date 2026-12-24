"""TCP 接入：长连接 + 长度前缀帧，一次连接可连续多轮对话。"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from .config import ServerConfig
from .engine import ConversationEngine
from .protocol import encode_frame, read_frame

log = logging.getLogger("server.tcp")


class TcpVoiceServer:
    def __init__(self, engine: ConversationEngine, cfg: ServerConfig):
        self.engine = engine
        self.cfg = cfg
        self._server: Optional[asyncio.AbstractServer] = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.cfg.host, self.cfg.tcp_port)
        log.info("TCP 服务已启动 %s:%s", self.cfg.host, self.cfg.tcp_port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    # ------------------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        log.info("客户端接入 %s", peer)
        try:
            while True:
                try:
                    meta, payload = await asyncio.wait_for(read_frame(reader), timeout=300)
                except asyncio.TimeoutError:
                    break
                except asyncio.IncompleteReadError:
                    break
                except Exception as exc:
                    await self._send(writer, {"status": "error", "error": f"帧解析失败: {exc}"})
                    break

                if meta.get("cmd") == "ping":
                    await self._send(writer, {"status": "ok", "cmd": "pong", "info": self.engine.info()})
                    continue
                if meta.get("cmd") == "voices":
                    items = self.engine.voices()
                    default = next((v["id"] for v in items if v.get("default")),
                                   items[0]["id"] if items else "")
                    await self._send(writer, {"status": "ok", "cmd": "voices",
                                              "default": default, "voices": items})
                    continue
                if meta.get("cmd") == "reset":
                    self.engine.reset_session(meta.get("session_id", str(peer)))
                    await self._send(writer, {"status": "ok", "cmd": "reset"})
                    continue
                if meta.get("cmd") == "models":
                    await self._send(writer, {"status": "ok", "cmd": "models",
                                              **self.engine.models_catalog()})
                    continue
                if meta.get("cmd") == "apply_model":
                    await self._apply_model(writer, meta)
                    continue

                await self._process(writer, meta, payload, str(peer))
        except (ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            log.info("客户端断开 %s", peer)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _apply_model(self, writer: asyncio.StreamWriter, meta: dict) -> None:
        """运行期切换模型：{"cmd":"apply_model","kind":"llm","id":"..."} / {"kind":"tts","id":"piper"}。"""
        from .models_registry import find_entry, local_model_path, set_active_model
        from shared.settings import set_setting

        kind = str(meta.get("kind") or "").strip().lower()
        ident = str(meta.get("id") or "").strip()
        try:
            if kind == "llm":
                entry = find_entry(ident) if ident else None
                path = local_model_path(entry) if entry else ident
                if not path:
                    raise ValueError(f"模型未下载: {ident}")
                info = await self.engine.switch_llm(path)
                if entry is not None:
                    set_active_model(entry)
            elif kind == "tts":
                info = await self.engine.switch_tts(ident)
                set_setting("tts_engine", ident.lower())
            else:
                raise ValueError(f"未知模型类型: {kind}")
        except Exception as exc:
            log.exception("切换模型失败")
            await self._send(writer, {"status": "error", "cmd": "apply_model", "kind": kind,
                                      "error": str(exc)})
            return
        await self._send(writer, {"status": "ok", "cmd": "apply_model", "kind": kind, "info": info})

    async def _process(self, writer: asyncio.StreamWriter, meta: dict, payload: bytes, peer: str) -> None:
        session_id = str(meta.get("session_id") or peer)
        voice = str(meta.get("voice") or "").strip() or None
        if meta.get("cmd") == "tts":  # 纯文本转语音（导出音频，不进大模型）
            await self._process_tts(writer, meta)
            return
        if meta.get("stream"):
            await self._process_stream(writer, meta, payload, session_id)
            return
        try:
            if meta.get("mode") == "text":
                result = await self.engine.chat_text(session_id, str(meta.get("text", "")), voice,
                                                     tts=bool(meta.get("tts", True)))
            else:
                result = await self.engine.chat_audio(
                    session_id, payload, int(meta.get("sample_rate", 16000)), voice
                )
        except Exception as exc:
            log.exception("推理失败")
            await self._send(writer, {"status": "error", "session_id": session_id, "error": str(exc)})
            return
        await self._send(
            writer,
            {
                "status": "ok",
                "session_id": result.session_id,
                "transcript": result.transcript,
                "reply": result.reply,
                "keywords": result.keywords,
                "moderation": result.moderation,
                "audio_format": "wav",
                "audio_sample_rate": result.sample_rate,
                "timings": result.timings,
            },
            result.wav,
        )
        log.info("会话 %s 识别=%r 回复=%r 耗时=%s", session_id, result.transcript[:30], result.reply[:30], result.timings)

    async def _process_tts(self, writer: asyncio.StreamWriter, meta: dict) -> None:
        """文本转语音：stream=true 时 audio* -> end；否则单帧返回 WAV。"""
        text = str(meta.get("text", "")).strip()
        voice = str(meta.get("voice") or "").strip() or None
        if not text:
            await self._send(writer, {"type": "error", "status": "error", "error": "text 不能为空"})
            return
        if meta.get("stream"):
            seq = 0
            try:
                async for ev in self.engine.stream_tts(text, voice):
                    kind = ev["type"]
                    if kind == "audio":
                        await self._send(
                            writer,
                            {"type": "audio", "seq": seq, "format": "pcm16", "sample_rate": ev["sample_rate"]},
                            ev["pcm"],
                        )
                        seq += 1
                    elif kind == "done":
                        await self._send(writer, {
                            "type": "end", "status": "ok", "cmd": "tts", "text": ev.get("text", ""),
                            "timings": ev.get("timings", {}), "sample_rate": ev.get("sample_rate", 0),
                            "audio_chunks": seq,
                        })
                    elif kind == "error":
                        await self._send(writer, {"type": "error", "status": "error", "error": ev["error"]})
            except Exception as exc:
                log.exception("TTS 流式合成失败")
                try:
                    await self._send(writer, {"type": "error", "status": "error", "error": str(exc)})
                except Exception:
                    pass
            return
        try:
            result = await self.engine.tts_wav(text, voice)
        except Exception as exc:
            log.exception("TTS 合成失败")
            await self._send(writer, {"type": "error", "status": "error", "error": str(exc)})
            return
        await self._send(
            writer,
            {
                "status": "ok",
                "cmd": "tts",
                "text": text,
                "audio_format": "wav",
                "audio_sample_rate": result.sample_rate,
                "audio_bytes": len(result.wav),
                "timings": result.timings,
            },
            result.wav,
        )

    async def _process_stream(self, writer: asyncio.StreamWriter, meta: dict, payload: bytes, session_id: str) -> None:
        """流式响应：transcript -> reply -> audio* -> end。"""
        is_text = meta.get("mode") == "text"
        voice = str(meta.get("voice") or "").strip() or None
        seq = 0
        try:
            async for ev in self.engine.stream_chat(
                session_id,
                audio_bytes=None if is_text else payload,
                text=str(meta.get("text", "")) if is_text else None,
                sample_rate=int(meta.get("sample_rate", 16000)),
                voice=voice,
            ):
                kind = ev["type"]
                if kind == "transcript":
                    await self._send(writer, {"type": "transcript", "transcript": ev["text"],
                                              "keywords": ev.get("keywords", [])})
                elif kind == "reply":
                    await self._send(writer, {
                        "type": "reply", "reply": ev["text"], "format": "pcm16",
                        "sample_rate": ev["sample_rate"], "timings": ev.get("timings", {}),
                        "keywords": ev.get("keywords", []),
                        "moderation": ev.get("moderation", {}),
                    })
                elif kind == "audio":
                    await self._send(
                        writer,
                        {"type": "audio", "seq": seq, "format": "pcm16", "sample_rate": ev["sample_rate"]},
                        ev["pcm"],
                    )
                    seq += 1
                elif kind == "sentence":
                    await self._send(writer, {
                        "type": "sentence", "text": ev["text"], "index": ev["index"],
                        "total": ev["total"], "sample_rate": ev["sample_rate"],
                    })
                elif kind == "done":
                    await self._send(writer, {
                        "type": "end", "status": "ok", "session_id": session_id,
                        "reply": ev.get("reply", ""), "timings": ev.get("timings", {}),
                        "sample_rate": ev.get("sample_rate", 0), "audio_chunks": seq,
                        "keywords": ev.get("keywords", []),
                        "moderation": ev.get("moderation", {}),
                    })
                elif kind == "error":
                    await self._send(writer, {"type": "error", "status": "error", "error": ev["error"]})
        except Exception as exc:
            log.exception("流式推理失败")
            try:
                await self._send(writer, {"type": "error", "status": "error", "error": str(exc)})
            except Exception:
                pass

    @staticmethod
    async def _send(writer: asyncio.StreamWriter, meta: dict, payload: bytes = b"") -> None:
        writer.write(encode_frame(meta, payload))
        await writer.drain()