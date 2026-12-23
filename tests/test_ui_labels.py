"""Check rendered sidebar title bounds and translated power text at TV size."""

import os
from pathlib import Path
import tempfile

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete


def main():
    with tempfile.TemporaryDirectory() as work:
        for name in ('CONFIG', 'CACHE', 'DATA', 'STATE'):
            os.environ[f'XDG_{name}_HOME'] = work
        os.environ['NACHTZAAL_UI_RESTART'] = '1'
        from app.main import Backend

        app = QGuiApplication([])
        backend = Backend(allow_display=False)
        backend.imagePower.available = lambda: True
        engine = QQmlApplicationEngine()
        for name, value in dict(hub=backend, windowed=True, filmOSPlayer=None).items():
            engine.rootContext().setContextProperty(name, value)
        errors = []
        engine.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
        engine.load(QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / 'app/qml/Main.qml')))
        assert engine.rootObjects(), errors
        window = engine.rootObjects()[0]

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        try:
            window.resize(3840, 2160)
            for lang in ('en', 'nl'):
                backend.setInterfaceLanguage(lang)
                engine.setUiLanguage(lang)
                window.activateTab(3)
                window.enterContent()
                QTest.qWait(120)
                sections = window.property('settingSections').toVariant()
                index = next(i for i, section in enumerate(sections) if section.get('key') == 'metadata')
                assert sections[index]['title'] == 'Scraper'
                for i in range(len(sections)):
                    match = next(
                        (x for x in walk(window.contentItem()) if x.objectName() == f'settingsSidebarTitle-{i}'), None
                    )
                    assert match is not None, i
                    if sections[i].get('key') == 'backup':
                        assert match.property('text') == ('Backup & Restore' if lang == 'en' else 'Back-up & Herstel')
                    if sections[i].get('key') == 'updates':
                        assert match.property('text') == 'Software Updates'
                    assert match.property('contentWidth') <= match.width() + 1 and not match.property('truncated'), (
                        lang,
                        match.property('text'),
                        match.property('contentWidth'),
                        match.width(),
                    )
                window.setProperty(
                    'settingsSection', next(i for i, section in enumerate(sections) if section.get('key') == 'backup')
                )
                QTest.qWait(60)
                labels = {
                    item.property('text')
                    for item in walk(window.contentItem())
                    if item.isVisible() and item.metaObject().indexOfProperty('text') >= 0
                }
                expected = (
                    {'Create Backup', 'Restore Backup'} if lang == 'en' else {'Back-up Maken', 'Back-up Terugzetten'}
                )
                assert expected <= labels, (lang, expected, labels)
                window.selectHeader(window.property('powerIndex'), True)
                QTest.qWait(80)
                dialog = window.findChild(QQuickItem, 'powerDialog')
                assert dialog.isVisible()
                if lang == 'en':
                    assert dialog.property('extraLabel') == 'Shutdown'
                    assert dialog.property('explanation') == 'Choose Restart or Shutdown for this device.'
                else:
                    assert dialog.property('extraLabel') == 'Uitschakelen'
                QTest.keyClick(window, Qt.Key_Escape)
                QTest.qWait(40)
            assert not [m for m in errors if any(x in m for x in ('TypeError', 'ReferenceError', 'Binding loop'))], (
                errors
            )
        finally:
            window.close()
            delete(engine)
            backend.close()
    print('PASS: 4K sidebar labels fit in English and Dutch; translated Shutdown dialog.')


if __name__ == '__main__':
    main()
