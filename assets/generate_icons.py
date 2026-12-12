"""Generates assets/icon.png and assets/icon.ico (run once; both files are committed).

    .venv\\Scripts\\python.exe assets\\generate_icons.py
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,  # noqa: E402
                           QPen, QRadialGradient)

HERE = Path(__file__).resolve().parent


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size
    r = QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92)
    grad = QLinearGradient(r.topLeft(), r.bottomRight())
    grad.setColorAt(0, QColor("#6AA2FF"))
    grad.setColorAt(1, QColor("#2F62D8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(r, s * 0.23, s * 0.23)
    # soft highlight
    hl = QRadialGradient(QPointF(s * 0.3, s * 0.2), s * 0.7)
    hl.setColorAt(0, QColor(255, 255, 255, 70))
    hl.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(QBrush(hl))
    p.drawRoundedRect(r, s * 0.23, s * 0.23)
    # record ring + dot
    c = QPointF(s * 0.5, s * 0.5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 235), s * 0.075, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawEllipse(c, s * 0.26, s * 0.26)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawEllipse(c, s * 0.115, s * 0.115)
    p.end()
    return img


def main() -> None:
    app = QGuiApplication(sys.argv)  # noqa: F841
    render(512).save(str(HERE / "icon.png"))
    from PIL import Image

    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = Image.open(HERE / "icon.png").convert("RGBA")
    base.save(HERE / "icon.ico", sizes=[(n, n) for n in sizes])
    print("wrote", HERE / "icon.png", HERE / "icon.ico")


if __name__ == "__main__":
    main()
