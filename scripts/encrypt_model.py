"""把 GGUF 模型加密成 .elmm 并生成 license.key（发行给他人时用）。

常用流程：

  # 发布方（自己机器）：
  python scripts/encrypt_model.py -i models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf

  # 客户机器上先取机器码，发给你：
  python scripts/encrypt_model.py --show-machine

  # 用客户机器码给指定用户出授权（模型只在这一台机器可用）：
  python scripts/encrypt_model.py -i models/xxx.gguf --reuse-license --bind <客户机器码>

  # 可选到期日（YYYY-MM-DD）：
  python scripts/encrypt_model.py -i models/xxx.gguf --expires 2027-12-31

生成物：
  models/xxx.elmm   加密模型（替换原 .gguf 使用）
  license.key       授权文件（与 EchoLearnServer.exe 同目录，切勿外传）

加密后在 config*.yaml 里把 llm.model_path 指向 .elmm 文件即可，服务端启动时自动解密到
临时文件（退出即删除），界面上模型下拉会把它当成已就绪。
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.model_crypto import (  # noqa: E402
    ENC_SUFFIX,
    ModelCryptoError,
    encrypt_file,
    load_license,
    machine_id,
    write_license,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="EchoLearn 模型加密工具（AES-256-GCM）")
    ap.add_argument("-i", "--input", help="明文 GGUF 路径")
    ap.add_argument("-o", "--output", help="输出 .elmm 路径，默认与输入同目录同名")
    ap.add_argument("--license", default=str(ROOT / "license.key"),
                    help="授权文件路径（默认项目根目录 license.key）")
    ap.add_argument("--reuse-license", action="store_true",
                    help="沿用已有 license.key 的密钥，不重新生成")
    ap.add_argument("--bind", nargs="?", const=machine_id(), default="",
                    help="绑定机器码：不带值=本机；带值=指定机器（见 --show-machine）")
    ap.add_argument("--expires", default="", help="到期日 YYYY-MM-DD（可选）")
    ap.add_argument("--show-machine", action="store_true", help="只打印本机机器码")
    ap.add_argument("--force", action="store_true", help="输出文件已存在时覆盖")
    args = ap.parse_args()

    if args.show_machine:
        print(machine_id())
        return 0
    if not args.input:
        ap.error("缺少 -i/--input")

    src = Path(args.input)
    if not src.exists():
        print(f"找不到输入文件：{src}")
        return 1
    dst = Path(args.output) if args.output else src.with_suffix(ENC_SUFFIX)
    if dst.exists() and not args.force:
        print(f"输出已存在：{dst}（加 --force 覆盖）")
        return 1

    lic_path = Path(args.license)
    if args.reuse_license:
        if not lic_path.exists():
            print(f"没有可沿用的授权文件：{lic_path}")
            return 1
        os.environ["ECHOLEARN_LICENSE"] = str(lic_path)
        key = load_license(reload=True).key
        print(f"沿用授权：{lic_path}")
    else:
        key = os.urandom(32)
        write_license(lic_path, key, machine=args.bind, expires=args.expires)
        print(f"已生成授权：{lic_path}"
              f"{'（绑定机器 ' + args.bind + '）' if args.bind else '（未绑定机器）'}"
              f"{'（到期 ' + args.expires + '）' if args.expires else ''}")

    size_gb = src.stat().st_size / 1024 ** 3
    print(f"加密 {src.name}（{size_gb:.2f} GB）-> {dst.name} ...")
    try:
        encrypt_file(src, dst, key)
    except ModelCryptoError as exc:
        print(f"失败：{exc}")
        return 1
    print(f"完成：{dst}（{dst.stat().st_size / 1024 ** 3:.2f} GB）")
    print("\n下一步：")
    print(f"  1) config*.yaml 里 llm.model_path 改成 models\\{dst.name}")
    print(f"  2) 把 license.key 与 EchoLearnServer.exe 放在同一目录一起分发")
    print(f"  3) 客户机上可用 python scripts/encrypt_model.py --show-machine 取机器码")
    print(f"  4) 授权文件内容预览：key={base64.b64encode(key).decode()[:8]}…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())