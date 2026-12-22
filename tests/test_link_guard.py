import unittest

from app.link_guard import RestoreFlapGuard


class RestoreFlapTests(unittest.TestCase):
    def setUp(self):
        self.guard = RestoreFlapGuard()
        self.guard.arm(100, 'HDMI-A-2')

    def check(self, sequence):
        return [self.guard.sample(100 + t, outputs.split()) for t, outputs in sequence]

    def test_return_through_wayland_placeholder_twice_then_disable_once(self):
        # Observed 4K60 restore, then disappearing/reappearing well after settle.
        seq = [
            (1, 'HDMI-A-2'),
            (6, 'HDMI-A-2'),
            (8, ''),
            (8.2, 'QtQpa'),
            (9, 'HDMI-A-2'),
            (13.5, 'QtQpa'),
            (14, 'HDMI-A-2'),
            (15, 'HDMI-A-2'),
        ]
        self.assertEqual(self.check(seq), [False] * 6 + [True, False])

    def test_normal_initial_hdmi_relock_and_one_later_dropout(self):
        self.assertFalse(
            any(
                self.check(
                    [(0, 'HDMI-A-2'), (0.5, ''), (2, 'HDMI-A-2'), (10, ''), (15, ''), (21, 'HDMI-A-2'), (31, '')]
                )
            )
        )

    def test_permanent_unplug_unknown_connector_and_timeout_are_not_faults(self):
        self.assertFalse(any(self.check([(1, 'HDMI-A-2'), (6, ''), (8, ''), (15, ''), (31, 'HDMI-A-2')])))
        for connector in ('', 'DP-1', 'eDP-1', 'QtQpa'):
            self.guard.arm(100, connector)
            self.assertFalse(any(self.check([(4, connector), (5, ''), (6, connector), (7, ''), (8, connector)])))

    def test_another_desktop_topology_or_new_session_cancels(self):
        self.assertFalse(
            any(
                self.check([(1, 'HDMI-A-2'), (6, ''), (7, 'HDMI-A-2'), (8, 'HDMI-A-2 DP-1'), (9, ''), (10, 'HDMI-A-2')])
            )
        )
        self.guard.arm(100, 'HDMI-A-2')
        self.assertFalse(any(self.check([(4, 'HDMI-A-2'), (5, ''), (6, 'HDMI-A-2')])))
        self.guard.clear()
        self.assertFalse(any(self.check([(7, ''), (8, 'HDMI-A-2')])))
