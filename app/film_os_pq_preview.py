"""Preview an HDR10-compatible PQ base as an SDR image; no dynamic metadata application."""

import numpy as np
from PySide6.QtGui import QImage

# ST 2084 EOTF. Produce absolute linear light in cd/m².
v = np.linspace(0, 1, 65536, dtype=np.float32)
p = v ** (1 / 78.84375)
PQ = 10000 * np.power(np.maximum(p - 0.8359375, 0) / (18.8515625 - 18.6875 * p), 1 / 0.1593017578125)
g = np.linspace(0, 1, 4096, dtype=np.float32)
SRGB = np.rint(255 * np.where(g <= 0.0031308, 12.92 * g, 1.055 * np.power(g, 1 / 2.4) - 0.055)).astype(np.uint8)


def pq_base(f):
    return int(f.color_trc) == 16 and int(f.color_primaries) == 9 and int(f.colorspace) == 9


def preview_image(frame):
    # This is deliberately a bounded software preview, not HDMI signal generation.
    factor = min(1.0, 960 / frame.width, 540 / frame.height)
    w = max(2, int(frame.width * factor) // 2 * 2)
    h = max(2, int(frame.height * factor) // 2 * 2)
    rgb = frame.reformat(width=w, height=h, format='rgb48le', src_colorspace='BT2020')
    plane = rgb.planes[0]
    code = np.ndarray((h, w, 3), dtype='<u2', buffer=plane, strides=(plane.line_size, 6, 2))
    E = PQ[code]
    # Convert linear BT.2020 primaries to BT.709 and apply a fixed luminance shoulder.
    r, g, b = E[:, :, 0], E[:, :, 1], E[:, :, 2]
    lum = np.maximum(0.2627 * r + 0.6780 * g + 0.0593 * b, 0)
    gain = (1 + lum / (800 * 800 / 100)) / (100 + lum)
    out = np.empty_like(E)
    out[:, :, 0] = (1.6605 * r - 0.5876 * g - 0.0728 * b) * gain
    out[:, :, 1] = (-0.1246 * r + 1.1329 * g - 0.0083 * b) * gain
    out[:, :, 2] = (-0.0182 * r - 0.1006 * g + 1.1187 * b) * gain
    np.clip(out, 0, 1, out=out)
    dst = SRGB[(out * 4095 + 0.5).astype(np.int32)]
    return QImage(dst.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888).copy()
