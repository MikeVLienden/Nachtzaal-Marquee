import re
from urllib.parse import urlsplit


def cast_cdn_url(value):
    """Allow only Plex's HTTPS people image namespace, never arbitrary transcode URLs."""
    if not isinstance(value, str) or len(value) > 384 or any(ord(x) < 33 for x in value) or '%' in value:
        return ''
    try:
        u = urlsplit(value)
    except ValueError:
        return ''
    if u.scheme != 'https' or u.netloc != 'metadata-static.plex.tv' or u.query or u.fragment:
        return ''
    if not re.fullmatch(r'/(?:[a-f0-9]/)?people/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)', u.path, re.I):
        return ''
    return value


def cast_source(value):
    if cast_cdn_url(value):
        return value
    if (
        isinstance(value, str)
        and re.fullmatch(r'/library/metadata/[A-Za-z0-9_-]+/thumb(?:/[A-Za-z0-9_.-]+)?', value)
        and '..' not in value.split('/')
    ):
        return value
    return ''


def circular_png(data, size=192):
    """Crop into an antialiased circle on a transparent QImage, even in WSL."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter, QPainterPath

    source = QImage.fromData(data)
    if source.isNull():
        raise ValueError('Invalid cast portrait')
    result = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    edge = min(source.width(), source.height())
    crop = QRectF((source.width() - edge) / 2, (source.height() - edge) / 2, edge, edge)
    mask = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.transparent)
    with QPainter(mask) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addEllipse(QRectF(1.25, 1.25, size - 2.5, size - 2.5))
        painter.fillPath(path, Qt.GlobalColor.white)
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(QRectF(0, 0, size, size), source, crop)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, mask)
    contents = QByteArray()
    buf = QBuffer(contents)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not result.save(buf, 'PNG'):
        raise ValueError('Can not encode cast portrait')
    return bytes(contents)
