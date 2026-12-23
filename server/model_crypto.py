"""GGUF 模型加密容器（AES-256-GCM 分块，后缀 .elmm）。

分发时把明文 GGUF 换成 .elmm + license.key，避免别人直接拷走模型拿去商用：

- 文件格式：ELM1 头（KDF 迭代数 / salt / nonce 前缀 / 分块大小）+ 若干 8MB 加密块，
  每块独立 GCM tag，AAD 绑定块序号，防止拼接/换序。
- 密钥：由 license.key 提供 32 字节主密钥，PBKDF2-HMAC-SHA256 派生。
- license.key 可绑定机器指纹（machine=）与到期日（expires=），不匹配直接拒绝解密。
- 启动时解密到临时目录（进程退出或 engine.close() 时删除），llama.cpp 只看到临时明文。

注意：纯 Python + 本地文件无法做到「绝对不可破解」，这层保护挡住的是「拷走即用」和
随手改配置；真要对抗逆向，需要原生加密加载器或联网授权。
"""
from __future__ import annotations

import atexit
import base64
import hashlib
import os
import platform
import shutil
import struct
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, Optional, Tuple

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .config import ROOT

MAGIC = b"ELM1"
VERSION = 1
ENC_SUFFIX = ".elmm"
CHUNK_SIZE = 8 * 1024 * 1024
KDF_ITER = 200_000
HEADER_LEN = 4 + 1 + 4 + 16 + 8 + 4

_LICENSE: Optional["License"] = None
_TMP_DIR: Optional[Path] = None
_CACHE: Dict[str, Tuple[float, int, str]] = {}


class ModelCryptoError(RuntimeError):
    """加密模型 / 授权文件相关错误。"""


@dataclass
class License:
    key: bytes
    machine: str = ""
    expires: str = ""
    path: str = ""


# ---------------------------------------------------------------- 机器指纹
def machine_id() -> str:
    """机器指纹（Windows 读 MachineGuid，其它平台用 MAC + 主机名），16 位十六进制。"""
    guid = ""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography") as k:
                guid = str(winreg.QueryValueEx(k, "MachineGuid")[0])
        except Exception:
            guid = ""
    if not guid:
        guid = f"{uuid.getnode():012x}|{platform.node()}"
    return hashlib.sha256(guid.encode("utf-8")).hexdigest()[:16]


def is_encrypted(path: str | os.PathLike) -> bool:
    """按后缀或文件头判断是否为加密模型。"""
    p = Path(path)
    if p.suffix.lower() == ENC_SUFFIX:
        return True
    try:
        with open(p, "rb") as f:
            return f.read(4) == MAGIC
    except OSError:
        return False


# ---------------------------------------------------------------- 授权文件
def _candidates() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("ECHOLEARN_LICENSE")
    if env:
        out.append(Path(env))
    out += [Path(ROOT) / "license.key", Path(ROOT) / "assets" / "license.key"]
    return out


def load_license(reload: bool = False) -> License:
    """读取并校验 license.key（环境变量 ECHOLEARN_MODEL_KEY 可临时覆盖）。"""
    global _LICENSE
    if _LICENSE is not None and not reload:
        return _LICENSE

    env_key = os.environ.get("ECHOLEARN_MODEL_KEY", "").strip()
    if env_key:
        _LICENSE = License(key=_decode_key(env_key), path="env")
        return _LICENSE

    for path in _candidates():
        if not path.exists():
            continue
        data: Dict[str, str] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip().lower()] = v.strip()
        key = _decode_key(data.get("key", ""))
        lic = License(key=key, machine=data.get("machine", "").lower(),
                      expires=data.get("expires", ""), path=str(path))
        _validate(lic)
        _LICENSE = lic
        return lic

    raise ModelCryptoError(
        "缺少授权文件 license.key（应与程序放在同一目录）：\n"
        "  1) 向模型发布方索取 license.key；或\n"
        "  2) 运行 python scripts/encrypt_model.py 自行生成并加密模型。"
    )


def _decode_key(text: str) -> bytes:
    try:
        key = base64.b64decode(text, validate=True)
    except Exception as exc:
        raise ModelCryptoError("license.key 里的 key 不是合法 base64") from exc
    if len(key) != 32:
        raise ModelCryptoError("license.key 的 key 必须是 32 字节（base64 编码后 44 字符）")
    return key


def _validate(lic: License) -> None:
    if lic.machine and lic.machine != machine_id():
        raise ModelCryptoError(
            f"授权机器不匹配：license.key 绑定 {lic.machine}，本机 {machine_id()}。\n"
            "请向发布方索取本机授权，或用 ECHOLEARN_MODEL_KEY 临时指定密钥。"
        )
    if lic.expires:
        try:
            if date.today() > date.fromisoformat(lic.expires):
                raise ModelCryptoError(f"授权已于 {lic.expires} 到期，请联系模型发布方续期。")
        except ValueError as exc:
            raise ModelCryptoError(f"license.key 的 expires 格式应为 YYYY-MM-DD：{exc}") from exc


