"""Public text boundary: native Qt ASS payloads and server-transcoded files."""

import unittest
from app.subtitles import Track, parse, styled_caption


class CaptionTests(unittest.TestCase):
    def test_scoped_ass_and_native_converted_italics(self):
        self.assertEqual(styled_caption(r'Is {\i1}that {\i0}right?'), 'Is <i>that </i>right?')
        self.assertEqual(styled_caption(r'{\i1\an8}A{\rDefault}B\NC\hD'), '<i>A</i>B<br>C\xa0D')
        self.assertEqual(styled_caption(r'{\pos(10,20)\pbo12\blur1\k20}shop'), 'shop')
        self.assertEqual(styled_caption(r'{\i1}continued'), '<i>continued</i>')
        self.assertEqual(styled_caption('new cue'), 'new cue')
        self.assertEqual(styled_caption(r'{{\i1}inside{\i0}} {x + y}'), '{<i>inside</i>} {x + y}')

    def test_drawing_and_text_can_share_a_cue(self):
        self.assertEqual(styled_caption(r'Before{\an8\p1}m 0 0 l 4 5 6 7{\p0} after'), 'Before after')
        self.assertEqual(styled_caption(r'{\p2}m 0 0 b 100 0 100 60 0 100{\r}Exit'), 'Exit')
        self.assertEqual(styled_caption(r'{\p1}m 0 0 l 4 5 6 7'), '')
        self.assertEqual(styled_caption('m 0 0 l 4 5 6 7'), '')
        self.assertEqual(styled_caption('m 0 0 l 4 5 6 7Exit'), 'Exit')
        self.assertEqual(styled_caption('0 0 5 4 5 6 7'), '0 0 5 4 5 6 7')
        self.assertEqual(styled_caption(r'{\an8}Open 10:00 - 17:00'), 'Open 10:00 - 17:00')
        self.assertEqual(styled_caption('m 0 0 is not a path'), 'm 0 0 is not a path')

    def test_untrusted_markup_is_not_qml(self):
        self.assertEqual(styled_caption('1 < 3 &amp; 8 > 5'), '1 &lt; 3 &amp; 8 &gt; 5')
        self.assertEqual(styled_caption('<v Talker><i>Oui</i><br/>Non</v>'), '<i>Oui</i><br>Non')
        self.assertEqual(
            styled_caption('<img src="file:secret">&lt;img&gt;'), '&lt;img src="file:secret"&gt;&lt;img&gt;'
        )
        self.assertEqual(styled_caption('<a href="x">ok</a>'), '&lt;a href="x"&gt;ok&lt;/a&gt;')
        self.assertEqual(styled_caption('<i>' + '雨' * 3000), '<i>' + '雨' * 1400 + '</i>')

    def test_original_ass_styles_and_metadata(self):
        data = r"""[Script Info]
Title: not dialogue
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Comment: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,private
Dialogue: 0,0:00:00.11,0:00:01.00,Default,,0,0,0,,{\an8}Words, with commas
Dialogue: 0,0:00:00.20,0:00:03.00,Default,,0,0,0,,{\p1}m 0 0 l 4 5
Dialogue: 0,0:00:01.01,0:00:02.03,Default,,0,0,0,,{\i1}Second{\i0}\Nline
[Fonts]
fontname: ignored"""
        self.assertEqual(parse(data), [(110, 1000, 'Words, with commas'), (1010, 2030, '<i>Second</i><br>line')])

    def test_webvtt_srt_unseparated_cues_and_bad_times(self):
        data = '\ufeffWEBVTT\r\n\r\nNOTE ignore\r\n00:01.000 --> 00:01.300\r\nhidden\r\n\r\n'
        data += 'id\n00:01.000 --> 00:03.000 align:start\n{\\i1}Hello{\\i0}\n'
        data += '2\n00:00:03,000 --> 00:00:04,000\nHello\nthere\n\n'
        data += '00:70.000 --> 00:99.000\nbad time\n\n00:00.000 --> 00:00.000\nzero\n'
        self.assertEqual(parse(data), [(1000, 3000, '<i>Hello</i>'), (3000, 4000, 'Hello<br>there')])

    def test_seek_overlap_and_expiry(self):
        cues = [(100, 1000, 'Sign'), (200, 400, 'A'), (200, 400, 'A'), (400, 500, 'B')]
        track = Track(cues)
        for t, expected in (
            (0, ''),
            (200, 'Sign<br>A'),
            (400, 'Sign<br>B'),
            (999, 'Sign'),
            (1000, ''),
            (250, 'Sign<br>A'),
            (199, 'Sign'),
            (1300, ''),
        ):
            self.assertEqual(track.at(t), expected)
        self.assertEqual(Track([]).at(10), '')
        self.assertEqual(Track([(10, 20, str(i)) for i in range(500)]).at(15), '497<br>498<br>499')
