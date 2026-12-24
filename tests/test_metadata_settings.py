"""Run the actual metadata settings component with a fake backend and no network."""

from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
from shiboken6 import delete


class FakeBackend(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.provider = 'none'
        self.configured = False
        self.calls = []
        self.failure = False

    @Property(str, notify=changed)
    def smbMetadataProvider(self):
        return self.provider

    @Property(bool, notify=changed)
    def smbMetadataKeyConfigured(self):
        return self.configured

    @Slot(str, str, result=bool)
    def setSmbMetadata(self, provider, key):
        self.calls.append((provider, key))
        if self.failure:
            return False
        self.provider = provider
        self.configured = provider == 'omdb' and (bool(key) or self.configured)
        self.changed.emit()
        return True


def main():
    app = QGuiApplication([])
    backend = FakeBackend()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty('fixtureBackend', backend)
    path = Path(__file__).resolve().parents[1] / 'app/qml/MetadataFixture.qml'
    warnings = []
    engine.warnings.connect(lambda lines: warnings.extend(x.toString() for x in lines))
    engine.loadData(
        b'import QtQuick\nWindow { width: 1280; height: 720; visible: true; MetadataSettings { backend: fixtureBackend } }',
        QUrl.fromLocalFile(str(path)),
    )
    assert engine.rootObjects(), warnings
    window = engine.rootObjects()[0]

    def tick():
        QTest.qWait(70)
        app.processEvents()

    def key(code):
        QTest.keyClick(window, code)
        tick()

    def item(name):
        return window.findChild(QObject, name)

    try:
        tick()
        screen = item('metadataSettings')
        provider = item('metadataProvider')
        picker = item('metadataProviderChoices')
        api = item('metadataApiKey')
        save = item('metadataSave')
        screen.start()
        tick()
        assert provider.property('activeFocus')
        key(Qt.Key_Right)
        assert picker.property('visible')
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert screen.property('draftProvider') == 'omdb'
        key(Qt.Key_Down)
        assert api.property('activeFocus')
        key(Qt.Key_Down)
        assert save.property('activeFocus')
        # Missing key is rejected before the backend call.
        key(Qt.Key_Return)
        assert not backend.calls
        assert api.property('activeFocus')
        key(Qt.Key_Return)
        board = item('tvFieldKeyboard')
        assert board.property('visible')
        assert not board.property('masked')
        # Enter a lowercase, uppercase and a number via real D-pad events.
        key(Qt.Key_Return)
        assert board.property('draft') == 'q'
        for _ in range(3):
            key(Qt.Key_Down)
        key(Qt.Key_Right)
        key(Qt.Key_Return)
        assert board.property('uppercase')
        for _ in range(3):
            key(Qt.Key_Up)
        key(Qt.Key_Return)
        assert board.property('draft')[1:].isupper()
        # Cancel doesn't save even a partially typed key.
        key(Qt.Key_Escape)
        assert api.property('activeFocus') and not board.property('visible')
        assert api.property('text') == '' and board.property('draft') == ''
        key(Qt.Key_Select)
        assert board.property('visible')
        for char in 'FIXTURE123':
            key(ord(char.upper()))
        key(Qt.Key_Return)
        assert api.property('activeFocus') and not board.property('visible')
        assert api.property('text') == 'FIXTURE123', repr(api.property('text'))
        assert api.property('displayText') == 'FIXTURE123'
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert backend.calls == [('omdb', 'FIXTURE123')]
        assert not screen.property('visible')
        assert api.property('text') == ''
        # A stored key never comes back into the text field; saving blank retains it.
        screen.start()
        tick()
        assert api.property('text') == ''
        key(Qt.Key_Down)
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert backend.calls[-1] == ('omdb', '')
        # A rejected save does not close the form or silently change the provider.
        backend.failure = True
        screen.start()
        tick()
        key(Qt.Key_Down)
        api.setProperty('text', 'fixture456')
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert screen.property('visible')
        key(Qt.Key_Escape)
        assert not screen.property('visible')
        assert api.property('text') == ''
        backend.failure = False
        # Selecting local-only disables the online provider and clears its credential.
        screen.start()
        tick()
        key(Qt.Key_Right)
        key(Qt.Key_Up)
        key(Qt.Key_Return)
        assert screen.property('draftProvider') == 'none'
        key(Qt.Key_Down)
        key(Qt.Key_Return)
        assert backend.calls[-1] == ('none', '')
        assert not backend.configured
        assert not warnings, warnings
    finally:
        delete(engine)
    print(
        'PASS: metadata provider selection, remote navigation, key opt-in, failure, cancellation and credential clearing'
    )


if __name__ == '__main__':
    main()