def write_license(path: str | os.PathLike, key: bytes, machine: str = "",
                  expires: str = "") -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = [
        "# EchoLearn 模型授权文件（请勿外传）",
        f"key={base64.b64encode(key).decode()}",
    ]
    if machine:
        body.append(f"machine={machine.lower()}")
    if expires:
        body.append(f"expires={expires}")
    p.write_text("\n".join(body) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------- 加解密
def _derive(key: bytes, salt: bytes, iterations: int) -> bytes:
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                      iterations=iterations).derive(key)


def encrypt_file(src: str | os.PathLike, dst: str | os.PathLike, key: bytes,
                 chunk_size: int = CHUNK_SIZE, iterations: int = KDF_ITER) -> Path:
    """把明文模型加密为 .elmm；返回输出路径。"""
    src, dst = Path(src), Path(dst)
    if not src.exists():
        raise FileNotFoundError(src)
    salt, nonce_prefix = os.urandom(16), os.urandom(8)
    aes_key = _derive(key, salt, iterations)
    tmp = dst.with_suffix(dst.suffix + ".part")
    with open(src, "rb") as fin, open(tmp, "wb") as fout:
        fout.write(MAGIC + bytes([VERSION]) + struct.pack(">I", iterations) + salt +
                   nonce_prefix + struct.pack(">I", chunk_size))
        index = 0
        while True:
            data = fin.read(chunk_size)
            if not data:
                break
            nonce = nonce_prefix + struct.pack(">I", index)
            sealed = AESGCM(aes_key).encrypt(nonce, data, struct.pack(">I", index))
            fout.write(struct.pack(">I", len(sealed) - 16) + sealed[-16:] + sealed[:-16])
            index += 1
    shutil.move(str(tmp), str(dst))
    return dst


def _tmp_dir() -> Path:
    global _TMP_DIR
    if _TMP_DIR is None:
        _purge_stale()
        _TMP_DIR = Path(tempfile.mkdtemp(prefix="echolearn_model_"))
        atexit.register(cleanup)
    return _TMP_DIR


def _purge_stale(max_age_hours: float = 6.0) -> None:
    """清理上次异常退出留下的临时明文模型（超过 6 小时的才动，避免误删并行实例）。"""
    base = Path(tempfile.gettempdir())
    cutoff = time.time() - max_age_hours * 3600
    for child in base.glob("echolearn_model_*"):
        try:
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass


def cleanup() -> None:
    """删除本进程解出的临时明文模型。"""
    global _TMP_DIR
    _CACHE.clear()
    if _TMP_DIR is not None:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)
        _TMP_DIR = None


def decrypt_to_temp(enc_path: str | os.PathLike, lic: Optional[License] = None) -> Path:
    """解密到进程私有临时目录（同一文件只解一次），返回明文路径。"""
    src = Path(enc_path)
    stat = src.stat()
    cache_key = str(src.resolve())
    hit = _CACHE.get(cache_key)
    if hit and hit[0] == stat.st_mtime and hit[1] == stat.st_size and Path(hit[2]).exists():
        return Path(hit[2])

    lic = lic or load_license()
    with open(src, "rb") as fin:
        head = fin.read(HEADER_LEN)
        if len(head) < HEADER_LEN or head[:4] != MAGIC:
            raise ModelCryptoError(f"不是有效的加密模型：{src}")
        version = head[4]
        if version != VERSION:
            raise ModelCryptoError(f"不支持的加密模型版本：{version}")
        (iterations,) = struct.unpack(">I", head[5:9])
        salt, nonce_prefix = head[9:25], head[25:33]
        (chunk_size,) = struct.unpack(">I", head[33:37])
        aes_key = _derive(lic.key, salt, iterations)

        out = _tmp_dir() / (src.stem + ".gguf")
        with open(out, "wb") as fout:
            index = 0
            while True:
                head_len = fin.read(4)
                if len(head_len) < 4:
                    break
                (ct_len,) = struct.unpack(">I", head_len)
                tag = fin.read(16)
                body = fin.read(ct_len)
                if len(tag) < 16 or len(body) < ct_len:
                    raise ModelCryptoError("加密模型被截断或已损坏")
                nonce = nonce_prefix + struct.pack(">I", index)
                try:
                    fout.write(AESGCM(aes_key).decrypt(nonce, body + tag,
                                                       struct.pack(">I", index)))
                except Exception as exc:
                    raise ModelCryptoError("解密失败：密钥不匹配或文件被篡改") from exc
                index += 1
    with open(out, "rb") as f:
        if f.read(4) != b"GGUF":
            out.unlink(missing_ok=True)
            raise ModelCryptoError("解密结果不是 GGUF 模型：密钥或文件不匹配")
    _CACHE[cache_key] = (stat.st_mtime, stat.st_size, str(out))
    return out


def prepare_model_path(path: str | os.PathLike) -> str:
    """明文直接返回；.elmm 先解密成临时文件再返回路径。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"模型文件不存在: {p}")
    if not is_encrypted(p):
        return str(p)
    started = time.time()
    out = decrypt_to_temp(p)
    print(f"[crypto] 已解密模型 {p.name} -> 临时文件（{time.time() - started:.1f}s）", flush=True)
    return str(out)