"""Absent Plex portraits should render initials, without breaking the cast page."""

import sys, unittest, urllib.request, urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtGui import QImage
from app.core import Relay
from app.plex import Plex


class MissingArt:
    failure = 404

    def get(self, *args):
        raise urllib.error.HTTPError('', self.failure, 'not found', {}, None)


class PortraitFallback(unittest.TestCase):
    def test_only_absent_art_gets_transparent_placeholder(self):
        cache = MissingArt()
        relay = Relay(Plex('http://127.0.0.1:32100'), art_cache=cache)
        try:
            for kind in ('cast', 'castfull'):
                url = relay.asset('https://metadata-static.plex.tv/c/people/0123456789abcdef.jpg', kind)
                for code in (404, 410):
                    cache.failure = code
                    with urllib.request.urlopen(url, timeout=3) as r:
                        self.assertEqual(r.headers['Content-Type'], 'image/png')
                        self.assertEqual(r.headers['Cache-Control'], 'private, no-store')
                        im = QImage.fromData(r.read())
                        self.assertEqual((im.width(), im.height(), im.pixelColor(0, 0).alpha()), (1, 1, 0))
                cache.failure = 401
                with self.assertRaises(urllib.error.HTTPError) as auth:
                    urllib.request.urlopen(url, timeout=3)
                self.assertEqual(auth.exception.code, 401)
                auth.exception.close()
        finally:
            relay.close()


if __name__ == '__main__':
    unittest.main()
