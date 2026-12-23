"""客户端传输层：HTTP / TCP / UDP 三种接入，支持音频流式接收。

流式帧顺序（三者一致）：
  transcript -> reply -> audio* -> end / error
"""
from __future__ import annotations

import io
import json
import socket
import struct
import sys
import time
import wave
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

import requests

MAGIC = b"QVC1"
UDP_REQ_START = 1
UDP_REQ_CHUNK = 2
UDP_REQ_END = 3
UDP_RESP_META = 4
UDP_RESP_AUDIO = 5
UDP_RESP_END = 6
UDP_RESP_ERROR = 7
UDP_REQ_TEXT = 8
UDP_REQ_TTS = 9  # 文本长度(2B BE) + UTF-8 文本 [+ 人声长度(2B) + 人声 id]：文本转语音导出
UDP_REQ_VOICES = 10  # 查询可用人声
UDP_REQ_MODELS = 11  # 查询可用模型（对话模型 + 语音模型）
UDP_REQ_APPLY = 12   # 切换模型：kind_len + kind + value_len + value

OnText = Optional[Callable[[str], None]]
OnAudio = Optional[Callable[[bytes, int], None]]
# 逐句同步回调：(句子文本, 序号从 0 开始, 总句数)
OnSentence = Optional[Callable[[str, int, int], None]]


@dataclass
class ChatReply:
    transcript: str = ""
    reply: str = ""
    wav: bytes = b""
    sample_rate: int = 24000
    timings: Dict[str, Any] = field(default_factory=dict)
    elapsed: float = 0.0
    first_audio: float = 0.0  # 首帧音频到达耗时（秒）
    keywords: list = field(default_factory=list)  # 命中的语音关键词（驱动游戏用）


