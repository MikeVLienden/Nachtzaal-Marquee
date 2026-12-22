#!/usr/bin/env python3
"""Validate opt-in real media fixtures without modifying files or exercising HDMI."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from fractions import Fraction

from app.quality import media_video
from app.quality_preview import audio_label, variants
from app.refresh_rate import stream_rate
from tools.demo_budget import MINIMUM_DEMOS, suite_seconds

# Expected values independently recorded during inspection of the original demos.
# video codec, width, height, pixel format, fps, transfer, DV profile, audio codec, audio profile substring, channels, HDR10+
CASES = {
    'DTS_HDMA 5.1.mkv': (
        'hevc',
        3840,
        2160,
        'yuv420p10le',
        '24000/1001',
        'smpte2084',
        None,
        'dts',
        'DTS-HD MA',
        6,
        False,
    ),
    'DTS_HDMA 7.1.m2ts': ('h264', 1920, 1080, 'yuv420p', '24000/1001', 'unknown', None, 'dts', 'DTS-HD MA', 8, False),
    'DTS_HRA5.1.mkv': ('vc1', 1920, 1080, 'yuv420p', '24000/1001', 'unknown', None, 'dts', 'DTS-HD HRA', 6, False),
    'DoVi_Profile_7.6_FEL.mp4': (
        'hevc',
        3840,
        2160,
        'yuv420p10le',
        '24000/1001',
        'smpte2084',
        7,
        None,
        '',
        None,
        False,
    ),
    # Nominal 60 Hz. Its average is not an exact display mode.
    'DoVi_Profile_8.4.mov': ('hevc', 3840, 2160, 'yuv420p10le', 'VFR', 'arib-std-b67', 8, 'aac', 'LC', 2, False),
    'Dolby_Digital_Plus.m2ts': ('h264', 1920, 1080, 'yuv420p', '30000/1001', 'bt709', None, 'eac3', '', 8, False),
    'Dolby_TrueHD7.1.m2ts': ('h264', 1920, 1080, 'yuv420p', '30000/1001', 'bt709', None, 'truehd', '', 8, False),
    # Despite the filename, source metadata proves HEVC Main 10 / Dolby Vision P8.1.
    'HDR12.mp4': ('hevc', 3840, 2160, 'yuv420p10le', '24000/1001', 'smpte2084', 8, None, '', None, False),
    'DoVi_Profile_10.mkv': ('av1', 3840, 1920, 'yuv420p10le', '24000/1001', 'smpte2084', 10, 'eac3', 'Atmos', 6, True),
    'DoVi_Profile_4.mkv': ('hevc', 3840, 2160, 'yuv420p10le', '24000/1001', None, 4, 'eac3', '', 6, False),
    'DoVi_Profile_5.mp4': ('hevc', 3840, 2160, 'yuv420p10le', '60000/1001', None, 5, 'eac3', '', 2, False),
    'DoVi_Profile_7.6_HDR10_DolbyAtmos.mkv': (
        'hevc',
        3840,
        2160,
        'yuv420p10le',
        '24000/1001',
        'smpte2084',
        7,
        'truehd',
        'Atmos',
        8,
        False,
    ),
    'DoVi_Profile_7.mkv': ('hevc', 3840, 2160, 'yuv420p10le', '24000/1001', 'smpte2084', 7, 'dts', 'DTS', 6, False),
    'DoVi_Profile_8.1.mp4': ('hevc', 3840, 2014, 'yuv420p10le', '24000/1001', 'smpte2084', 8, None, '', None, False),
    'H.264 1080p23.976.mkv': ('h264', 1920, 1080, 'yuv420p', '24000/1001', 'bt709', None, 'mp3', '', 2, False),
    'H.264 1080p24.mkv': ('h264', 1920, 1080, 'yuv420p', '24/1', 'bt709', None, 'mp3', '', 2, False),
    'HDR10.mp4': ('hevc', 3840, 2160, 'yuv420p10le', '24/1', 'smpte2084', None, 'aac', 'LC', 6, False),
    'HDR10+Profile_A_DTS-X.mkv': (
        'hevc',
        3840,
        2160,
        'yuv420p10le',
        '24000/1001',
        'smpte2084',
        None,
        'dts',
        'DTS:X',
        8,
        True,
    ),
    'HDR10+Profile_B_DolbyAtmos.mkv': (
        'hevc',
        3840,
        2160,
        'yuv420p10le',
        '24000/1001',
        'smpte2084',
        None,
        'truehd',
        'Atmos',
        8,
        True,
    ),
}

# Additional fixture assertions not represented in the common manifest tuple.
P7_ENHANCEMENT = {
    'DoVi_Profile_7.6_FEL.mp4': 'FEL',
    'DoVi_Profile_7.6_HDR10_DolbyAtmos.mkv': 'MEL',
    'DoVi_Profile_7.mkv': 'MEL',
}
DOVI_BASE_COMPAT = {'DoVi_Profile_7.6_FEL.mp4': 6, 'DoVi_Profile_8.4.mov': 4, 'HDR12.mp4': 1}
SECONDARY_AUDIO = {'Dolby_TrueHD7.1.m2ts': ('ac3', 6)}

CASE_COMMAND_SECONDS = 20
THREADS = '2'
INPUT_OPTIONS = [
    '-protocol_whitelist',
    'file',
    '-format_whitelist',
    'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,mpegts',
    '-threads',
    THREADS,
]


class SuiteBudgetExceeded(RuntimeError):
    """The overall demo budget ran out, not an individual fixture failure."""


def run(args, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SuiteBudgetExceeded('demo suite exceeded its wall-clock budget')
    try:
        result = subprocess.run(args, capture_output=True, timeout=min(remaining, CASE_COMMAND_SECONDS), check=False)
    except subprocess.TimeoutExpired as error:
        if remaining <= CASE_COMMAND_SECONDS:
            raise SuiteBudgetExceeded('demo suite exceeded its wall-clock budget') from error
        raise
    if result.returncode or result.stderr:
        # Keep absolute paths and any filenames emitted by FFmpeg out of the report.
        raise RuntimeError(f'{Path(args[0]).name} reported an error (exit {result.returncode})')
    return result.stdout


def check(label, actual, expected):
    if actual != expected:
        raise ValueError(f'{label}: expected {expected!r}, got {actual!r}')


def probe(path, args, deadline):
    return json.loads(run(['ffprobe', '-v', 'error', *INPUT_OPTIONS, *args, '-of', 'json', str(path)], deadline))


def probe_media(path, deadline):
    streams = probe(path, ['-show_streams'], deadline)['streams']
    video = next(s for s in streams if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic'))
    audio = [s for s in streams if s['codec_type'] == 'audio']
    dovi = next(
        (x for x in video.get('side_data_list', []) if x.get('side_data_type') == 'DOVI configuration record'), {}
    )
    return video, audio, dovi


def probe_streams(path, deadline):
    video, audio, dovi = probe_media(path, deadline)
    return video, audio[0] if audio else {}, dovi


def p7_enhancement(metadata):
    # Dolby Vision Profiles and Levels, Annex II (MEL vs. non-MEL).
    # FFprobe exposes the assembled fixed-point values rather than separate
    # integer and fractional fields; an exact 1.0 is therefore 1 << denom.
    if (
        metadata.get('disable_residual_flag') != 0
        or metadata.get('nlq_method_idc') != 0
        or metadata.get('coef_data_type') != 0
    ):
        raise ValueError('P7 RPU has no supported fixed-point residual metadata')
    denom = metadata.get('coef_log2_denom')
    components = metadata.get('components')
    if type(denom) is not int or not 0 <= denom <= 31 or not isinstance(components, list) or len(components) != 3:
        raise ValueError('incomplete P7 RPU component metadata')
    fields = ('nlq_offset', 'vdr_in_max', 'linear_deadzone_slope', 'linear_deadzone_threshold')
    actual = [tuple(component.get(field) for field in fields) for component in components]
    if any(type(value) is not int for component in actual for value in component):
        raise ValueError('P7 RPU is missing a residual field')
    return 'MEL' if all(component == (0, 1 << denom, 0, 0) for component in actual) else 'FEL'


def decode_audio(path, stream, deadline):
    run(
        [
            'ffmpeg',
            '-nostdin',
            '-v',
            'error',
            '-xerror',
            '-filter_threads',
            '1',
            *INPUT_OPTIONS,
            '-i',
            str(path),
            '-map',
            f'0:{stream["index"]}',
            '-t',
            '1',
            '-f',
            'null',
            '-',
        ],
        deadline,
    )


def check_marquee_metadata(video, audio, dovi, expected, *, secondary=None):
    # This models representative Plex/Jellyfin records from probed media.
    # It exercises Marquee itself; it is not a live-server metadata capture.
    codec, width, height, pix, fps, transfer, dv, ac, ap, channels, hdrplus = expected
    compat = dovi.get('dv_bl_signal_compatibility_id')
    if dv:
        range_type = (
            'DOVIWithHDR10Plus'
            if hdrplus
            else 'DOVIWithHDR10'
            if compat in (1, 6)
            else 'DOVIWithHLG'
            if compat == 4
            else 'DOVI'
        )
        expected_range = 'Dolby Vision'
    else:
        range_type = 'HDR10Plus' if hdrplus else {'bt709': 'SDR', 'smpte2084': 'HDR10'}.get(transfer, '')
        expected_range = 'HDR10+' if hdrplus else range_type
    expected_audio = (
        'Dolby Atmos'
        if 'Atmos' in ap
        else 'DTS-X'
        if 'DTS:X' in ap
        else 'DTS-HD MA'
        if 'DTS-HD MA' in ap
        else 'DTS-HD HR'
        if 'DTS-HD HRA' in ap
        else {'truehd': 'Dolby TrueHD', 'eac3': 'Dolby Digital Plus', 'dts': 'DTS', 'mp3': 'MP3', 'aac': 'AAC'}.get(
            ac, ''
        )
    )
    if ap in ('DTS-HD MA', 'DTS-HD HRA'):
        detail = audio_label(audio['codec_name'], audio.get('channel_layout'), audio['channels'], audio['profile'])
        check('DTS-HD playback-detail label', detail.startswith(expected_audio + ' '), True)
    plex_tracks = [
        {
            'streamType': 1,
            'codec': video['codec_name'],
            'width': video['width'],
            'height': video['height'],
            'bitDepth': 10 if '10le' in video['pix_fmt'] else 8,
            'colorTrc': video.get('color_transfer', ''),
            'frameRate': video['avg_frame_rate'],
            'DOVIPresent': bool(dovi),
            'DOVIProfile': dovi.get('dv_profile'),
            'DOVIBLPresent': dovi.get('bl_present_flag'),
            'DOVIBLCompatID': dovi.get('dv_bl_signal_compatibility_id'),
            'HDR10PlusPresent': hdrplus,
            'videoDynamicRange': range_type,
        }
    ]
    jf_tracks = [
        {
            'Type': 'Video',
            'Codec': video['codec_name'],
            'Width': video['width'],
            'Height': video['height'],
            'BitDepth': 10 if '10le' in video['pix_fmt'] else 8,
            'ColorTransfer': video.get('color_transfer', ''),
            'AverageFrameRate': video['avg_frame_rate'],
            'RealFrameRate': video['r_frame_rate'],
            'VideoRangeType': range_type,
            'DvProfile': dovi.get('dv_profile'),
        }
    ]
    for audio_track in (audio, secondary):
        if not audio_track:
            continue
        plex_tracks.append(
            {
                'streamType': 2,
                'codec': audio_track['codec_name'],
                'channels': audio_track['channels'],
                'profile': audio_track.get('profile', ''),
            }
        )
        jf_tracks.append(
            {
                'Type': 'Audio',
                'Codec': audio_track['codec_name'],
                'Channels': audio_track['channels'],
                'Profile': audio_track.get('profile', ''),
            }
        )
    for provider, tracks, item in (
        ('plex', plex_tracks, {'Media': [{'Part': [{'Stream': plex_tracks}]}]}),
        ('jellyfin', jf_tracks, {'MediaSources': [{'MediaStreams': jf_tracks}]}),
    ):
        parsed = media_video(provider, {}, tracks)
        check(provider + ' codec', parsed.codec, codec)
        check(provider + ' dimensions', (parsed.width, parsed.height), (width, height))
        check(provider + ' Hades original eligible', parsed.usable(native_dolby_vision=True), True)
        check(provider + ' Dolby Vision source', parsed.dolby_vision, bool(dv))
        if not dv:
            check(provider + ' source range', parsed.hdr, expected_range)
        elif compat == 4:
            check(provider + ' HLG base layer', parsed.hdr, 'HLG')
            check(provider + ' HLG base layer eligible', parsed.dv_only, False)
        if dv in (4, 5) or (provider == 'plex' and dv == 10):
            check(provider + ' legacy DV-only exclusion', parsed.usable(), False)
        check(
            provider + ' exact cadence / VFR safety',
            stream_rate(tracks, provider == 'plex'),
            -1 if fps == 'VFR' else float(Fraction(fps)),
        )
        badges = []
        variants(provider, item, badges)
        found = {badge['kind']: badge['text'] for _, row in badges for badge in row}
        check(provider + ' range badge', found.get('range', ''), expected_range)
        check(provider + ' sound badge', found.get('sound', ''), expected_audio)


def check_variable_cadence(frames):
    stamps = [frame.get('best_effort_timestamp') for frame in frames]
    if any(type(stamp) is not int for stamp in stamps):
        raise ValueError('incomplete frame timestamps cannot establish variable cadence')
    periods = {b - a for a, b in zip(stamps, stamps[1:])}
    if len(periods) < 2 or min(periods) <= 0:
        raise ValueError('expected at least two distinct positive frame intervals')


def demo_budget_seconds(cases=None):
    cases = CASES if cases is None else cases
    extended = sum(P7_ENHANCEMENT.get(name) == 'FEL' or values[4] == 'VFR' for name, values in cases.items())
    return suite_seconds(len(cases), extended, len(SECONDARY_AUDIO))


def check_demo(path, expected, deadline):
    codec, w, h, pix, fps, transfer, dv, ac, ap, ch, hdrplus = expected
    video, audio_tracks, dovi = probe_media(path, deadline)
    for name, value in (('codec_name', codec), ('width', w), ('height', h), ('pix_fmt', pix)):
        check(name, video.get(name), value)
    if fps == 'VFR':
        check('nominal FPS', video.get('r_frame_rate'), '60/1')
        average = Fraction(video['avg_frame_rate'])
        if not 59 < average < 60:
            raise ValueError('expected average below the nominal 60 Hz rate')
    else:
        check('avg_frame_rate', video.get('avg_frame_rate'), fps)
    if transfer == 'unknown':
        check('unreported color transfer', video.get('color_transfer') in (None, '', 'unknown', 'unspecified'), True)
    elif transfer is not None:
        check('color_transfer', video.get('color_transfer'), transfer)
    check('Dolby Vision profile', dovi.get('dv_profile'), dv)
    if dv:
        check('RPU present flag', dovi.get('rpu_present_flag'), 1)
        check('enhancement layer flag', dovi.get('el_present_flag'), int(dv in (4, 7)))
        if path.name in DOVI_BASE_COMPAT:
            check(
                'Dolby Vision base compatibility',
                dovi.get('dv_bl_signal_compatibility_id'),
                DOVI_BASE_COMPAT[path.name],
            )

    # Inspect representative early packets, with extra samples for P7 FEL and VFR.
    sample_count = 96 if P7_ENHANCEMENT.get(path.name) == 'FEL' else (40 if fps == 'VFR' else 12)
    frames = probe(
        path,
        [
            '-select_streams',
            str(video['index']),
            '-read_intervals',
            f'%+#{sample_count}',
            '-show_frames',
            '-show_entries',
            'frame=side_data_list,best_effort_timestamp',
        ],
        deadline,
    ).get('frames', [])
    if not frames:
        raise ValueError('No decoded video frames')
    if fps == 'VFR':
        check_variable_cadence(frames)
    side = [s for f in frames for s in f.get('side_data_list', [])]
    types = {s.get('side_data_type', '') for s in side}
    check('HDR10+ frame metadata', any('SMPTE2094-40' in t for t in types), hdrplus)
    if dv in (4, 5, 7, 8):
        check('Dolby Vision RPU in decoded frame', 'Dolby Vision RPU Data' in types, True)
    if dv == 7:
        rpu = [s for s in side if s.get('side_data_type') == 'Dolby Vision Metadata']
        check('P7 RPU metadata present', bool(rpu), True)
        check('P7 enhancement layer kind', {p7_enhancement(metadata) for metadata in rpu}, {P7_ENHANCEMENT[path.name]})
    if transfer == 'smpte2084' and (dv in (None, 7, 8, 10) or hdrplus):
        check('Mastering display metadata', 'Mastering display metadata' in types, True)
    audio = audio_tracks[0] if audio_tracks else {}
    check('Audio codec', audio.get('codec_name'), ac)
    if ac:
        check('Audio channels', audio.get('channels'), ch)
        if ap and ap not in audio.get('profile', ''):
            raise ValueError(f'Audio profile {audio.get("profile")!r} missing {ap!r}')
        decode_audio(path, audio, deadline)
    secondary = None
    if path.name in SECONDARY_AUDIO:
        check('Audio track count', len(audio_tracks), 2)
        secondary = audio_tracks[1]
        check('Secondary audio', (secondary.get('codec_name'), secondary.get('channels')), SECONDARY_AUDIO[path.name])
        decode_audio(path, secondary, deadline)
    check_marquee_metadata(video, audio, dovi, expected, secondary=secondary)
    return len(frames)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo_dir', type=Path)
    folder = parser.parse_args(argv).demo_dir.resolve()
    # Validate exactly the cases we are about to run, not the initial source literal.
    cases = dict(CASES)
    if len(cases) < MINIMUM_DEMOS:
        parser.error(f'the runtime demo manifest must require at least {MINIMUM_DEMOS} demos; found {len(cases)}')
    if not folder.is_dir() or not all(shutil.which(executable) for executable in ('ffmpeg', 'ffprobe')):
        parser.error('expected a demo directory and ffmpeg/ffprobe on PATH')
    budget = demo_budget_seconds(cases)
    deadline = time.monotonic() + budget
    failures = []
    for index, (name, expected) in enumerate(cases.items()):
        path = folder / name
        try:
            if time.monotonic() >= deadline:
                raise SuiteBudgetExceeded
            if path.is_symlink() or not path.is_file():
                raise RuntimeError('expected a regular fixture file')
            frames = check_demo(path, expected, deadline)
            print(f'PASS {name} ({frames} decoded frames)', flush=True)
        except SuiteBudgetExceeded:
            print(
                f'FAIL demo suite: wall-clock budget exhausted ({budget}s); '
                f'{len(cases) - index} fixture check(s) incomplete.',
                flush=True,
            )
            return 1
        except subprocess.TimeoutExpired:
            print(f'FAIL {name}: FFmpeg probe/decode timeout', flush=True)
            failures.append(name)
        except (ValueError, KeyError, StopIteration, RuntimeError) as error:
            print(f'FAIL {name}: {error}', flush=True)
            failures.append(name)
        except OSError:
            print(f'FAIL {name}: could not read fixture or launch FFmpeg', flush=True)
            failures.append(name)
    print(
        f'{len(cases) - len(failures)}/{len(cases)} demo checks passed. Software-only; HDMI/passthrough not verified.'
    )
    return bool(failures)


if __name__ == '__main__':
    sys.exit(main())
