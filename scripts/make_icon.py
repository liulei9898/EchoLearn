"""生成应用图标：assets/logo.png（512px）+ assets/app.ico（多尺寸）。

设计：圆角方形渐变底 + 白色麦克风 + 两侧声波弧线，与客户端深蓝主题一致。
运行：python scripts/make_icon.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
BASE = 1024  # 逻辑画布尺寸，按比例缩放到目标像素


def draw_logo(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / BASE, size / BASE)

    # ---------- 圆角方形渐变底 ----------
    rect = QRectF(24, 24, BASE - 48, BASE - 48)
    radius = 224
    bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
    bg.setColorAt(0.0, QColor("#5a9cff"))
    bg.setColorAt(0.55, QColor("#3a78ec"))
    bg.setColorAt(1.0, QColor("#2450c4"))

    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, bg)

    # 左上角高光
    glow = QRadialGradient(QPointF(300, 240), 620)
    glow.setColorAt(0.0, QColor(255, 255, 255, 70))
    glow.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillPath(path, glow)

    p.setClipPath(path)

    # ---------- 声波弧线（两侧） ----------
    for radius_wave, alpha, width in ((252, 150, 34), (322, 90, 30)):
        pen = QPen(QColor(255, 255, 255, alpha))
        pen.setWidth(width)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        r = QRectF(512 - radius_wave, 470 - radius_wave, radius_wave * 2, radius_wave * 2)
        p.drawArc(r, 128 * 16, 104 * 16)    # 左侧弧
        p.drawArc(r, -52 * 16, 104 * 16)    # 右侧弧

    # ---------- 麦克风 ----------
    body = QPainterPath()
    body.addRoundedRect(QRectF(414, 236, 196, 388), 98, 98)
    mic_grad = QLinearGradient(QPointF(414, 236), QPointF(610, 624))
    mic_grad.setColorAt(0.0, QColor("#ffffff"))
    mic_grad.setColorAt(1.0, QColor("#dfe9ff"))
    p.fillPath(body, mic_grad)

    # 麦克风内三条装饰格栅
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(58, 120, 236, 110))
    for y in (330, 424, 518):
        p.drawRoundedRect(QRectF(462, y, 100, 16), 8, 8)

    # 支架半圆 + 立柱 + 底座
    pen = QPen(QColor("#ffffff"))
    pen.setWidth(52)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(324, 372, 376, 376), 180 * 16, 180 * 16)
    p.drawLine(QPointF(512, 738), QPointF(512, 828))
    p.drawLine(QPointF(414, 842), QPointF(610, 842))

    p.end()
    return img


def ico_bytes(sizes=(16, 24, 32, 48, 64, 128, 256)) -> bytes:
    """把多张 PNG 打包成 ICO（Windows Vista+ 支持 PNG 压缩条目）。"""
    entries, blobs = b"", b""
    offset = 6 + 16 * len(sizes)
    for s in sizes:
        img = draw_logo(s)
        buf = QBuffer(QByteArray())
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        png = bytes(buf.data())
        buf.close()
        entries += struct.pack(
            "<BBBBHHII",
            0 if s >= 256 else s,  # 256 用 0 表示
            0 if s >= 256 else s,
            0,                      # 调色板数
            0,                      # 保留
            1,                      # 色彩平面
            32,                     # 位深
            len(png),
            offset,
        )
        blobs += png
        offset += len(png)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    return header + entries + blobs


def main() -> None:
    ASSETS.mkdir(exist_ok=True)

    logo = draw_logo(512)
    png_path = ASSETS / "logo.png"
    logo.save(str(png_path), "PNG")
    print(f"[icon] 已生成 {png_path}")

    ico_path = ASSETS / "app.ico"
    ico_path.write_bytes(ico_bytes())
    print(f"[icon] 已生成 {ico_path}（16~256 多尺寸）")


if __name__ == "__main__":
    main()