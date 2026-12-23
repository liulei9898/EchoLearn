"""TCP / UDP / HTTP 共用协议：JSON 元数据 + 二进制负载帧。

TCP 帧格式：  [4B 元数据长度 BE][JSON 元数据][音频/负载字节]
              元数据中的 payload_len 指明负载长度。

请求带 "stream": true 时，一次请求对应多帧流式响应（三者顺序一致）：
  {"type":"transcript","transcript":...}                       识别文本
  {"type":"reply","reply":...,"format":"pcm16","sample_rate":..} 回复文本
  {"type":"audio","seq":n,"format":"pcm16","sample_rate":..} + PCM16 分片（可边收边播）
  {"type":"end","reply":...,"timings":{...},"audio_chunks":n}   结束
  {"type":"error","error":...}                                  出错
HTTP 流式：POST /api/v1/chat?stream=1 或 /api/v1/chat/text?stream=1，响应体即上述帧序列。
不带 stream 时仍返回旧的单帧/JSON 结构（兼容旧客户端）。

UDP 数据报：  magic(4B "QVC1") + type(1B) + txid(2B BE) + 业务字段
              类型见 UDP_* 常量；流式时 META 依次携带 transcript/reply/end，AUDIO 连续分片。
"""
from __future__ import annotations

import asyncio
import json
import struct
from typing import Any, Dict, Optional, Tuple

MAGIC = b"QVC1"

UDP_REQ_START = 1     # 后续: meta_len(2B) + meta json
UDP_REQ_CHUNK = 2     # 后续: seq(2B) + 音频分片
UDP_REQ_END = 3       # 音频结束，开始推理
UDP_RESP_META = 4     # 后续: meta_len(2B) + meta json（识别/回复文本）
UDP_RESP_AUDIO = 5    # 后续: seq(2B) + 音频分片
UDP_RESP_END = 6      # 本次响应结束
UDP_RESP_ERROR = 7    # 后续: meta_len(2B) + {"error": ...}
UDP_REQ_TEXT = 8      # 后续: 文本长度(2B) + UTF-8 文本（纯文本对话）
                      #       可选尾部: 人声长度(2B) + UTF-8 人声 id
UDP_REQ_TTS = 9       # 后续: 文本长度(2B) + UTF-8 文本（纯文本转语音导出，响应为 WAV 分片）
                      #       可选尾部: 人声长度(2B) + UTF-8 人声 id
UDP_REQ_VOICES = 10   # 无业务字段：查询可用人声，响应 META 带 voices 列表
UDP_REQ_MODELS = 11   # 无业务字段：查询可用模型（对话模型 + 语音模型）
UDP_REQ_APPLY = 12    # 业务字段同 8：kind_len + kind("llm"/"tts") + value_len + 值

UDP_CHUNK_SIZE = 1100  # 单个数据报负载大小，保证低于局域网 MTU


def encode_frame(meta: Dict[str, Any], payload: bytes = b"") -> bytes:
    meta = dict(meta)
    meta["payload_len"] = len(payload)
    raw = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    return struct.pack(">I", len(raw)) + raw + payload


async def read_frame(reader: asyncio.StreamReader, max_meta: int = 64 * 1024,
                     max_payload: int = 64 * 1024 * 1024) -> Tuple[Dict[str, Any], bytes]:
    """读取一个完整帧；连接关闭时抛出 asyncio.IncompleteReadError。"""
    head = await reader.readexactly(4)
    (meta_len,) = struct.unpack(">I", head)
    if meta_len > max_meta:
        raise ValueError("元数据过长，协议不匹配")
    meta = json.loads((await reader.readexactly(meta_len)).decode("utf-8"))
    payload_len = int(meta.pop("payload_len", 0))
    if payload_len > max_payload:
        raise ValueError("负载过长")
    payload = await reader.readexactly(payload_len) if payload_len else b""
    return meta, payload


# ------------------------- UDP 报文工具 -------------------------
def udp_pack(ptype: int, txid: int, body: bytes = b"", seq: int = 0) -> bytes:
    head = MAGIC + struct.pack(">BH", ptype, txid)
    if ptype in (UDP_REQ_CHUNK, UDP_RESP_AUDIO):
        return head + struct.pack(">H", seq) + body
    return head + body


def udp_meta_body(meta: Dict[str, Any]) -> bytes:
    raw = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def udp_parse_meta(body: bytes) -> Dict[str, Any]:
    (meta_len,) = struct.unpack(">H", body[:2])
    return json.loads(body[2 : 2 + meta_len].decode("utf-8"))


def udp_unpack(data: bytes) -> Optional[Tuple[int, int, bytes]]:
    """返回 (type, txid, 剩余 body)，非法报文返回 None。"""
    if len(data) < 7 or data[:4] != MAGIC:
        return None
    ptype, txid = struct.unpack(">BH", data[4:7])
    return ptype, txid, data[7:]