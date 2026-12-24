"""UDP 接入：分片传输音频 + 分片回传语音，适合低延迟局域网场景。"""
from __future__ import annotations

import asyncio
import logging
import socket
import struct
import time
from typing import Dict, Optional, Tuple

from .config import ServerConfig
from .engine import ConversationEngine
from .protocol import (
    UDP_CHUNK_SIZE,
    UDP_REQ_APPLY,
    UDP_REQ_CHUNK,
    UDP_REQ_END,
    UDP_REQ_MODELS,
    UDP_REQ_START,
    UDP_REQ_TEXT,
    UDP_REQ_TTS,
    UDP_REQ_VOICES,
    UDP_RESP_AUDIO,
    UDP_RESP_END,
    UDP_RESP_ERROR,
    UDP_RESP_META,
    udp_meta_body,
    udp_pack,
    udp_parse_meta,
)
from shared.settings import set_setting

log = logging.getLogger("server.udp")

# WSAIoctl 常量（Python 未导出）：关闭「ICMP 端口不可达 -> 10054」复位行为。
# 客户端中途断开时服务端仍在回传分片，Windows 默认会让 UDP 套接字后续读写直接失败。
SIO_UDP_CONNRESET = 0x9800000C


def _no_icmp_reset(sock: socket.socket) -> None:
    try:
        import ctypes
        from ctypes import wintypes

        ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)
        inbuf, out = wintypes.DWORD(0), wintypes.DWORD(0)
        ws2.WSAIoctl(
            ctypes.c_size_t(sock.fileno()), SIO_UDP_CONNRESET,
            ctypes.byref(inbuf), ctypes.sizeof(inbuf),
            None, 0, ctypes.byref(out), None, None,
        )
    except Exception:
        pass

KeyT = Tuple[str, int, int]  # (ip, port, txid)


