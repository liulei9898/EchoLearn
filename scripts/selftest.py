"""全链路自测：合成一句问话 -> 识别 -> 对话大模型回复 -> 语音合成。

用法：
  python scripts/selftest.py --local                # 直接测本地流水线（不需要起服务）
  python scripts/selftest.py --host 127.0.0.1       # 测已启动服务的 HTTP/TCP/UDP 接口
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / ".selftest"
QUESTION = "你好，请用一句话介绍一下你自己。"


def make_question_wav() -> bytes:
    """用 Piper 合成测试问话，作为 STT 的输入。"""
    from server.config import load_config
    from server.tts import SpeechSynthesizer

    cfg = load_config()
    tts = SpeechSynthesizer(cfg.tts)
    wav, _sr = tts.synthesize_wav(QUESTION)
    OUT.mkdir(exist_ok=True)
    (OUT / "question.wav").write_bytes(wav)
    print(f"[自测] 测试问话已合成 {len(wav)/1024:.0f}KB -> .selftest/question.wav")
    return wav


async def test_local(wav: bytes) -> None:
    from server.config import load_config
    from server.engine import ConversationEngine

    t0 = time.time()
    engine = ConversationEngine(load_config())
    print(f"[自测] 模型加载 {time.time()-t0:.1f}s")
    result = await engine.chat_text("selftest", "你好，请用一句话介绍一下你自己。")
    print(f"[自测] 文本链路  问：{result.transcript}\n             答：{result.reply}")
    print(f"[自测] 耗时：{result.timings}")
    if result.wav:
        (OUT / "reply_text.wav").write_bytes(result.wav)

    audio_result = await engine.chat_audio("selftest", wav)
    print(f"[自测] 语音链路  识别：{audio_result.transcript}\n             回复：{audio_result.reply}")
    print(f"[自测] 耗时：{audio_result.timings}")
    if audio_result.wav:
        (OUT / "reply_audio.wav").write_bytes(audio_result.wav)
        print("[自测] 回复语音 -> .selftest/reply_audio.wav")
    engine.close()


def test_network(wav: bytes, host: str, protocols: list[str]) -> None:
    from client.transports import make_transport

    ports = {"http": 8000, "tcp": 8001, "udp": 8002}
    for proto in protocols:
        try:
            transport = make_transport(proto, host, ports[proto])
            t0 = time.time()
            reply = transport.chat(f"selftest-{proto}", wav)
            print(
                f"[自测][{proto.upper()}] 识别：{reply.transcript}\n"
                f"              回复：{reply.reply}\n"
                f"              音频 {len(reply.wav)/1024:.0f}KB，首包 {reply.first_audio:.2f}s，"
                f"往返 {time.time()-t0:.2f}s，服务端 {reply.timings}"
            )
            if reply.wav:
                (OUT / f"reply_{proto}.wav").write_bytes(reply.wav)
        except Exception as exc:
            print(f"[自测][{proto.upper()}] 失败：{exc}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", action="store_true", help="测试本地流水线")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--protocols", default="http,tcp,udp")
    args = ap.parse_args()

    wav = make_question_wav()
    if args.local:
        asyncio.run(test_local(wav))
    else:
        test_network(wav, args.host, [p.strip() for p in args.protocols.split(",") if p.strip()])


if __name__ == "__main__":
    main()