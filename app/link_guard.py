"""Detect repeated HDMI hotplug after our own confirmed desktop-mode restore.

A source-mode acknowledgement says nothing about the sink staying connected.
Only observe the compositor's advertised outputs; this code never writes a mode.
"""

import re

HDMI = re.compile(r'HDMI-A-[0-9]+\Z')
CONNECTOR = re.compile(r'(?:HDMI-A|DP|eDP)-[0-9]+(?:-[0-9]+)*\Z')


class RestoreFlapGuard:
    # Ignore the ordinary initial handshake. Two distinct later link outages
    # and reconnections after that, on this connector, are not a normal return.
    SETTLE = 3.0
    WINDOW = 30.0

    def __init__(self):
        self.clear()

    def clear(self):
        self.connector = ''
        self.observed = False
        self.down = False
        self.losses = 0

    def arm(self, when, connector):
        self.clear()
        if HDMI.fullmatch(connector):
            self.when = when
            self.connector = connector

    def sample(self, now, names):
        if not self.connector:
            return False
        elapsed = now - self.when
        if elapsed > self.WINDOW:
            self.clear()
            return False
        if any(CONNECTOR.fullmatch(n) and n != self.connector for n in names):
            self.clear()  # A dock/real monitor was added or substituted.
            return False
        present = self.connector in names
        if elapsed < self.SETTLE:
            self.observed = present
            return False
        if present:
            self.observed = True
            if self.down:
                self.down = False
                self.losses += 1
                if self.losses == 2:
                    self.clear()
                    return True
        elif self.observed:
            self.down = True
        return False
