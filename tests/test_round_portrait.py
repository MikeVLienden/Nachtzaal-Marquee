"""Verify the returned portrait pixels, not just the QML outline."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage, QColor
from app.cast_portrait import circular_png, cast_source

picture = QImage(320, 180, QImage.Format.Format_RGB32)
picture.fill(QColor('#fb1144'))
data = QByteArray()
buf = QBuffer(data)
assert buf.open(QIODevice.OpenModeFlag.WriteOnly) and picture.save(buf, 'PNG')
out = QImage.fromData(circular_png(bytes(data)))
assert (out.width(), out.height()) == (192, 192)
for x, y in [(0, 0), (0, 191), (191, 0), (191, 191), (0, 95), (95, 0)]:
    assert out.pixelColor(x, y).alpha() == 0, (x, y)
assert out.pixelColor(96, 96).name() == '#fb1144'
assert any(0 < out.pixelColor(x, y).alpha() < 255 for x in range(10, 63) for y in range(10, 63))
assert cast_source('/library/metadata/4/thumb/5')
assert not cast_source('/library/metadata/../thumb/5')
print('PASS: centered circular portrait, transparent outer corners and antialiased edge.')
