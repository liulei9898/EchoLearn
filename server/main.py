"""服务端统一入口：一条命令同时启动 HTTP / TCP / UDP。

用法示例：
  python -m server.main --protocol http,tcp,udp
  python -m server.main --protocol http --http-port 9000
  python -m server.main --model qwen2.5-3b-instruct-q4km     # 用清单里的推荐模型
  python -m server.main --model-path D:/models/xxx.gguf      # 直接用指定 GGUF
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import List

import uvicorn

from .config import load_config
from .engine import ConversationEngine
from .http_server import create_app
from .models_registry import find_entry, local_model_path
from .tcp_server import TcpVoiceServer
from .udp_server import UdpVoiceServer

log = logging.getLogger("server")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="千火-4B 语音对话服务")
    ap.add_argument("--config", default=None, help="配置文件路径，默认 config.yaml")
    ap.add_argument("--protocol", default=None, help="启用的协议，逗号分隔：http,tcp,udp")
    ap.add_argument("--host", default=None, help="监听地址，覆盖配置文件")
    ap.add_argument("--http-port", type=int, default=None)
    ap.add_argument("--tcp-port", type=int, default=None)
    ap.add_argument("--udp-port", type=int, default=None)
    ap.add_argument("--model", default=None, help="推荐模型 id（见 assets/models.yaml），覆盖配置里的 model_path")
    ap.add_argument("--model-path", default=None, help="GGUF 文件路径，覆盖配置里的 model_path")
    return ap.parse_args()


def _apply_model_override(cfg, model_id: str | None, model_path: str | None) -> None:  # noqa: ANN001
    """运行期切换大模型：--model-path 优先，其次按 --model 从清单里找已下载的模型。"""
    if model_path:
        cfg.llm.model_path = str(Path(model_path).expanduser().resolve())
        return
    if not model_id:
        return
    entry = find_entry(model_id)
    if entry is None:
        raise SystemExit(f"未在 assets/models.yaml 找到模型: {model_id}")
    path = local_model_path(entry)
    if not path:
        raise SystemExit(f"模型未下载: {model_id}（请先在服务端界面「模型管理」里下载）")
    cfg.llm.model_path = path


async def serve(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    if args.protocol:
        cfg.server.enable = [p.strip().lower() for p in args.protocol.split(",") if p.strip()]
    if args.host:
        cfg.server.host = args.host
    for name in ("http_port", "tcp_port", "udp_port"):
        if getattr(args, name) is not None:
            setattr(cfg.server, name, getattr(args, name))
    _apply_model_override(cfg, args.model, args.model_path)

    log.info("加载模型，请稍候 ...")
    engine = ConversationEngine(cfg)
    info = engine.info()
    log.info("模型就绪: %s", info)

    tasks: List[asyncio.Task] = []
    stop_event = asyncio.Event()

    tcp: TcpVoiceServer | None = None
    udp: UdpVoiceServer | None = None
    try:
        if "http" in cfg.server.enable:
            app = create_app(engine, cfg.server)
            config = uvicorn.Config(
                app,
                host=cfg.server.host,
                port=cfg.server.http_port,
                log_level="warning",
                access_log=False,
            )
            uv = uvicorn.Server(config)
            tasks.append(asyncio.create_task(uv.serve(), name="http"))
            log.info("HTTP 服务已启动 http://%s:%s", cfg.server.host, cfg.server.http_port)

        if "tcp" in cfg.server.enable:
            tcp = TcpVoiceServer(engine, cfg.server)
            await tcp.start()
            tasks.append(asyncio.create_task(stop_event.wait(), name="tcp"))

        if "udp" in cfg.server.enable:
            udp = UdpVoiceServer(engine, cfg.server)
            await udp.start()

        print(
            f"\n==== EchoLearn 语音对话服务已就绪 ====\n"
            f"  LLM : {info['llm']['model']}  (GPU卸载={info['llm']['gpu_offload']})\n"
            f"  STT : {info['stt']['model']}  ({info['stt']['device']}/{info['stt']['compute_type']})\n"
            f"  TTS : {info['tts']['voice']}  ({info['tts']['sample_rate']}Hz)\n"
            f"  HTTP: http://{cfg.server.host}:{cfg.server.http_port}  (POST /api/v1/chat)\n"
            f"  TCP : {cfg.server.host}:{cfg.server.tcp_port}\n"
            f"  UDP : {cfg.server.host}:{cfg.server.udp_port}\n"
            f"  停止: Ctrl+C\n",
            flush=True,
        )

        # 任意服务退出则整体退出；Ctrl+C 由外层捕获
        if tasks:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        else:
            await stop_event.wait()
        stop_event.set()
    finally:
        # 退出前先关闭监听，再释放推理资源，避免端口残留占用（尤其是 UDP）
        if tcp is not None:
            await tcp.stop()
        if udp is not None:
            await udp.stop()
        engine.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(serve(args))
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
    finally:
        loop.close()


if __name__ == "__main__":
    main()