def no_icmp_reset(sock: socket.socket) -> None:
    """Windows：关闭「ICMP 端口不可达 -> 10054」复位，否则套接字随后会直接失效。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)
        inbuf, out = wintypes.DWORD(0), wintypes.DWORD(0)
        ws2.WSAIoctl(
            ctypes.c_size_t(sock.fileno()), 0x9800000C,  # SIO_UDP_CONNRESET
            ctypes.byref(inbuf), ctypes.sizeof(inbuf),
            None, 0, ctypes.byref(out), None, None,
        )
    except Exception:
        pass


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


class _Collector:
    """把流式帧聚合成 ChatReply，并回调 UI 更新。"""

    def __init__(self, on_transcript: OnText = None, on_reply: OnText = None,
                 on_audio: OnAudio = None, on_sentence: Optional[OnSentence] = None):
        self.on_transcript = on_transcript
        self.on_reply = on_reply
        self.on_audio = on_audio
        self.on_sentence = on_sentence
        self.sentences = []
        self.transcript = ""
        self.reply = ""
        self.sample_rate = 24000
        self.timings: Dict[str, Any] = {}
        self.pcm = bytearray()
        self.done = False
        self.error: Optional[str] = None
        self.t0 = time.time()
        self.first_audio = 0.0
        self.keywords: list = []

    def _merge_keywords(self, items: object) -> None:
        """合并服务端返回的关键词，按 (id, source) 去重。"""
        if not isinstance(items, list):
            return
        seen = {(str(k.get("id")), str(k.get("source"))) for k in self.keywords}
        for item in items:
            if not isinstance(item, dict):
                continue
            key = (str(item.get("id")), str(item.get("source")))
            if key in seen:
                continue
            seen.add(key)
            self.keywords.append(item)

    def feed(self, meta: Dict[str, Any], payload: bytes = b"") -> None:
        kind = meta.get("type")
        if meta.get("audio_sample_rate"):
            self.sample_rate = int(meta["audio_sample_rate"])
        if meta.get("timings"):
            self.timings.update(meta["timings"])
        self._merge_keywords(meta.get("keywords"))
        if kind == "transcript":
            self.transcript = meta.get("transcript", "")
            if self.on_transcript:
                self.on_transcript(self.transcript)
        elif kind == "reply":
            self.reply = meta.get("reply", "")
            self.sample_rate = int(meta.get("sample_rate", self.sample_rate))
            self.timings.update(meta.get("timings", {}))
            if self.on_reply:
                self.on_reply(self.reply)
        elif kind == "sentence":
            text = str(meta.get("text", ""))
            index = int(meta.get("index", len(self.sentences)))
            total = int(meta.get("total", 0))
            self.sentences.append(text)
            if self.on_sentence:
                self.on_sentence(text, index, total)
        elif kind == "audio":
            sr = int(meta.get("sample_rate", self.sample_rate))
            self.sample_rate = sr
            if not self.first_audio:
                self.first_audio = time.time() - self.t0
            self.pcm.extend(payload)
            if self.on_audio:
                self.on_audio(payload, sr)
        elif kind == "end":
            self.done = True
            self.reply = meta.get("reply") or meta.get("text") or self.reply
            self.timings = meta.get("timings", self.timings) or self.timings
            self.sample_rate = int(meta.get("sample_rate", self.sample_rate)) or self.sample_rate
        elif kind in ("error",) or meta.get("status") == "error":
            self.error = meta.get("error", "服务端返回错误")
            self.done = True

    def result(self) -> ChatReply:
        if self.error:
            raise RuntimeError(self.error)
        return ChatReply(
            transcript=self.transcript,
            reply=self.reply,
            wav=pcm_to_wav(bytes(self.pcm), self.sample_rate) if self.pcm else b"",
            sample_rate=self.sample_rate,
            timings=self.timings,
            elapsed=time.time() - self.t0,
            first_audio=self.first_audio,
            keywords=list(self.keywords),
        )


# ---------------------------------------------------------------- HTTP
class HttpTransport:
    def __init__(self, host: str, port: int, timeout: float = 180):
        self.base = f"http://{host}:{port}"
        self.timeout = timeout
        self.session = requests.Session()

    def ping(self) -> Dict[str, Any]:
        r = self.session.get(f"{self.base}/health", timeout=10)
        r.raise_for_status()
        return r.json()

    def close(self) -> None:
        self.session.close()

    def voices(self) -> Dict[str, Any]:
        """可用人声列表：{"status":"ok","default":id,"voices":[{"id","name","default"}]}"""
        r = self.session.get(f"{self.base}/api/v1/voices", timeout=15)
        r.raise_for_status()
        return r.json()

    def models(self) -> Dict[str, Any]:
        """可用模型清单：{"llm":[...],"tts":[...]}，元素含 id/name/ready/active。"""
        r = self.session.get(f"{self.base}/api/v1/models", timeout=15)
        r.raise_for_status()
        return r.json()

    def apply_model(self, kind: str, value: str) -> Dict[str, Any]:
        """切换服务端模型：kind=llm / tts，value 为模型 id。"""
        r = self.session.post(f"{self.base}/api/v1/models/{kind}", json={"id": value},
                              timeout=self.timeout)
        try:
            return r.json()
        except ValueError:
            return {"status": "error", "error": f"HTTP {r.status_code}"}

    def chat_stream(self, session_id: str, pcm16: Optional[bytes] = None, sample_rate: int = 16000,
                    text: Optional[str] = None, on_transcript: OnText = None,
                    on_reply: OnText = None, on_audio: OnAudio = None,
                    voice: Optional[str] = None,
                    on_sentence: Optional[OnSentence] = None) -> ChatReply:
        col = _Collector(on_transcript, on_reply, on_audio, on_sentence)
        if text is not None:  # 纯文本对话：同样走流式帧
            resp = self.session.post(
                f"{self.base}/api/v1/chat/text",
                params={"stream": "1", "session_id": session_id},
                json={"session_id": session_id, "text": text, "tts": True, "voice": voice or ""},
                stream=True,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            self._consume(resp, col)
            return col.result()

        params = {"stream": "1", "session_id": session_id, "sample_rate": sample_rate}
        if voice:
            params["voice"] = voice
        resp = self.session.post(
            f"{self.base}/api/v1/chat",
            params=params,
            data=pcm16 or b"",
            headers={"Content-Type": "application/octet-stream"},
            stream=True,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        self._consume(resp, col)
        return col.result()

    @staticmethod
    def _consume(resp: requests.Response, col: _Collector) -> None:
        buf = b""
        for chunk in resp.iter_content(65536):
            if not chunk:
                continue
            buf += chunk
            while True:
                if len(buf) < 4:
                    break
                meta_len = int.from_bytes(buf[:4], "big")
                if len(buf) < 4 + meta_len:
                    break
                meta = json.loads(buf[4 : 4 + meta_len].decode("utf-8"))
                payload_len = int(meta.get("payload_len", 0))
                if len(buf) < 4 + meta_len + payload_len:
                    break
                payload = buf[4 + meta_len : 4 + meta_len + payload_len]
                buf = buf[4 + meta_len + payload_len :]
                col.feed(meta, payload)
                if col.done:
                    break
            if col.done:
                break

    def chat(self, session_id: str, pcm16: bytes, sample_rate: int = 16000,
             voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, pcm16, sample_rate, voice=voice)

    def chat_text(self, session_id: str, text: str, tts: bool = False,
                  voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, text=text, voice=voice)

    def tts(self, text: str, on_audio: OnAudio = None, voice: Optional[str] = None) -> ChatReply:
        """文本转语音导出：on_audio 为空时一次性取 WAV，否则边收帧边回调播放。"""
        if on_audio is None:
            resp = self.session.post(
                f"{self.base}/api/v1/tts",
                params={"binary": "1"},
                json={"text": text, "voice": voice or ""},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            try:
                timings = json.loads(resp.headers.get("X-Timings") or "{}")
            except ValueError:
                timings = {}
            return ChatReply(
                reply=text,
                wav=resp.content,
                sample_rate=int(resp.headers.get("X-Audio-Sample-Rate") or 24000),
                timings=timings,
            )
        col = _Collector(None, None, on_audio)
        resp = self.session.post(
            f"{self.base}/api/v1/tts",
            params={"stream": "1"},
            json={"text": text, "voice": voice or ""},
            stream=True,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        self._consume(resp, col)
        return col.result()


# ---------------------------------------------------------------- TCP
def _tcp_send(sock: socket.socket, meta: Dict[str, Any], payload: bytes = b"") -> None:
    meta = dict(meta, payload_len=len(payload))
    raw = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    sock.sendall(struct.pack(">I", len(raw)) + raw + payload)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("服务端已断开连接")
        buf.extend(chunk)
    return bytes(buf)


def _tcp_recv(sock: socket.socket) -> tuple[Dict[str, Any], bytes]:
    (meta_len,) = struct.unpack(">I", _recv_exact(sock, 4))
    meta = json.loads(_recv_exact(sock, meta_len).decode("utf-8"))
    payload_len = int(meta.pop("payload_len", 0))
    payload = _recv_exact(sock, payload_len) if payload_len else b""
    return meta, payload


class TcpTransport:
    def __init__(self, host: str, port: int, timeout: float = 180):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock: Optional[socket.socket] = None

    def _connect(self) -> socket.socket:
        if self.sock is None:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        return self.sock

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def ping(self) -> Dict[str, Any]:
        sock = self._connect()
        _tcp_send(sock, {"cmd": "ping"})
        meta, _ = _tcp_recv(sock)
        return meta

    def voices(self) -> Dict[str, Any]:
        sock = self._connect()
        _tcp_send(sock, {"cmd": "voices"})
        meta, _ = _tcp_recv(sock)
        return meta

    def models(self) -> Dict[str, Any]:
        sock = self._connect()
        _tcp_send(sock, {"cmd": "models"})
        meta, _ = _tcp_recv(sock)
        return meta

    def apply_model(self, kind: str, value: str) -> Dict[str, Any]:
        sock = self._connect()
        _tcp_send(sock, {"cmd": "apply_model", "kind": kind, "id": value})
        meta, _ = _tcp_recv(sock)
        return meta

    def chat_stream(self, session_id: str, pcm16: Optional[bytes] = None, sample_rate: int = 16000,
                    text: Optional[str] = None, on_transcript: OnText = None,
                    on_reply: OnText = None, on_audio: OnAudio = None,
                    voice: Optional[str] = None,
                    on_sentence: Optional[OnSentence] = None) -> ChatReply:
        col = _Collector(on_transcript, on_reply, on_audio, on_sentence)
        sock = self._connect()
        if text is not None:
            _tcp_send(sock, {"session_id": session_id, "mode": "text", "text": text,
                             "stream": True, "voice": voice or ""})
        else:
            _tcp_send(sock, {"session_id": session_id, "sample_rate": sample_rate, "stream": True,
                             "voice": voice or ""}, pcm16 or b"")
        while not col.done:
            meta, payload = _tcp_recv(sock)
            col.feed(meta, payload)
        return col.result()

    def chat(self, session_id: str, pcm16: bytes, sample_rate: int = 16000,
             voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, pcm16, sample_rate, voice=voice)

    def chat_text(self, session_id: str, text: str, tts: bool = False,
                  voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, text=text, voice=voice)

    def tts(self, text: str, on_audio: OnAudio = None, voice: Optional[str] = None) -> ChatReply:
        sock = self._connect()
        if on_audio is None:
            _tcp_send(sock, {"cmd": "tts", "text": text, "voice": voice or ""})
            meta, payload = _tcp_recv(sock)
            if meta.get("status") == "error":
                raise RuntimeError(meta.get("error", "服务端返回错误"))
            return ChatReply(
                reply=text,
                wav=payload,
                sample_rate=int(meta.get("audio_sample_rate") or 24000),
                timings=meta.get("timings", {}),
            )
        col = _Collector(None, None, on_audio)
        _tcp_send(sock, {"cmd": "tts", "text": text, "stream": True, "voice": voice or ""})
        while not col.done:
            meta, payload = _tcp_recv(sock)
            col.feed(meta, payload)
        return col.result()


# ---------------------------------------------------------------- UDP
class _AudioAssembler:
    """UDP 音频分片按 seq 顺序拼接后再交给播放队列。

    UDP 不保证到达顺序，直接按收到的先后播放会出现倒放/杂音；
    这里用一个小重排窗口：等到连号分片就立即吐给回调，缺口超过阈值时放弃等待。
    """

    def __init__(self, col: "_Collector", max_wait_chunks: int = 256):
        self.col = col
        self.next_seq = 0
        self.pending: Dict[int, bytes] = {}
        self.max_wait_chunks = max_wait_chunks

    def push(self, seq: int, payload: bytes) -> None:
        if seq < self.next_seq:  # 重复包
            return
        self.pending[seq] = payload
        while self.next_seq in self.pending:
            pcm = self.pending.pop(self.next_seq)
            self.col.feed({"type": "audio", "sample_rate": self.col.sample_rate}, pcm)
            self.next_seq += 1
        if len(self.pending) > self.max_wait_chunks:  # 真的丢包了：跳到最小的已到分片
            for key in sorted(self.pending):
                self.col.feed({"type": "audio", "sample_rate": self.col.sample_rate},
                              self.pending.pop(key))
                self.next_seq = key + 1

    def flush(self) -> None:
        for key in sorted(self.pending):
            self.col.feed({"type": "audio", "sample_rate": self.col.sample_rate},
                          self.pending.pop(key))
            self.next_seq = key + 1


class UdpTransport:
    def __init__(self, host: str, port: int, timeout: float = 180, chunk_size: int = 1100):
        self.addr = (host, port)
        self.timeout = timeout
        self.chunk_size = chunk_size
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(5.0)
        no_icmp_reset(self.sock)
        self._txid = 0

    def _next_txid(self) -> int:
        self._txid = (self._txid + 1) % 65535
        return self._txid

    def close(self) -> None:
        self.sock.close()

    @staticmethod
    def _pack(ptype: int, txid: int, body: bytes = b"", seq: int = 0) -> bytes:
        head = MAGIC + struct.pack(">BH", ptype, txid)
        if ptype == UDP_REQ_CHUNK:
            return head + struct.pack(">H", seq) + body
        return head + body

    @staticmethod
    def _meta_body(meta: Dict[str, Any]) -> bytes:
        raw = json.dumps(meta, ensure_ascii=False).encode("utf-8")
        return struct.pack(">H", len(raw)) + raw

    def ping(self) -> Dict[str, Any]:
        return {"status": "ok", "note": "udp"}

    @staticmethod
    def _text_body(text: str, voice: Optional[str] = None) -> bytes:
        """TEXT / TTS 报文：text_len + 文本 [+ voice_len + 人声 id]。"""
        raw = text.encode("utf-8")[:60000]
        body = struct.pack(">H", len(raw)) + raw
        if voice:
            vraw = voice.encode("utf-8")
            body += struct.pack(">H", len(vraw)) + vraw
        return body

    def voices(self) -> Dict[str, Any]:
        txid = self._next_txid()
        self.sock.sendto(self._pack(UDP_REQ_VOICES, txid), self.addr)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                packet, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            if len(packet) < 7 or packet[:4] != MAGIC:
                continue
            ptype, rid = struct.unpack(">BH", packet[4:7])
            if rid != txid or ptype != UDP_RESP_META:
                continue
            body = packet[7:]
            (mlen,) = struct.unpack(">H", body[:2])
            return json.loads(body[2 : 2 + mlen].decode("utf-8"))
        return {"status": "error", "error": "获取人声列表超时"}

    def models(self) -> Dict[str, Any]:
        txid = self._next_txid()
        self.sock.sendto(self._pack(UDP_REQ_MODELS, txid), self.addr)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                packet, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            if len(packet) < 7 or packet[:4] != MAGIC:
                continue
            ptype, rid = struct.unpack(">BH", packet[4:7])
            if rid != txid or ptype not in (UDP_RESP_META, UDP_RESP_ERROR):
                continue
            body = packet[7:]
            (mlen,) = struct.unpack(">H", body[:2])
            return json.loads(body[2 : 2 + mlen].decode("utf-8"))
        return {"status": "error", "error": "获取模型列表超时"}

    def apply_model(self, kind: str, value: str) -> Dict[str, Any]:
        """切换服务端模型；模型重载较慢，这里按整体超时等待结果帧。"""
        txid = self._next_txid()
        self.sock.sendto(self._pack(UDP_REQ_APPLY, txid, self._text_body(kind, value)), self.addr)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            try:
                packet, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            if len(packet) < 7 or packet[:4] != MAGIC:
                continue
            ptype, rid = struct.unpack(">BH", packet[4:7])
            if rid != txid or ptype not in (UDP_RESP_META, UDP_RESP_ERROR):
                continue
            body = packet[7:]
            if len(body) < 2:
                continue
            (mlen,) = struct.unpack(">H", body[:2])
            return json.loads(body[2 : 2 + mlen].decode("utf-8"))
        return {"status": "error", "error": "切换模型超时"}

    def chat_stream(self, session_id: str, pcm16: Optional[bytes] = None, sample_rate: int = 16000,
                    text: Optional[str] = None, on_transcript: OnText = None,
                    on_reply: OnText = None, on_audio: OnAudio = None,
                    voice: Optional[str] = None,
                    on_sentence: Optional[OnSentence] = None) -> ChatReply:
        col = _Collector(on_transcript, on_reply, on_audio, on_sentence)
        txid = self._next_txid()

        if text is not None:  # 纯文本对话：服务端同样走流式帧（逐句文字 + 语音）
            packet = self._pack(UDP_REQ_TEXT, txid, self._text_body(text, voice))
            self.sock.sendto(packet, self.addr)
        else:
            data = pcm16 or b""
            start = self._pack(UDP_REQ_START, txid, self._meta_body(
                {"session_id": session_id, "sample_rate": sample_rate, "stream": True,
                 "voice": voice or ""}))
            self.sock.sendto(start, self.addr)
            self.sock.sendto(start, self.addr)
            total = (len(data) + self.chunk_size - 1) // self.chunk_size
            for seq in range(total):
                self.sock.sendto(
                    self._pack(UDP_REQ_CHUNK, txid, data[seq * self.chunk_size:(seq + 1) * self.chunk_size], seq),
                    self.addr,
                )
                if seq % 32 == 31:
                    time.sleep(0.002)
            end = self._pack(UDP_REQ_END, txid)
            self.sock.sendto(end, self.addr)
            self.sock.sendto(end, self.addr)

        deadline = time.time() + self.timeout
        retries = 0
        assembler = _AudioAssembler(col)
        while time.time() < deadline and not col.done:
            try:
                packet, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                if not col.transcript and retries < 3:
                    retries += 1
                    if text is None:
                        self.sock.sendto(self._pack(UDP_REQ_END, txid), self.addr)
                    continue
                break
            if len(packet) < 7 or packet[:4] != MAGIC:
                continue
            ptype, rid = struct.unpack(">BH", packet[4:7])
            if rid != txid:
                continue
            body = packet[7:]
            if ptype in (UDP_RESP_META, UDP_RESP_ERROR):
                if len(body) < 2:
                    continue
                (mlen,) = struct.unpack(">H", body[:2])
                meta = json.loads(body[2 : 2 + mlen].decode("utf-8"))
                col.feed(meta)
            elif ptype == UDP_RESP_AUDIO:
                if len(body) >= 2:
                    (seq,) = struct.unpack(">H", body[:2])
                    assembler.push(seq, body[2:])
            elif ptype == UDP_RESP_END:
                assembler.flush()
                col.done = True
        assembler.flush()
        return col.result()

    def chat(self, session_id: str, pcm16: bytes, sample_rate: int = 16000,
             voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, pcm16, sample_rate, voice=voice)

    def chat_text(self, session_id: str, text: str, tts: bool = False,
                  voice: Optional[str] = None) -> ChatReply:
        return self.chat_stream(session_id, text=text, voice=voice)

    def tts(self, text: str, on_audio: OnAudio = None, voice: Optional[str] = None) -> ChatReply:
        col = _Collector(None, None, on_audio)
        txid = self._next_txid()
        packet = self._pack(UDP_REQ_TTS, txid, self._text_body(text, voice))
        self.sock.sendto(packet, self.addr)
        deadline = time.time() + self.timeout
        idle_limit = 4 if len(text) <= 60 else 20  # 连续空闲超时次数（每次 5s 套接字超时）
        idle = 0
        assembler = _AudioAssembler(col)
        while time.time() < deadline and not col.done:
            try:
                packet, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                idle += 1
                if idle >= idle_limit:
                    break
                continue
            idle = 0
            if len(packet) < 7 or packet[:4] != MAGIC:
                continue
            ptype, rid = struct.unpack(">BH", packet[4:7])
            if rid != txid:
                continue
            body = packet[7:]
            if ptype in (UDP_RESP_META, UDP_RESP_ERROR):
                if len(body) < 2:
                    continue
                (mlen,) = struct.unpack(">H", body[:2])
                meta = json.loads(body[2 : 2 + mlen].decode("utf-8"))
                col.feed(meta)
            elif ptype == UDP_RESP_AUDIO:
                if len(body) >= 2:
                    (seq,) = struct.unpack(">H", body[:2])
                    assembler.push(seq, body[2:])
            elif ptype == UDP_RESP_END:
                assembler.flush()
                col.done = True
        assembler.flush()
        return col.result()


def make_transport(protocol: str, host: str, port: int):
    protocol = protocol.lower()
    if protocol == "http":
        return HttpTransport(host, port)
    if protocol == "tcp":
        return TcpTransport(host, port)
    if protocol == "udp":
        return UdpTransport(host, port)
    raise ValueError(f"未知协议: {protocol}")