"""对话大模型清单与下载管理。

清单在 assets/models.yaml（推荐模型 + 下载源），本模块负责：
  * 读取清单、判断本地是否已下载（按文件名通配 + 体积校验）
  * 列远程仓库里的 GGUF 文件（自动识别分片文件名，避免写死）
  * 断点续传下载（写入 *.part，完成后改名），支持进度回调与取消
  * 记录当前选用的模型到 settings.json，供服务启动时覆盖 llm.model_path

只依赖 requests / huggingface_hub（列文件），不引入额外依赖。
"""
from __future__ import annotations

import fnmatch
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import yaml

from shared.i18n import assets_dir, settings_path

DEFAULT_ENDPOINTS = ["https://hf-mirror.com", "https://huggingface.co"]
CHUNK = 1 << 20  # 1MB 写盘粒度


@dataclass
class ModelEntry:
    """清单里的一条推荐模型。"""

    id: str
    name: str
    repo: str
    file: str = "*.gguf"
    params: str = ""
    quant: str = ""
    size_gb: float = 0.0
    min_vram: float = 0.0
    note: str = ""

    @property
    def pattern(self) -> str:
        return self.file or "*.gguf"


class DownloadCancelled(Exception):
    """用户取消下载。"""


# ---------------------------------------------------------------- 清单
def catalog_path() -> Path:
    return assets_dir() / "models.yaml"


def models_dir() -> Path:
    from .config import ROOT  # 延迟导入，避免循环依赖

    return ROOT / "models"


def load_catalog() -> Tuple[List[ModelEntry], List[str]]:
    """返回（推荐模型列表, 下载源列表）；清单缺失时返回空列表。"""
    path = catalog_path()
    if not path.exists():
        return [], list(DEFAULT_ENDPOINTS)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return [], list(DEFAULT_ENDPOINTS)

    entries: List[ModelEntry] = []
    for row in raw.get("models") or []:
        if not isinstance(row, dict) or not row.get("id") or not row.get("repo"):
            continue
        entries.append(
            ModelEntry(
                id=str(row["id"]),
                name=str(row.get("name") or row["id"]),
                repo=str(row["repo"]),
                file=str(row.get("file") or "*.gguf"),
                params=str(row.get("params") or ""),
                quant=str(row.get("quant") or ""),
                size_gb=float(row.get("size_gb") or 0),
                min_vram=float(row.get("min_vram") or 0),
                note=str(row.get("note") or ""),
            )
        )
    endpoints = [str(e).rstrip("/") for e in (raw.get("endpoints") or DEFAULT_ENDPOINTS) if e]
    return entries, (endpoints or list(DEFAULT_ENDPOINTS))


def find_entry(model_id: str) -> Optional[ModelEntry]:
    for entry in load_catalog()[0]:
        if entry.id == model_id:
            return entry
    return None


# ---------------------------------------------------------------- 本地检测
def local_files(entry: ModelEntry) -> List[Path]:
    """models/ 目录下与该模型文件名通配匹配的模型（分片会返回多片）。

    同时接受加密分发文件：`xxx.gguf` 加密后叫 `xxx.elmm`，同样视为已就绪。
    """
    folder = models_dir()
    if not folder.is_dir():
        return []
    plain = entry.pattern.lower()
    enc = (plain[:-5] + ".elmm") if plain.endswith(".gguf") else plain
    hits = [
        f
        for f in folder.iterdir()
        if f.is_file() and (
            (f.suffix.lower() == ".gguf" and fnmatch.fnmatch(f.name.lower(), plain))
            or (f.suffix.lower() == ".elmm" and fnmatch.fnmatch(f.name.lower(), enc))
        )
    ]
    return sorted(hits, key=lambda p: (p.suffix.lower() != ".gguf", p.name))


def local_model_path(entry: ModelEntry) -> str:
    """已下载完成则返回首片路径（llama.cpp 会自动加载其余分片），否则返回空串。"""
    files = local_files(entry)
    if not files:
        return ""
    if entry.size_gb > 0:  # 体积校验，防止 .part 或半截文件被误判为已下载
        total_gb = sum(f.stat().st_size for f in files) / 1024 ** 3
        if total_gb < entry.size_gb * 0.9:
            return ""
    return str(files[0])


