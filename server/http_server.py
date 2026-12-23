"""HTTP 接入：REST + SSE 流式文本接口。"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any, Dict

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from .config import ServerConfig
from .engine import ConversationEngine
from .protocol import encode_frame

log = logging.getLogger("server.http")


async def _frames(engine: ConversationEngine, session_id: str, audio: bytes | None = None,
                  text: str | None = None, sample_rate: int = 16000,
                  voice: str | None = None):
    """把引擎事件编码成流式帧（与 TCP 协议一致）。"""
    seq = 0
    async for ev in engine.stream_chat(session_id, audio_bytes=audio, text=text,
                                       sample_rate=sample_rate, voice=voice):
        kind = ev["type"]
        if kind == "transcript":
            yield encode_frame({"type": "transcript", "transcript": ev["text"]})
        elif kind == "reply":
            yield encode_frame({
                "type": "reply", "reply": ev["text"], "format": "pcm16",
                "sample_rate": ev["sample_rate"], "timings": ev.get("timings", {}),
            })
        elif kind == "audio":
            yield encode_frame(
                {"type": "audio", "seq": seq, "format": "pcm16", "sample_rate": ev["sample_rate"]},
                ev["pcm"],
            )
            seq += 1
        elif kind == "sentence":
            yield encode_frame({
                "type": "sentence", "text": ev["text"], "index": ev["index"],
                "total": ev["total"], "sample_rate": ev["sample_rate"],
            })
        elif kind == "done":
            yield encode_frame({
                "type": "end", "status": "ok", "session_id": session_id,
                "reply": ev.get("reply", ""), "timings": ev.get("timings", {}),
                "sample_rate": ev.get("sample_rate", 0), "audio_chunks": seq,
            })
        elif kind == "error":
            yield encode_frame({"type": "error", "status": "error", "error": ev["error"]})


async def _tts_frames(engine: ConversationEngine, text: str, voice: str | None = None):
    """文本转语音的流式帧序列：audio* -> end / error。"""
    seq = 0
    async for ev in engine.stream_tts(text, voice):
        kind = ev["type"]
        if kind == "audio":
            yield encode_frame(
                {"type": "audio", "seq": seq, "format": "pcm16", "sample_rate": ev["sample_rate"]},
                ev["pcm"],
            )
            seq += 1
        elif kind == "done":
            yield encode_frame({
                "type": "end", "status": "ok", "text": ev.get("text", ""),
                "timings": ev.get("timings", {}), "sample_rate": ev.get("sample_rate", 0),
                "audio_chunks": seq,
            })
        elif kind == "error":
            yield encode_frame({"type": "error", "status": "error", "error": ev["error"]})


def create_app(engine: ConversationEngine, cfg: ServerConfig) -> FastAPI:
    app = FastAPI(title="EchoLearn 语音对话服务", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> Dict[str, Any]:
        return {"status": "ok", "info": engine.info()}

    @app.get("/api/v1/info")
    async def info() -> Dict[str, Any]:
        return {"status": "ok", "info": engine.info()}

    @app.get("/api/v1/voices")
    async def voices() -> Dict[str, Any]:
        """可用人声列表；请求里带 voice=id 即可指定合成人声。"""
        items = engine.voices()
        default = next((v["id"] for v in items if v.get("default")), items[0]["id"] if items else "")
        return {"status": "ok", "default": default, "voices": items}

    @app.post("/api/v1/session/{session_id}/reset")
    async def reset(session_id: str) -> Dict[str, Any]:
        engine.reset_session(session_id)
        return {"status": "ok", "session_id": session_id}

    @app.post("/api/v1/chat")
    async def chat(request: Request) -> Response:
        """语音对话：请求体为 WAV 文件或 16k 单声道 PCM16 裸流。

        查询参数：
          session_id   会话标识（缺省自动生成，响应会返回）
          sample_rate  裸 PCM 采样率，默认 16000
          binary=1     直接返回 WAV 音频（识别/回复文本放响应头，base64）
        """
        body = await request.body()
        query = request.query_params
        content_type = request.headers.get("content-type", "")
        try:
            sample_rate = int(query.get("sample_rate") or request.headers.get("x-sample-rate") or 16000)
        except ValueError:
            return JSONResponse({"status": "error", "error": "sample_rate 参数不合法"}, status_code=400)
        voice = str(query.get("voice") or "").strip() or None

        if content_type.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("audio") or form.get("file")
            if upload is not None:
                body = await upload.read()
            session_id = str(form.get("session_id") or query.get("session_id") or "default")
        else:
            session_id = str(query.get("session_id") or "default")

        if not body:
            return JSONResponse({"status": "error", "error": "请求体为空"}, status_code=400)

        if query.get("stream") in ("1", "true", "yes"):
            return StreamingResponse(
                _frames(engine, session_id, audio=body, sample_rate=sample_rate, voice=voice),
                media_type="application/octet-stream",
            )

        try:
            result = await engine.chat_audio(session_id, body, sample_rate, voice)
        except Exception as exc:
            log.exception("HTTP 语音对话失败")
            return JSONResponse({"status": "error", "error": str(exc)}, status_code=500)

        if query.get("binary") in ("1", "true", "yes"):
            return Response(
                content=result.wav,
                media_type="audio/wav",
                headers={
                    "X-Session-Id": result.session_id,
                    "X-Transcript-B64": base64.b64encode(result.transcript.encode()).decode(),
                    "X-Reply-B64": base64.b64encode(result.reply.encode()).decode(),
                    "X-Audio-Sample-Rate": str(result.sample_rate),
                    "X-Timings": json.dumps(result.timings),
                },
            )
        return {
            "status": "ok",
            "session_id": result.session_id,
            "transcript": result.transcript,
            "reply": result.reply,
            "timings": result.timings,
            "audio": {
                "format": "wav",
                "sample_rate": result.sample_rate,
                "data_b64": base64.b64encode(result.wav).decode(),
            },
        }

    @app.post("/api/v1/chat/text")
    async def chat_text(payload: Dict[str, Any], request: Request):
        """纯文本对话；带 stream=1 时返回流式音频帧。"""
        session_id = str(payload.get("session_id") or "default")
        text = str(payload.get("text", ""))
        voice = str(payload.get("voice") or request.query_params.get("voice") or "").strip() or None
        if request.query_params.get("stream") in ("1", "true", "yes"):
            return StreamingResponse(_frames(engine, session_id, text=text, voice=voice),
                                     media_type="application/octet-stream")
        need_audio = bool(payload.get("tts", True))
        try:
            result = await engine.chat_text(session_id, text, voice, tts=need_audio)
        except Exception as exc:
            return JSONResponse({"status": "error", "error": str(exc)}, status_code=400)
        resp: Dict[str, Any] = {
            "status": "ok",
            "session_id": result.session_id,
            "reply": result.reply,
            "timings": result.timings,
        }
        if need_audio:
            resp["audio"] = {
                "format": "wav",
                "sample_rate": result.sample_rate,
                "data_b64": base64.b64encode(result.wav).decode(),
            }
        return resp

    @app.post("/api/v1/tts")
    async def tts(request: Request) -> Response:
        """文本转语音（不进大模型，直接合成并导出音频）。

        请求体：JSON {"text": "..."} 或纯文本（Content-Type: text/plain）；
        查询参数：
          text=...    文本也可以放在查询串里
          stream=1    返回帧流（audio* -> end），可边收边播
          binary=1    直接返回 WAV 文件（audio/wav），适合 Unity 下载导出
        默认返回 JSON（含 base64 WAV 与耗时）。
        """
        query = request.query_params
        body = await request.body()
        content_type = request.headers.get("content-type", "")
        text = ""
        voice = ""
        if content_type.startswith("application/json"):
            try:
                payload = json.loads(body or b"{}") or {}
            except Exception:
                payload = {}
            text = str(payload.get("text", ""))
            voice = str(payload.get("voice", ""))
        elif body:
            text = body.decode("utf-8", "ignore")
        text = (text or query.get("text") or "").strip()
        voice = (voice or query.get("voice") or "").strip() or None
        if not text:
            return JSONResponse({"status": "error", "error": "text 不能为空"}, status_code=400)

        if query.get("stream") in ("1", "true", "yes"):
            return StreamingResponse(_tts_frames(engine, text, voice), media_type="application/octet-stream")
        try:
            result = await engine.tts_wav(text, voice)
        except Exception as exc:
            log.exception("TTS 合成失败")
            return JSONResponse({"status": "error", "error": str(exc)}, status_code=500)

        if query.get("binary") in ("1", "true", "yes"):
            return Response(
                content=result.wav,
                media_type="audio/wav",
                headers={
                    "X-Audio-Sample-Rate": str(result.sample_rate),
                    "X-Timings": json.dumps(result.timings),
                    "Content-Disposition": 'attachment; filename="tts.wav"',
                },
            )
        return {
            "status": "ok",
            "text": text,
            "timings": result.timings,
            "audio": {
                "format": "wav",
                "sample_rate": result.sample_rate,
                "data_b64": base64.b64encode(result.wav).decode(),
            },
        }

    @app.post("/api/v1/chat/stream")
    async def chat_stream(payload: Dict[str, Any]) -> StreamingResponse:
        """SSE 流式文本回复（浏览器/前端逐字显示用）。"""
        session_id = str(payload.get("session_id") or "default")
        text = str(payload.get("text", "")).strip()
        if not text:
            return JSONResponse({"status": "error", "error": "text 不能为空"}, status_code=400)

        async def event_gen():
            try:
                async for piece in engine.stream_text(session_id, text):
                    yield f"data: {json.dumps({'delta': piece}, ensure_ascii=False)}\n\n"
                yield "data: {\"done\": true}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    return app