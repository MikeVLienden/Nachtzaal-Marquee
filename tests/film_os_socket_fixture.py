"""Unix-socket protocol fixture. Test only; not a media decoder."""

import json
import os
import socket
import sys


def main():
    path = sys.argv[1]
    os.umask(0o077)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen(1)
        while True:
            conn, _ = server.accept()
            with conn, conn.makefile('rb') as stream:
                current = None
                for line in stream:
                    msg = json.loads(line)
                    op, session = msg['op'], msg['session']
                    fields = {}
                    if op == 'open':
                        assert msg['url'] == 'http://127.0.0.1:8898/local/part/id'
                        current = session
                        fields = dict(
                            status='ready',
                            state='stopped',
                            duration_ms=120000,
                            position_ms=0,
                            seekable=True,
                            audio_tracks=['Main', 'Commentary'],
                            subtitle_tracks=['English'],
                            audio=0,
                            subtitle=-1,
                        )
                    elif session != current:
                        continue
                    elif op in ('pause', 'play'):
                        fields['state'] = {'pause': 'paused', 'play': 'playing'}[op]
                    elif op == 'seek':
                        fields['position_ms'] = msg['position_ms']
                    elif op in ('audio', 'subtitle'):
                        fields[op] = msg['track']
                    elif op == 'stop':
                        current = None
                        print('STOP', flush=True)
                        continue
                    conn.sendall(json.dumps(dict(version=1, session=session, event='state', **fields)).encode() + b'\n')


if __name__ == '__main__':
    main()
