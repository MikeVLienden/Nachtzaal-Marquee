import json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app.person_credits import parse_public_page, library_credits
from app.plex import Plex

link = 'https://watch.plex.tv/person/test-actor'
photo = 'https://metadata-static.plex.tv/c/people/0123456789abcdef.jpg'
record = {
    '@type': 'Person',
    'name': 'Test Actor',
    'image': 'https://images.plex.tv/photo?url=' + photo,
    'url': link,
    'description': 'Fictieve biografie',
    'birthDate': '1980-02-01',
    'jobTitle': ['Actor', 'Producer'],
}
raw = '<script type="application/ld+json">' + json.dumps(record) + '</script>'
assert parse_public_page(raw, 'Test Actor', photo, link)['bio'] == 'Fictieve biografie'
assert not parse_public_page(raw, 'Test Actor', photo.replace('0123456789abcdef', 'z'), link)
assert not parse_public_page(raw, 'Other Actor', photo, link)


class Fixture(Plex):
    def libraries(self):
        return [{'key': '3', 'type': 'movie'}, {'key': '4', 'type': 'show'}]

    def browse(self, path, params, timeout):
        assert params['actor'] == '123' and path in ('/library/sections/3/all', '/library/sections/4/all')
        return {
            'Metadata': [
                {
                    'ratingKey': '10',
                    'year': 2024,
                    'title': 'Testfilm',
                    'type': 'movie',
                    'Role': [{'id': 123, 'tag': 'Test Actor', 'role': 'De rol'}],
                }
            ]
        }


credits = library_credits(Fixture('http://127.0.0.1:32100'), '123', 'Test Actor')
assert len(credits) == 1 and credits[0]['id'] == 'p_10' and credits[0]['creditRole'] == 'De rol'
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', XDG_CONFIG_HOME=work, XDG_CACHE_HOME=work
    )
    from PySide6.QtCore import QEvent, QPointF, Qt, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    from PySide6.QtQuick import QQuickItem
    from app.main import Backend

    class TestBackend(Backend):
        @Slot(str, str, str, 'QVariantList')
        def previewQuality(self, key, id, kind, copies):
            if key:
                self.previewReady.emit(
                    key,
                    {
                        'facts': {
                            'subtitleChoices': [dict(key='31', label='English (SRT)', software=True)],
                            'cast': [
                                dict(name='Preview Actor', role='Eerste rol', actorId='122'),
                                dict(name='No profile', role='Extra'),
                                dict(name='Test Actor', role='De rol', actorId='123', rawPhoto=photo),
                            ],
                        }
                    },
                )

        @Slot(str, str, str, str)
        def loadPerson(self, ticket, id, name, raw):
            assert (id, name, raw) == ('123', 'Test Actor', photo)
            self.personReady.emit(ticket, dict(titles=credits, bio='Fictieve biografie'))

    app = QGuiApplication([])
    b = TestBackend(allow_display=False)
    e = QQmlApplicationEngine()
    for k, v in [('hub', b), ('windowed', True), ('filmOSPlayer', None), ('airPlayReceiver', None)]:
        e.rootContext().setContextProperty(k, v)
    errors = []
    e.warnings.connect(lambda lines: errors.extend(x.toString() for x in lines))
    e.load(QUrl.fromLocalFile(str(root / 'app/qml/Main.qml')))
    w = e.rootObjects()[0]
    w.resize(1280, 720)

    def tick(n=150):
        QTest.qWait(n)
        app.processEvents()

    row = dict(id='p_12', type='Movie', title='Oorspronkelijke film')
    w.setProperty('detail', row)
    w.setProperty('mode', 'detail')
    w.setProperty('zone', 'content')
    tick(500)

    def walk(item):
        yield item
        for child in item.childItems():
            yield from walk(child)

    QTest.keyClick(w, Qt.Key_Down)
    tick()
    assert w.property('pos') == 4
    QTest.keyClick(w, Qt.Key_Down)
    tick()
    assert w.property('pos') == 5 and w.property('castIndex') == 0
    QTest.keyClick(w, Qt.Key_Right)
    tick()
    assert w.property('castIndex') == 2
    rings = [x for x in walk(w.contentItem()) if x.objectName() == 'castFocusRing' and x.isVisible()]
    assert len(rings) >= 3, rings
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert w.property('mode') == 'person'
    assert w.findChild(QQuickItem, 'personName').property('text') == 'Test Actor'
    assert w.findChild(QQuickItem, 'personBio').property('text') == 'Fictieve biografie'
    QTest.keyClick(w, Qt.Key_Down)
    tick()
    assert w.property('personIndex') == 0
    QTest.keyClick(w, Qt.Key_Return)
    tick()
    assert w.property('mode') == 'detail'
    detail = w.property('detail')
    if hasattr(detail, 'toVariant'):
        detail = detail.toVariant()
    assert detail['id'] == 'p_10'
    QTest.keyClick(w, Qt.Key_Escape)
    tick()
    assert w.property('mode') == 'person'
    QTest.keyClick(w, Qt.Key_Escape)
    tick()
    assert w.property('mode') == 'detail'
    assert w.property('pos') == 5 and w.property('castIndex') == 2
    cast = [x for x in walk(w.contentItem()) if x.objectName() == 'castPersonTile' and x.isVisible()][2]
    xy = cast.mapToScene(QPointF(cast.width() / 2, cast.height() / 2)).toPoint()
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, xy)
    tick()
    assert w.property('mode') == 'person'
    assert not errors, errors
    b.close()
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    print('PASS: verified actor identity, exact library filter, cast navigation, linked film, Back twice.')
