import json, sys, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.plex import Plex


class TestWatchStatus(unittest.TestCase):
    def test_exact_key_both_directions_and_confirmation(self):
        calls = []
        marked = False
        ignore = False
        kind = 'movie'
        viewed = 0

        class Origin(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_PUT(self):
                nonlocal marked
                url = urlsplit(self.path)
                q = parse_qs(url.query)
                calls.append((url.path, q))
                if (
                    url.path not in ('/:/scrobble', '/:/unscrobble')
                    or q.get('key') != ['12']
                    or q.get('identifier') != ['com.plexapp.plugins.library']
                ):
                    self.send_error(400)
                    return
                if not ignore:
                    marked = url.path == '/:/scrobble'
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                if urlsplit(self.path).path != '/library/metadata/12':
                    self.send_error(404)
                    return
                data = json.dumps(
                    dict(
                        MediaContainer=dict(
                            Metadata=[
                                dict(
                                    ratingKey='12',
                                    type=kind,
                                    title='Synthetic',
                                    duration=8000,
                                    viewCount=int(marked) if kind == 'movie' else 1,
                                    leafCount=3,
                                    viewedLeafCount=viewed,
                                )
                            ]
                        )
                    )
                ).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(('127.0.0.1', 0), Origin) as origin:
            worker = threading.Thread(target=origin.serve_forever, daemon=True)
            worker.start()
            try:
                p = Plex(f'http://127.0.0.1:{origin.server_port}', token='test-only')
                self.assertTrue(p.set_watched('12', True)['played'])
                self.assertFalse(p.set_watched('12', False)['played'])
                ignore = True
                with self.assertRaisesRegex(OSError, 'did not confirm'):
                    p.set_watched('12', True)
                with self.assertRaises(ValueError):
                    p.set_watched('12,13', True)
                self.assertEqual([x[0] for x in calls], ['/:/scrobble', '/:/unscrobble', '/:/scrobble'])
                for kind in ('show', 'season'):
                    viewed = 2
                    with self.assertRaisesRegex(OSError, 'did not confirm'):
                        p.set_watched('12', True)
                    self.assertFalse(p.set_watched('12', False)['played'])
                    viewed = 3
                    self.assertTrue(p.set_watched('12', True)['played'])
                    with self.assertRaisesRegex(OSError, 'did not confirm'):
                        p.set_watched('12', False)
            finally:
                origin.shutdown()
                worker.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
