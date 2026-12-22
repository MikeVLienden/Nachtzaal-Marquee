"""Locale-aware display of the tracks FFmpeg actually handed to Qt."""

from PySide6.QtCore import QObject, QLocale, Slot, Property, Signal, Qt
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer, QVideoFrame
from PySide6.QtQuick import QQuickPaintedItem
from PySide6.QtQml import QmlElement

QML_IMPORT_NAME = 'Marquee.Player'
QML_IMPORT_MAJOR_VERSION = 1

# Prefer Dutch names for the common home-theatre languages. Qt supplies the
# native name for all others; never guess a language from track position.
NL = {
    'English': 'Engels',
    'Dutch': 'Nederlands',
    'French': 'Frans',
    'Japanese': 'Japans',
    'Korean': 'Koreaans',
    'Mandarin Chinese': 'Mandarijn',
    'Chinese': 'Chinees',
    'German': 'Duits',
    'Spanish': 'Spaans',
    'Italian': 'Italiaans',
    'Portuguese': 'Portugees',
    'Russian': 'Russisch',
    'Swedish': 'Zweeds',
    'Danish': 'Deens',
    'Norwegian Bokmål': 'Noors',
    'Cantonese': 'Kantonees',
    'Arabic': 'Arabisch',
    'Hindi': 'Hindi',
    'Turkish': 'Turks',
    'Polish': 'Pools',
    'Finnish': 'Fins',
}


def language(meta):
    value = meta.value(QMediaMetaData.Key.Language)
    if value is None:
        return ''
    if isinstance(value, QLocale.Language):
        loc = QLocale(value)
    else:
        loc = QLocale(str(value))
    if loc.language() in (QLocale.Language.AnyLanguage, QLocale.Language.C):
        return ''
    english = QLocale.languageToString(loc.language())
    return NL.get(english, loc.nativeLanguageName() or english)


@QmlElement
class TrackLabels(QObject):
    @Slot(QObject, str, result='QVariantList')
    def listTracks(self, player, kind):
        # Both the socket adapter and the software player own their track lists.
        adapter = getattr(player, 'track_labels', None)
        if callable(adapter):
            return [
                dict(
                    title=name or ('Audiospoor ' if kind == 'audio' else 'Ondertitelspoor ') + str(i + 1),
                    subtitle='Ingebouwd',
                    hasLanguage=False,
                )
                for i, name in enumerate(adapter(kind))
            ]
        if not isinstance(player, QMediaPlayer):
            return []
        result = []
        tracks = player.audioTracks() if kind == 'audio' else player.subtitleTracks()
        for i, meta in enumerate(tracks):
            lang = language(meta)
            title = (meta.stringValue(QMediaMetaData.Key.Title) or '').strip()
            codec = (meta.stringValue(QMediaMetaData.Key.AudioCodec) or '').strip() if kind == 'audio' else ''
            primary = lang or title or ('Audiospoor ' if kind == 'audio' else 'Ondertitelspoor ') + str(i + 1)
            details = ['Ingebouwd']
            if title and title.casefold() != primary.casefold():
                details.append(title)
            if codec and codec.casefold() != 'unspecified':
                details.append(codec)
            result.append(dict(title=primary, subtitle='  ·  '.join(details), hasLanguage=bool(lang)))
        return result


@QmlElement
class SoftwarePicture(QQuickPaintedItem):
    """Qt Quick's software scene graph cannot render a multimedia texture.
    Only instantiated on that renderer: paint the latest actual frame with Qt,
    preserving aspect. Captions are drawn by TVPlayer. No disk/no second player.
    """

    playerChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = None
        self._sink = None
        self._frame = QVideoFrame()

    def get_player(self):
        return self._player

    def set_player(self, value):
        if value is self._player:
            return
        if self._player:
            self._player.videoOutputChanged.disconnect(self._replace_sink)
        self._player = value
        if value:
            value.videoOutputChanged.connect(self._replace_sink)
        self._replace_sink()
        self.playerChanged.emit()

    player = Property(QObject, get_player, set_player, notify=playerChanged)

    @Slot()
    def _replace_sink(self):
        if self._sink:
            self._sink.videoFrameChanged.disconnect(self._latest)
            self._sink.subtitleTextChanged.disconnect(self._latest)
        self._sink = self._player.videoSink() if self._player else None
        if self._sink:
            self._sink.videoFrameChanged.connect(self._latest, Qt.QueuedConnection)
            self._sink.subtitleTextChanged.connect(self._latest, Qt.QueuedConnection)
        self._latest()

    @Slot()
    def _latest(self):
        self._frame = self._sink.videoFrame() if self._sink else QVideoFrame()
        self.update()

    def paint(self, painter):
        if self._frame.isValid():
            options = QVideoFrame.PaintOptions()
            options.paintFlags = QVideoFrame.PaintOptions.PaintFlag.DontDrawSubtitles
            self._frame.paint(painter, self.boundingRect(), options)
