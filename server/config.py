"""配置加载：把 config.yaml 转成数据类，路径统一相对程序目录解析。

源码运行时基准目录为项目根；PyInstaller 打包后为 exe 所在目录，
因此 models / config.yaml 放在 exe 旁边即可被找到。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List

import yaml


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


ROOT = _base_dir()


def _resolve(path: str) -> str:
    p = Path(path)
    return str(p if p.is_absolute() else (ROOT / p).resolve())


def _build(cls, data: Dict[str, Any]):
    """按字段名从 dict 构建数据类，忽略未知键，路径字段自动转绝对路径。"""
    kwargs = {}
    for f in fields(cls):
        if f.name in data:
            kwargs[f.name] = data[f.name]
    obj = cls(**kwargs)
    for name in getattr(cls, "PATH_FIELDS", ()):  # 路径字段
        setattr(obj, name, _resolve(str(getattr(obj, name))))
    return obj


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    http_port: int = 8000
    tcp_port: int = 8001
    udp_port: int = 8002
    enable: List[str] = field(default_factory=lambda: ["http", "tcp", "udp"])
    max_audio_seconds: int = 60
    max_audio_workers: int = 1
    history_turns: int = 6
    session_ttl: int = 1800


@dataclass
class LLMConfig:
    PATH_FIELDS = ("model_path",)

    model_path: str = "models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    n_gpu_layers: int = 99
    n_ctx: int = 8192
    n_batch: int = 512
    n_threads: int = 8
    temperature: float = 0.7
    top_p: float = 0.8
    top_k: int = 20
    min_p: float = 0.0
    repeat_penalty: float = 1.05
    max_tokens: int = 400
    system_prompt: str = "你是一个语气自然、回答简洁的语音助手。"


@dataclass
class STTConfig:
    PATH_FIELDS = ("download_root",)

    model: str = "large-v3-turbo"
    device: str = "auto"
    compute_type: str = "auto"
    language: str = "zh"
    beam_size: int = 5
    vad_filter: bool = True
    download_root: str = "models/whisper"


@dataclass
class TTSConfig:
    PATH_FIELDS = ("voice_model", "cosyvoice_dir", "cosyvoice_model", "prompt_wav", "voices_file")

    engine: str = "cosyvoice2"  # cosyvoice2（自然女声）/ piper（轻量离线）
    voice_model: str = "models/piper/zh_CN-huayan-medium.onnx"
    cosyvoice_dir: str = "third_party/CosyVoice-main"
    cosyvoice_model: str = "models/CosyVoice2-0.5B"
    voices_file: str = "assets/voices/voices.yaml"  # 人声清单（多音色）
    voice: str = "kid_safety"  # 默认人声 id（见人声清单）
    prompt_wav: str = "assets/zero_shot_prompt.wav"
    prompt_text: str = "希望你以后能够做的比我还好呦。"
    instruct: str = ""  # 自然语言语气指令（CosyVoice2 指令模式），留空则用零样本克隆
    speed: float = 1.0
    fp16: bool = False  # 实测 fp32 在本机更快（fp16 自动转换开销大）
    length_scale: float = 1.0
    noise_scale: float = 0.667
    noise_w: float = 0.8
    max_chars: int = 400


@dataclass
class AppConfig:
    server: ServerConfig = field(default_factory=ServerConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)


def load_config(path: str | Path | None = None) -> AppConfig:
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    raw: Dict[str, Any] = {}
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return AppConfig(
        server=_build(ServerConfig, raw.get("server", {})),
        llm=_build(LLMConfig, raw.get("llm", {})),
        stt=_build(STTConfig, raw.get("stt", {})),
        tts=_build(TTSConfig, raw.get("tts", {})),
    )