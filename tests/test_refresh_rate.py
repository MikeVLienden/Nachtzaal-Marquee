import copy
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from app.refresh_rate import Lease, matching, rate, snapshot, stream_rate, supervise


def fixture(original='1'):
    return {
        'outputs': [
            {
                'id': 1,
                'name': 'HDMI-A-2',
                'connected': True,
                'enabled': True,
                'currentModeId': original,
                'scale': 1,
                'pos': {'x': 0, 'y': 0},
                'rotation': 1,
                'hdr': True,
                'wcg': True,
                'maxBpc': 0,
                'rgbRange': 0,
                'sdr-brightness': 400,
                'followPreferredMode': False,
                'preferredModes': ['1'],
                'clones': [],
                'replicationSource': 0,
                'modes': [
                    {
                        'id': str(i),
                        'name': '3840x2160@' + str(round(hz)),
                        'size': {'width': 3840, 'height': 2160},
                        'refreshRate': hz,
                    }
                    for i, hz in enumerate((60, 60, 59.9399986267, 50, 30, 29.96999931, 25, 24, 23.975999832), 1)
                ]
                + [{'id': '10', 'name': '1080p', 'size': {'width': 1920, 'height': 1080}, 'refreshRate': 48}],
            }
        ]
    }


class Fake:
    def __init__(self, id='1'):
        self.data = fixture(id)
        self.panel = 'original EDID'
        self.changes = []
        self.delay = 0
        self.after = None

    @property
    def o(self):
        return self.data['outputs'][0]

    def read(self):
        time.sleep(self.delay)
        return snapshot(copy.deepcopy(self.data), self.panel)

    def apply(self, v, mid):
        self.changes.append(mid)
        self.o['currentModeId'] = mid
        if self.after:
            self.after(self)


class CadenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.doc = Fake()
        self.path = Path(self.tmp.name) / 'lease.json'
        self.l = Lease(self.doc, self.path)

    def test_numeric_rates_not_rounded_labels(self):
        for source, target in [
            ('24000/1001', '9'),
            (24, '8'),
            (25, '7'),
            (30000 / 1001, '6'),
            (30, '1'),
            (50, '4'),
            (60000 / 1001, '3'),
            (60, '1'),
        ]:
            self.assertEqual(matching(self.doc.read(), rate(source)), target, (source, target))
        self.assertEqual(rate('24p'), 0)
        self.assertEqual(rate('NaN'), 0)
        self.assertEqual(rate(21.3), 0)

    def test_never_selects_other_resolution_or_wrong_family(self):
        self.assertIsNone(matching(self.doc.read(), 48))
        self.doc.o['modes'] = [m for m in self.doc.o['modes'] if m['id'] not in ('9', '3')]
        self.assertIsNone(matching(self.doc.read(), rate('24000/1001')))
        self.doc.o['currentModeId'] = '4'
        self.assertEqual(matching(self.doc.read(), 25), '4')
        self.doc.o['currentModeId'] = '3'
        self.assertIsNone(self.doc.read())

    def test_source_data(self):
        self.assertEqual(
            stream_rate(
                [
                    {'Type': 'Video', 'IsAttachedPic': True, 'RealFrameRate': 60},
                    {'Type': 'Video', 'RealFrameRate': 23.976},
                ],
                False,
            ),
            rate(23.976),
        )
        self.assertEqual(stream_rate([{'streamType': 1, 'frameRate': 29.97}], True), rate(29.97))
        for st in (
            {'AverageFrameRate': 28.1},
            {'AverageFrameRate': 25, 'RealFrameRate': 30},
            {'FrameRateMode': 'VFR'},
            {'IsInterlaced': True},
        ):
            self.assertEqual(stream_rate([dict(Type='Video', **st)], False), -1)
        self.assertEqual(stream_rate([{'streamType': 1, 'videoFrameRate': '24p'}], True), 0)

    def test_lease_original_duplicate_switch_noop_and_restore(self):
        self.doc.o['currentModeId'] = '2'
        self.l.set(rate(23.976))
        self.l.set(rate(23.976))
        self.l.set(25)
        self.l.restore()
        self.assertEqual(self.doc.changes, ['9', '7', '2'])
        self.assertFalse(self.path.exists())
        self.l.set(30)
        self.l.restore()
        self.assertEqual(self.doc.changes, ['9', '7', '2'])

    def test_unknown_new_target_restores(self):
        self.l.set(rate(23.976))
        self.l.set(48)
        self.assertEqual(self.doc.changes, ['9', '1'])

    def test_no_touch_no_proven_screen(self):
        for mutation in [
            lambda: self.doc.data['outputs'].append(copy.deepcopy(self.doc.o)),
            lambda: self.doc.o.update(enabled=False),
            lambda: self.doc.o.update(connected=False),
            lambda: self.doc.o.update(clones=[2]),
            lambda: self.doc.o.update(replicationSource=2),
            lambda: self.doc.o.update(followPreferredMode=True),
            lambda: setattr(self.doc, 'panel', None),
        ]:
            self.doc = Fake()
            self.l = Lease(self.doc, self.path)
            mutation()
            self.l.set(24)
            self.assertEqual(self.doc.changes, [])

    def test_no_override_of_manual_settings_hotplug_or_new_session(self):
        for mutation in [
            lambda: self.doc.o.update(currentModeId='3'),
            lambda: self.doc.o.update(hdr=False),
            lambda: self.doc.o.update(rotation=2),
            lambda: self.doc.o.update(wcg=False),
            lambda: self.doc.o.update(enabled=False),
            lambda: setattr(self.doc, 'panel', 'new display/session'),
            lambda: self.doc.data['outputs'].append(copy.deepcopy(self.doc.o)),
        ]:
            self.doc = Fake()
            self.l = Lease(self.doc, self.path)
            self.l.set(rate(23.976))
            mutation()
            self.l.restore()
            self.assertEqual(self.doc.changes, ['9'])

    def test_abandon_on_user_change_during_next_episode(self):
        self.l.set(24)
        self.doc.o.update(currentModeId='5')
        self.l.set(25)
        self.l.set(24)
        self.l.restore()
        self.assertEqual(self.doc.changes, ['8'])

    def test_recover_after_abrupt_exit(self):
        self.doc.o['currentModeId'] = '2'
        self.l.set(rate(23.976))
        l2 = Lease(self.doc, self.path)
        l2.recover()
        self.assertEqual(self.doc.changes, ['9', '2'])
        self.assertFalse(self.path.exists())

    def test_timeout_on_retarget_keeps_both_possible_outcomes(self):
        for changed in (False, True):
            self.doc = Fake()
            self.l = Lease(self.doc, self.path)
            self.l.set(rate(23.976))
            apply = self.doc.apply

            def timeout(v, mid):
                if changed:
                    apply(v, mid)
                raise OSError('lost acknowledgement from the compositor')

            self.doc.apply = timeout
            with self.assertRaises(OSError):
                self.l.set(25)
            self.doc.apply = apply
            # This also simulates both processes dying between write and reply.
            Lease(self.doc, self.path).recover()
            self.assertEqual(self.doc.o['currentModeId'], '1')
            self.assertEqual(self.doc.changes, ['9', '7', '1'] if changed else ['9', '1'])
            self.assertFalse(self.path.exists())

    def test_unknown_restore_reply_is_rechecked_not_forgotten(self):
        self.l.set(24)
        read = self.doc.read

        def unreadable(d):
            d.read = lambda: None

        self.doc.after = unreadable
        self.l.restore()
        self.assertTrue(self.path.exists())
        self.doc.read = read
        self.doc.after = None
        self.l.restore()
        self.assertEqual(self.doc.changes, ['8', '1'])
        self.assertFalse(self.path.exists())

    def test_slow_restore_ack_does_not_repeat_the_modeset(self):
        self.l.set(24)
        attempts = []

        def delayed_apply(v, mid):
            self.doc.changes.append(mid)
            attempts.append(mid)

        self.doc.apply = delayed_apply
        self.assertFalse(self.l.restore())
        self.assertFalse(self.l.restore())
        self.assertFalse(self.l.restore())
        self.assertTrue(self.path.exists())
        self.assertEqual(self.doc.changes, ['8', '1'])
        self.doc.o['currentModeId'] = '1'
        self.assertTrue(self.l.restore())
        self.assertFalse(self.path.exists())
        self.assertEqual(attempts, ['1'])

    def test_helper_waits_for_slow_restore_instead_of_sending_more(self):
        apply, read = self.doc.apply, self.doc.read
        changed = threading.Event()
        restore_reads = 0

        def delayed_apply(v, mid):
            if mid == '1':
                self.doc.changes.append(mid)
            else:
                apply(v, mid)
                changed.set()

        def delayed_read():
            nonlocal restore_reads
            if '1' in self.doc.changes:
                restore_reads += 1
                if restore_reads == 4:
                    self.doc.o['currentModeId'] = '1'
            return read()

        self.doc.apply = delayed_apply
        self.doc.read = delayed_read
        r, w = os.pipe()
        messages = []
        with os.fdopen(r) as inputs, os.fdopen(w, 'w') as gui:
            t = threading.Thread(
                target=supervise,
                args=(self.l, inputs, lambda k, s: messages.append((k, s))),
                kwargs={'settle': 0.12, 'drain': 0.025},
            )
            t.start()
            gui.write(f'44 23.976 {time.monotonic() + 1}\n')
            gui.flush()
            self.assertTrue(changed.wait(2))
            gui.close()
            t.join(4)
        self.assertFalse(t.is_alive())
        self.assertEqual(self.doc.changes, ['9', '1'])
        self.assertFalse(self.path.exists())
        self.assertTrue(
            any(
                token == 0 and status.startswith('restored ') and status.endswith(' HDMI-A-2')
                for token, status in messages
            )
        )

    def test_lost_restore_command_keeps_recovery_without_repeating(self):
        self.l.set(24)
        apply = self.doc.apply

        def timeout(v, mid):
            self.doc.changes.append(mid)
            raise OSError('lost acknowledgement from the compositor')

        self.doc.apply = timeout
        with self.assertRaises(OSError):
            self.l.restore()
        self.assertFalse(self.l.restore())
        self.assertTrue(self.path.exists())
        self.assertEqual(self.doc.changes, ['8', '1'])
        self.doc.apply = apply
        Lease(self.doc, self.path).recover()
        self.assertEqual(self.doc.changes, ['8', '1', '1'])
        self.assertFalse(self.path.exists())

    def test_numeric_breadcrumbs_distinguish_ours_from_unsolicited_modes(self):
        for external in (False, True):
            self.doc = Fake()
            lines = []
            self.l = Lease(self.doc, self.path, lines.append)
            self.l.set(24)
            if external:
                self.doc.o['currentModeId'] = '5'
            self.l.restore()
            self.assertEqual(
                lines[:2], ['MarqueeDisplay match-requested from=1 to=8', 'MarqueeDisplay match-confirmed from=1 to=8']
            )
            if external:
                self.assertEqual(lines[2:], ['MarqueeDisplay restore-skipped-external-mode from=8 to=5'])
                self.assertEqual(self.doc.changes, ['8'])
            else:
                self.assertEqual(
                    lines[2:], ['MarqueeDisplay restore-requested from=8 to=1', 'MarqueeDisplay restore-confirmed to=1']
                )
                self.assertEqual(self.doc.changes, ['8', '1'])
        for _ in range(50):
            self.l.audit('test', 'EDID-HDMI-Test', 'private movie title')
        self.assertEqual(len(lines), 16)
        self.assertFalse(any('EDID' in x or 'private movie' in x for x in lines))

    def test_roll_back_if_modeset_alters_hdr(self):
        self.doc.after = lambda d: d.o.update(hdr=False)
        self.l.set(24)
        self.l.set(24)
        self.assertEqual(self.doc.changes, ['8', '1'])
        self.assertFalse(self.path.exists())

    def test_preflight_ack_and_expired_source_inspection(self):
        r, w = os.pipe()
        messages = []
        with os.fdopen(r) as inputs, os.fdopen(w, 'w') as gui:
            t = threading.Thread(
                target=supervise,
                args=(self.l, inputs, lambda k, s: messages.append((k, s, self.doc.o['currentModeId']))),
                kwargs={'settle': 0.12, 'drain': 0.025},
            )
            t.start()
            for token, fps, expiry in ((10, 30, 1.0), (11, 24, -0.1), (12, 23.976, 1.0)):
                gui.write(f'{token} {fps} {time.monotonic() + expiry}\n')
                gui.flush()
                until = time.monotonic() + 2
                while (
                    not any(k == token and status in ('same', 'changed') for k, status, _ in messages)
                    and time.monotonic() < until
                ):
                    time.sleep(0.005)
            gui.close()
            t.join(3)
        self.assertEqual(
            messages[:-1], [(10, 'same', '1'), (11, 'same', '1'), (12, 'changing', '1'), (12, 'changed', '9')]
        )
        self.assertEqual((messages[-1][0], messages[-1][2]), (0, '1'))
        self.assertTrue(messages[-1][1].startswith('restored '))
        self.assertEqual(self.doc.changes, ['9', '1'])

    def test_fast_exit_does_not_reverse_mid_handshake(self):
        t0 = time.monotonic()
        writes = []
        apply = self.doc.apply

        def logging_apply(v, mode):
            writes.append((mode, time.monotonic()))
            apply(v, mode)

        self.doc.apply = logging_apply
        r, w = os.pipe()
        ack = threading.Event()
        with os.fdopen(r) as inputs, os.fdopen(w, 'w') as gui:
            t = threading.Thread(
                target=supervise,
                args=(self.l, inputs, lambda k, s: ack.set() if s == 'changed' else None),
                kwargs={'settle': 0.32, 'drain': 0.03},
            )
            t.start()
            gui.write(f'44 23.976 {t0 + 1}\n')
            gui.flush()
            self.assertTrue(ack.wait(2))
            gui.close()
            t.join(3)
        self.assertFalse(t.is_alive())
        self.assertEqual([x[0] for x in writes], ['9', '1'])
        self.assertGreaterEqual(writes[1][1] - writes[0][1], 0.30)
        self.assertFalse(self.path.exists())

    def test_private_pipe_eof_and_stale_query(self):
        for close_before, expected in [(False, ['9', '1']), (True, [])]:
            self.doc = Fake()
            self.l = Lease(self.doc, self.path)
            r, w = os.pipe()
            with os.fdopen(r) as inputs, os.fdopen(w, 'w') as gui:
                read_started = threading.Event()
                orig = self.doc.read

                def read():
                    read_started.set()
                    time.sleep(0.07)
                    return orig()

                self.doc.read = read
                t = threading.Thread(target=supervise, args=(self.l, inputs), kwargs={'settle': 0.12, 'drain': 0.025})
                t.start()
                gui.write('23.976\n')
                gui.flush()
                self.assertTrue(read_started.wait(2))
                if not close_before:
                    deadline = time.monotonic() + 2
                    while not self.doc.changes and time.monotonic() < deadline:
                        time.sleep(0.01)
                gui.close()
                t.join(4)
                self.assertFalse(t.is_alive())
                self.assertEqual(self.doc.changes, expected)


if __name__ == '__main__':
    unittest.main()