def is_downloaded(entry: ModelEntry) -> bool:
    return bool(local_model_path(entry))


# ---------------------------------------------------------------- 当前模型
def _read_settings() -> Dict[str, object]:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def active_model_id() -> str:
    return str(_read_settings().get("llm_model_id") or "")


def active_model_path() -> str:
    """settings.json 里记录的模型路径，文件不存在则返回空串。"""
    path = str(_read_settings().get("llm_model_path") or "")
    return path if path and Path(path).exists() else ""


def set_active_model(entry: Optional[ModelEntry], path: str = "") -> None:
    """写入当前模型；entry 为空时只记录自定义路径。"""
    data = _read_settings()
    data["llm_model_id"] = entry.id if entry else ""
    data["llm_model_path"] = str(path or (local_model_path(entry) if entry else ""))
    try:
        settings_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- 远程文件
def list_remote_files(entry: ModelEntry, endpoint: str, token: Optional[str] = None) -> List[str]:
    """列出仓库中匹配通配符的 GGUF 文件（分片按文件名排序）。"""
    from huggingface_hub import HfApi

    api = HfApi(endpoint=endpoint, token=token or None)
    files = api.list_repo_files(entry.repo)
    wanted = [
        f
        for f in files
        if f.lower().endswith(".gguf")
        and fnmatch.fnmatch(Path(f).name.lower(), entry.pattern.lower())
    ]
    return sorted(wanted)


def _download_file(url: str, dest: Path, progress: Callable[[str, int, int], None],
                   cancel: Optional[threading.Event]) -> Path:
    """单文件下载到 dest，已存在的 *.part 用 Range 续传。"""
    import requests

    part = dest.with_name(dest.name + ".part")
    pos = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={pos}-"} if pos else {}
    with requests.get(url, headers=headers, stream=True, timeout=60, allow_redirects=True) as resp:
        if resp.status_code == 416:  # 已完整，直接改名
            part.replace(dest)
            return dest
        if resp.status_code not in (200, 206):
            raise RuntimeError(f"HTTP {resp.status_code}：{url}")
        if resp.status_code == 200:  # 服务器不支持续传，从头下
            pos = 0
        total = pos + int(resp.headers.get("Content-Length") or 0)
        mode = "ab" if pos else "wb"
        with open(part, mode) as fh:
            for chunk in resp.iter_content(CHUNK):
                if cancel is not None and cancel.is_set():
                    raise DownloadCancelled()
                if not chunk:
                    continue
                fh.write(chunk)
                pos += len(chunk)
                progress(dest.name, pos, total)
    part.replace(dest)
    return dest


def download_model(entry: ModelEntry, progress: Callable[[str, int, int], None],
                   cancel: Optional[threading.Event] = None,
                   endpoints: Optional[List[str]] = None) -> List[Path]:
    """下载模型全部 GGUF 到 models/，返回本地文件列表。

    progress(文件名, 已下载字节, 总字节) 会在每个数据块后回调。
    """
    from huggingface_hub import hf_hub_url

    endpoints = endpoints or load_catalog()[1]
    names: List[str] = []
    base_url = ""
    last_err: Optional[Exception] = None
    for endpoint in endpoints:  # 依次尝试镜像 / 官方源
        try:
            names = list_remote_files(entry, endpoint)
        except Exception as exc:
            last_err = exc
            continue
        if names:
            base_url = endpoint
            break
    if not names:
        raise RuntimeError(f"无法获取 {entry.repo} 的文件列表：{last_err or '没有匹配的 GGUF 文件'}")

    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    for name in names:
        dest = folder / Path(name).name
        if dest.exists() and dest.stat().st_size > 0:  # 已存在则跳过
            saved.append(dest)
            continue
        url = hf_hub_url(repo_id=entry.repo, filename=name, endpoint=base_url)
        saved.append(_download_file(url, dest, progress, cancel))
    return saved