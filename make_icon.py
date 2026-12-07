"""Generate multi-resolution Windows .ico for HyperFetch DM using PyQt6."""

import os
import struct
from pathlib import Path
from PyQt6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QGuiApplication([])


def render_png(size: int) -> bytes:
    img = QImage(size, size, QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded dark-blue gradient badge
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#2563eb"))
    grad.setColorAt(1.0, QColor("#0f172a"))
    margin = size * 0.06
    r = size * 0.22
    p.setPen(QPen(QColor("#60a5fa"), max(1.0, size * 0.03)))
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(margin, margin, size - 2 * margin, size - 2 * margin), r, r)

    # Crisp downward bolt/arrow
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffffff"))
    cx = size * 0.5
    arrow = QPainterPath()
    arrow.moveTo(cx - size * 0.12, size * 0.24)
    arrow.lineTo(cx + size * 0.12, size * 0.24)
    arrow.lineTo(cx + size * 0.12, size * 0.50)
    arrow.lineTo(cx + size * 0.26, size * 0.50)
    arrow.lineTo(cx, size * 0.77)
    arrow.lineTo(cx - size * 0.26, size * 0.50)
    arrow.lineTo(cx - size * 0.12, size * 0.50)
    arrow.closeSubpath()
    p.drawPath(arrow)

    # Multi-segment accent bar at bottom
    colors = ["#34d399", "#60a5fa", "#34d399"]
    bar_y = size * 0.81
    bar_h = max(2.0, size * 0.07)
    total_w = size * 0.56
    start_x = cx - total_w / 2
    gap = size * 0.03
    seg_w = (total_w - gap * 2) / 3
    for i, c in enumerate(colors):
        p.setBrush(QColor(c))
        p.drawRoundedRect(QRectF(start_x + i * (seg_w + gap), bar_y, seg_w, bar_h), bar_h / 2, bar_h / 2)

    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(out_path: Path, sizes=(16, 32, 48, 64, 128, 256)) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pngs = [(s, render_png(s)) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries = bytearray()
    body = bytearray()
    for s, data in pngs:
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        body += data
        offset += len(data)
    out_path.write_bytes(header + entries + body)


if __name__ == "__main__":
    ico_path = Path(__file__).resolve().parent / "assets" / "hyperfetch.ico"
    build_ico(ico_path)
    print("Generated:", ico_path, ico_path.stat().st_size, "bytes")