def _parse_text_body(body: bytes) -> Tuple[str, Optional[str]]:
    """解析 TEXT/TTS 请求体：text_len + 文本 [+ voice_len + 人声 id]。"""
    if len(body) < 2:
        return "", None
    (text_len,) = struct.unpack(">H", body[:2])
    text = body[2 : 2 + text_len].decode("utf-8", "ignore")
    rest = body[2 + text_len :]
    voice = None
    if len(rest) >= 2:
        (vlen,) = struct.unpack(">H", rest[:2])
        voice = rest[2 : 2 + vlen].decode("utf-8", "ignore").strip() or None
    return text, voice


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, engine: ConversationEngine, cfg: ServerConfig, owner=None):
        self.engine = engine
        self.cfg = cfg
        self.owner = owner
        self.transport: Optional[asyncio.DatagramTransport] = None
        self.pending: Dict[KeyT, dict] = {}
        self._tasks: set = set()

    # ------------------------- asyncio 协议回调 -------------------------
    def connection_made(self, transport) -> None:
        self.transport = transport
        log.info("UDP 服务已启动 %s:%s", self.cfg.host, self.cfg.udp_port)

    def connection_lost(self, exc) -> None:
        # Windows 下 ICMP 不可达会以致命错误关闭整个 datagram 传输，这里自动重建
        self.transport = None
        if exc is not None and self.owner is not None:
            log.warning("UDP 传输被关闭（%s），正在重建监听", exc)
            asyncio.ensure_future(self.owner.restart())

    def error_received(self, exc) -> None:
        log.warning("UDP 错误: %s", exc)

    def datagram_received(self, data: bytes, addr) -> None:
        if len(data) < 7 or data[:4] != b"QVC1":
            return
        ptype, txid = struct.unpack(">BH", data[4:7])
        body = data[7:]
        key = (addr[0], addr[1], txid)
        now = time.time()

        if ptype == UDP_REQ_START:
            if len(body) < 2:
                return
            try:
                meta = udp_parse_meta(body)
            except Exception:  # 非法报文：直接忽略，不影响其它客户端
                return
            self.pending[key] = {"meta": meta, "chunks": {}, "t0": now}
            self._cleanup(now)
        elif ptype == UDP_REQ_CHUNK:
            entry = self.pending.get(key)
            if entry is None or len(body) < 2:
                return
            (seq,) = struct.unpack(">H", body[:2])
            entry["chunks"][seq] = body[2:]
        elif ptype == UDP_REQ_END:
            entry = self.pending.pop(key, None)
            if entry is None:
                return
            audio = b"".join(entry["chunks"][i] for i in sorted(entry["chunks"]))
            meta = entry["meta"]
            key_str = f"{addr[0]}:{addr[1]}"
            if meta.get("stream"):
                self._spawn(self._handle_audio_stream(addr, txid, meta, audio, key_str))
            else:
                self._spawn(self._handle_audio(addr, txid, meta, audio, key_str=key_str))
        elif ptype == UDP_REQ_TEXT:
            text, voice = _parse_text_body(body)
            self._spawn(self._handle_text(addr, txid, text, f"{addr[0]}:{addr[1]}", voice))
        elif ptype == UDP_REQ_TTS:
            text, voice = _parse_text_body(body)
            self._spawn(self._handle_tts(addr, txid, text, voice))
        elif ptype == UDP_REQ_VOICES:
            self._spawn(self._handle_voices(addr, txid))
        elif ptype == UDP_REQ_MODELS:
            self._spawn(self._handle_models(addr, txid))
        elif ptype == UDP_REQ_APPLY:
            kind, value = _parse_text_body(body)
            self._spawn(self._handle_apply(addr, txid, kind, value))

    def _cleanup(self, now: float) -> None:
        for k in [k for k, v in self.pending.items() if now - v["t0"] > 120]:
            self.pending.pop(k, None)

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------- 业务处理 -------------------------
    async def _handle_audio_stream(self, addr, txid: int, meta: dict, audio: bytes, key_str: str) -> None:
        """流式：识别文本 -> 回复文本 -> 逐句文字 + 语音分片 -> 结束标记。"""
        await self._stream_chat(
            addr, txid,
            session_id=str(meta.get("session_id") or key_str),
            audio=audio,
            sample_rate=int(meta.get("sample_rate", 16000)),
            voice=str(meta.get("voice") or "").strip() or None,
        )

    async def _stream_chat(self, addr, txid: int, session_id: str, audio: Optional[bytes] = None,
                           text: Optional[str] = None, sample_rate: int = 16000,
                           voice: Optional[str] = None) -> None:
        """文本/语音对话共用的流式回传：transcript -> reply -> (sentence + audio)* -> end。"""
        seq = 0
        try:
            async for ev in self.engine.stream_chat(
                session_id, audio_bytes=audio, text=text, sample_rate=sample_rate, voice=voice,
            ):
                kind = ev["type"]
                if kind == "transcript":
                    self._send_meta(addr, txid, {"type": "transcript", "transcript": ev["text"],
                                                 "keywords": ev.get("keywords", [])}, UDP_RESP_META)
                elif kind == "reply":
                    self._send_meta(addr, txid, {
                        "type": "reply", "reply": ev["text"], "format": "pcm16",
                        "sample_rate": ev["sample_rate"], "timings": ev.get("timings", {}),
                        "keywords": ev.get("keywords", []),
                        "moderation": ev.get("moderation", {}),
                    }, UDP_RESP_META)
                elif kind == "sentence":
                    self._send_meta(addr, txid, {
                        "type": "sentence", "text": ev["text"], "index": ev["index"],
                        "total": ev["total"], "sample_rate": ev["sample_rate"],
                    }, UDP_RESP_META)
                elif kind == "audio":
                    pcm = ev["pcm"]
                    for start in range(0, len(pcm), UDP_CHUNK_SIZE):
                        self._sendto(
                            udp_pack(UDP_RESP_AUDIO, txid, pcm[start : start + UDP_CHUNK_SIZE], seq % 65536),
                            addr,
                        )
                        seq += 1
                        if seq % 20 == 19:
                            await asyncio.sleep(0)
                elif kind == "done":
                    self._send_meta(addr, txid, {
                        "type": "end", "status": "ok", "session_id": session_id,
                        "reply": ev.get("reply", ""), "timings": ev.get("timings", {}),
                        "sample_rate": ev.get("sample_rate", 0), "audio_chunks": seq,
                        "keywords": ev.get("keywords", []),
                        "moderation": ev.get("moderation", {}),
                    }, UDP_RESP_META)
                    self._sendto(udp_pack(UDP_RESP_END, txid), addr)
                elif kind == "error":
                    self._send_meta(addr, txid, {"type": "error", "status": "error", "error": ev["error"]}, UDP_RESP_ERROR)
        except Exception as exc:
            log.exception("UDP 流式推理失败")
            self._send_meta(addr, txid, {"type": "error", "status": "error", "error": str(exc)}, UDP_RESP_ERROR)

    async def _handle_audio(self, addr, txid: int, meta: dict, audio: bytes, key_str: str) -> None:
        session_id = str(meta.get("session_id") or key_str)
        try:
            result = await self.engine.chat_audio(
                session_id, audio, int(meta.get("sample_rate", 16000)),
                str(meta.get("voice") or "").strip() or None,
            )
        except Exception as exc:
            log.exception("UDP 推理失败")
            self._send_meta(addr, txid, {"status": "error", "error": str(exc)}, UDP_RESP_ERROR)
            return
        await self._send_result(addr, txid, result)

    async def _handle_text(self, addr, txid: int, text: str, key_str: str,
                           voice: Optional[str] = None) -> None:
        """纯文本对话：与语音对话一样走流式帧（逐句文字 + 语音），便于边播边上屏。"""
        await self._stream_chat(addr, txid, session_id=key_str, text=text, voice=voice)

    async def _handle_voices(self, addr, txid: int) -> None:
        items = self.engine.voices()
        default = next((v["id"] for v in items if v.get("default")), items[0]["id"] if items else "")
        self._send_meta(addr, txid, {
            "status": "ok", "cmd": "voices", "default": default, "voices": items,
        }, UDP_RESP_META)

    async def _handle_models(self, addr, txid: int) -> None:
        """可用模型清单：对话模型 + 语音模型。"""
        self._send_meta(addr, txid, {
            "status": "ok", "cmd": "models", **self.engine.models_catalog(),
        }, UDP_RESP_META)

    async def _handle_apply(self, addr, txid: int, kind: str, value: Optional[str]) -> None:
        """切换模型：kind=llm 时 value 是清单 id，kind=tts 时是引擎 id。"""
        kind = (kind or "").strip().lower()
        value = (value or "").strip()
        try:
            if kind == "llm":
                from .models_registry import find_entry, local_model_path, set_active_model

                entry = find_entry(value) if value else None
                path = local_model_path(entry) if entry else value
                if not path:
                    raise ValueError(f"模型未下载: {value}")
                info = await self.engine.switch_llm(path)
                if entry is not None:
                    set_active_model(entry)
            elif kind == "tts":
                info = await self.engine.switch_tts(value)
                set_setting("tts_engine", value.lower())
            else:
                raise ValueError(f"未知模型类型: {kind}")
        except Exception as exc:
            log.exception("UDP 切换模型失败")
            self._send_meta(addr, txid, {"type": "error", "status": "error", "cmd": "apply_model",
                                         "kind": kind, "error": str(exc)}, UDP_RESP_ERROR)
            return
        self._send_meta(addr, txid, {"status": "ok", "cmd": "apply_model", "kind": kind,
                                     "info": info}, UDP_RESP_META)

    async def _handle_tts(self, addr, txid: int, text: str, voice: Optional[str] = None) -> None:
        """纯文本转语音：只回传 WAV 分片，不做识别、不经过大模型。"""
        try:
            result = await self.engine.tts_wav(text, voice)
        except Exception as exc:
            log.exception("UDP 语音合成失败")
            self._send_meta(addr, txid, {"type": "error", "status": "error", "error": str(exc)}, UDP_RESP_ERROR)
            return
        self._send_meta(addr, txid, {
            "status": "ok",
            "cmd": "tts",
            "text": text,
            "audio_format": "wav",
            "audio_sample_rate": result.sample_rate,
            "audio_bytes": len(result.wav),
            "timings": result.timings,
        }, UDP_RESP_META)
        audio = result.wav
        for seq in range(0, (len(audio) + UDP_CHUNK_SIZE - 1) // UDP_CHUNK_SIZE):
            start = seq * UDP_CHUNK_SIZE
            self._sendto(udp_pack(UDP_RESP_AUDIO, txid, audio[start : start + UDP_CHUNK_SIZE], seq), addr)
            if seq % 20 == 19:
                await asyncio.sleep(0)
        self._sendto(udp_pack(UDP_RESP_END, txid), addr)
        log.info("UDP 语音导出 %d 字 -> %d 字节", len(text), len(audio))

    async def _send_result(self, addr, txid: int, result) -> None:
        meta = {
            "status": "ok",
            "session_id": result.session_id,
            "transcript": result.transcript,
            "reply": result.reply,
            "keywords": result.keywords,
            "moderation": result.moderation,
            "audio_format": "wav",
            "audio_sample_rate": result.sample_rate,
            "audio_bytes": len(result.wav),
            "timings": result.timings,
        }
        self._send_meta(addr, txid, meta, UDP_RESP_META)
        audio = result.wav
        for seq in range(0, (len(audio) + UDP_CHUNK_SIZE - 1) // UDP_CHUNK_SIZE):
            start = seq * UDP_CHUNK_SIZE
            self._sendto(udp_pack(UDP_RESP_AUDIO, txid, audio[start : start + UDP_CHUNK_SIZE], seq), addr)
            if seq % 20 == 19:
                await asyncio.sleep(0)  # 让出事件循环，避免瞬间堆积
        self._sendto(udp_pack(UDP_RESP_END, txid), addr)
        log.info("UDP 会话 %s 识别=%r 回复=%r", result.session_id, result.transcript[:30], result.reply[:30])

    def _send_meta(self, addr, txid: int, meta: dict, ptype: int) -> None:
        self._sendto(udp_pack(ptype, txid, udp_meta_body(meta)), addr)

    def _sendto(self, data: bytes, addr) -> None:
        if self.transport:
            self.transport.sendto(data, addr)


class UdpVoiceServer:
    def __init__(self, engine: ConversationEngine, cfg: ServerConfig):
        self.engine = engine
        self.cfg = cfg
        self._transport: Optional[asyncio.DatagramTransport] = None
        self._protocol: Optional[_UdpProtocol] = None
        self._restarting = False

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        # 自己建套接字：asyncio 内部的 TransportSocket 不支持 ioctl，
        # 必须在交给事件循环前关闭 Windows 的 ICMP 端口不可达复位行为
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
        _no_icmp_reset(sock)
        sock.bind((self.cfg.host, self.cfg.udp_port))
        sock.setblocking(False)
        self._transport, self._protocol = await loop.create_datagram_endpoint(
            lambda: _UdpProtocol(self.engine, self.cfg, owner=self),
            sock=sock,
        )

    async def restart(self) -> None:
        """传输被系统异常关闭后重建监听（避免 UDP 服务彻底失效）。"""
        if self._restarting:
            return
        self._restarting = True
        try:
            await asyncio.sleep(0.5)
            await self.start()
            log.info("UDP 监听已重建 %s:%s", self.cfg.host, self.cfg.udp_port)
        except Exception:
            log.exception("UDP 监听重建失败")
        finally:
            self._restarting = False

    async def stop(self) -> None:
        if self._transport:
            self._transport.close()