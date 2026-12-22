"""One safe text layout for embedded Qt/FFmpeg cues and server sidecars.

The only markup we emit is our own <i> and <br>. No image, link, style, or
other raw input is ever passed to the Qt Quick StyledText parser.
"""

import bisect
import html
import re

_MAX_CUES = 40000
_MAX_TEXT = 1400
_MAX_INPUT = 65536
_TIMING = re.compile(
    r'^\s*((?:\d{1,4}:)?\d{1,2}:\d{2}[,.]\d{1,3})\s*-->\s*'
    r'((?:\d{1,4}:)?\d{1,2}:\d{2}[,.]\d{1,3})(?:\s+.*)?$'
)
# Match actual override blocks, not normal braces or angle-bracket comparisons.
_TOKEN = re.compile(
    r'\{[ \t]*\\[^{}\r\n]*\}|\\[Nnh]|'
    r'</?(?:i|b|u|s|font|c|v|lang|ruby|rt|br|span)(?:[\s.][^<>\r\n]*)?/?>|'
    r'<(?:\d+:)?\d\d:\d\d\.\d{3}>',
    re.I,
)
_COMMAND = re.compile(r'\\(?:p\s*(\d{1,4})(?!\d)|i\s*([01]?)(?=\\|\s|$)|r)', re.I)
# Some SRT→ASS or ASS→VTT conversions have already lost the drawing tags.
# Require the vector grammar (move + path command + coordinate pairs), never
# suppress a line just because it's long, numerical, or begins with an "m".
_NUMBER = r'-?\d{1,8}(?:\.\d{1,6})?'
_PATH = re.compile(
    r'(?<!\w)[mn]\s+'
    + _NUMBER
    + r'\s+'
    + _NUMBER
    + r'(?:\s+[lbspmn]\s+'
    + _NUMBER
    + r'\s+'
    + _NUMBER
    + r'(?:\s+'
    + _NUMBER
    + r'\s+'
    + _NUMBER
    + r')*)+(?:\s+c\b)?'
)


def styled_caption(text):
    """Render a *single* cue. ASS state must never follow a seek or cue change."""
    text = text[:_MAX_INPUT].replace('\r\n', '\n').replace('\r', '\n').strip()
    if not text:
        return ''
    out = []
    drawing = italic = opened = False
    remaining = _MAX_TEXT

    def append(value):
        nonlocal opened, remaining
        if not value or drawing or not remaining:
            return
        if 'm' in value or 'n' in value:
            value = _PATH.sub('', value)
        value = html.unescape(value).replace('\x00', '')[:remaining]
        if not value:
            return
        remaining -= len(value)
        if italic != opened:
            out.append('<i>' if italic else '</i>')
            opened = italic
        out.append(html.escape(value, quote=False).replace('\n', '<br>'))

    pos = 0
    for token in _TOKEN.finditer(text):
        append(text[pos : token.start()])
        pos = token.end()
        if not remaining:
            break
        tag = token[0]
        if tag.startswith('{'):
            # Ignore transition arguments such as \t(0,200,\i1). Only outer
            # commands can change the running drawing or italic state.
            for cmd in _COMMAND.finditer(re.sub(r'\([^()]*\)', '', tag[1:-1])):
                if cmd[1] is not None:
                    drawing = int(cmd[1]) != 0
                elif cmd[2] is not None:
                    italic = cmd[2] == '1'
                else:
                    drawing = italic = False
        elif tag.startswith('\\'):
            append('\u00a0' if tag[1].lower() == 'h' else '\n')
        elif tag.lower() in ('<i>', '</i>'):
            italic = tag.lower() == '<i>'
        elif tag.lower().startswith('<br'):
            append('\n')
    append(text[pos:])
    if opened:
        out.append('</i>')
    return ''.join(out).strip()


def millis(s):
    s = s.strip()
    if not re.fullmatch(r'(?:\d{1,4}:)?\d{1,2}:\d{2}(?:[,.]\d{1,3})?', s):
        raise ValueError
    fields = s.replace(',', '.').split(':')
    if len(fields) == 2:
        fields.insert(0, '0')
    h, m, sec = fields
    whole, _, frac = sec.partition('.')
    if int(m) > 59 or int(whole) > 59:
        raise ValueError
    return ((int(h) * 60 + int(m)) * 60 + int(whole)) * 1000 + int(frac[:3].ljust(3, '0'))


def _timed_cues(data):
    """VTT/SRT. A new timing line terminates a cue even without a blank line."""
    for block in re.split(r'\n[ \t]*\n', data):
        lines = block.strip().split('\n')
        if re.match(r'^(?:NOTE|STYLE|REGION)(?:\s|$)', lines[0]):
            continue
        start = None
        beg = end = 0
        for i, line in enumerate(lines):
            timing = _TIMING.match(line)
            if not timing:
                continue
            if start is not None:
                last = i - 1 if i > start + 1 and lines[i - 1].strip().isdigit() else i
                yield beg, end, '\n'.join(lines[start:last])
            try:
                beg, end = millis(timing[1]), millis(timing[2])
                start = i + 1
            except ValueError:
                start = None
        if start is not None:
            yield beg, end, '\n'.join(lines[start:])


def _ass_cues(data):
    """Read only timed Dialogue events; never render script metadata as text."""
    events = False
    fields = ['layer', 'start', 'end', 'style', 'name', 'marginl', 'marginr', 'marginv', 'effect', 'text']
    for line in data.splitlines():
        line = line.strip()
        if line.startswith('['):
            events = line.lower() == '[events]'
            continue
        if not events:
            continue
        kind, _, payload = line.partition(':')
        if kind.lower() == 'format':
            fields = [f.strip().lower() for f in payload.split(',')]
        elif kind.lower() == 'dialogue' and fields[-1] == 'text':
            row = dict(zip(fields, payload.split(',', len(fields) - 1)))
            try:
                yield millis(row['start']), millis(row['end']), row['text']
            except (KeyError, ValueError):
                continue


def parse(data):
    data = data.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    source = _ass_cues if re.search(r'(?im)^\[events\][ \t]*$', data) and not data.startswith('WEBVTT') else _timed_cues
    cues = []
    for beg, end, text in source(data):
        if 0 <= beg < end:
            caption = styled_caption(text)
            if caption:
                cues.append((beg, end, caption))
        if len(cues) >= _MAX_CUES:
            break
    return sorted(cues, key=lambda cue: cue[0])


class Track:
    """Precompute half-open cue transitions for random seeks and overlapping signs."""

    def __init__(self, cues):
        self.starts = []
        self._visible = []
        active = {}
        events = [
            (t, entering, i) for i, (beg, end, _) in enumerate(cues) for t, entering in ((beg, True), (end, False))
        ]
        for t, entering, i in sorted(events):
            if entering:
                active[i] = cues[i][2]
            else:
                active.pop(i, None)
            # Retain up to three recent distinct simultaneous captions. Don't
            # concatenate a file-sized set of malformed or duplicated layers.
            visible = []
            for n, value in enumerate(reversed(active.values())):
                if n == 16 or len(visible) == 3:
                    break
                if value not in visible:
                    visible.append(value)
            # Keep references, not thousands of repeated copies of a long sign.
            if self.starts and self.starts[-1] == t:
                self._visible[-1] = tuple(reversed(visible))
            else:
                self.starts.append(t)
                self._visible.append(tuple(reversed(visible)))

    def at(self, ms):
        n = bisect.bisect_right(self.starts, ms) - 1
        return '<br>'.join(self._visible[n]) if n >= 0 else ''
