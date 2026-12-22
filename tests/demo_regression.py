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
from app.quality_preview import variants
from app.refresh_rate import stream_rate

# Expected values independently recorded during inspection of the original demos.
# video codec, width, height, pixel format, fps, transfer, DV profile, audio codec, audio profile substring, channels, HDR10+
CASES = {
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

CASE_COMMAND_SECONDS = 20
SUITE_SECONDS = 120
THREADS = '2'
INPUT_OPTIONS = [
    '-protocol_whitelist',
    'file',
    '-format_whitelist',
    'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,mpegts',
    '-threads',
    THREADS,
]


def run(args, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError('demo suite exceeded its wall-clock budget')
    result = subprocess.run(args, capture_output=True, timeout=min(remaining, CASE_COMMAND_SECONDS), check=False)
    if result.returncode or result.stderr:
        # Keep absolute paths and any filenames emitted by FFmpeg out of the report.
        raise RuntimeError(f'{Path(args[0]).name} reported an error (exit {result.returncode})')
    return result.stdout


def check(label, actual, expected):
    if actual != expected:
        raise ValueError(f'{label}: expected {expected!r}, got {actual!r}')


def probe(path, args, deadline):
    return json.loads(run(['ffprobe', '-v', 'error', *INPUT_OPTIONS, *args, '-of', 'json', str(path)], deadline))


def probe_streams(path, deadline):
    streams = probe(path, ['-show_streams'], deadline)['streams']
    video = next(s for s in streams if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic'))
    audio = next((s for s in streams if s['codec_type'] == 'audio'), {})
    dovi = next(
        (x for x in video.get('side_data_list', []) if x.get('side_data_type') == 'DOVI configuration record'), {}
    )
    return video, audio, dovi


def check_marquee_metadata(video, audio, dovi, expected):
    # This models representative Plex/Jellyfin records from probed media.
    # It exercises Marquee itself; it is not a live-server metadata capture.
    codec, width, height, pix, fps, transfer, dv, ac, ap, channels, hdrplus = expected
    base_hdr = dovi.get('dv_bl_signal_compatibility_id') in (1, 6)
    range_type = (
        ('DOVIWithHDR10Plus' if hdrplus else 'DOVIWithHDR10' if base_hdr else 'DOVI')
        if dv
        else ('HDR10Plus' if hdrplus else 'SDR' if transfer == 'bt709' else 'HDR10')
    )
    expected_range = 'Dolby Vision' if dv else ('HDR10+' if hdrplus else 'SDR' if transfer == 'bt709' else 'HDR10')
    expected_audio = (
        'Dolby Atmos'
        if 'Atmos' in ap
        else 'DTS-X'
        if 'DTS:X' in ap
        else {'truehd': 'Dolby TrueHD', 'eac3': 'Dolby Digital Plus', 'dts': 'DTS', 'mp3': 'MP3', 'aac': 'AAC'}.get(
            ac, ''
        )
    )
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
    if audio:
        plex_tracks.append(
            {
                'streamType': 2,
                'codec': audio['codec_name'],
                'channels': audio['channels'],
                'profile': audio.get('profile', ''),
            }
        )
        jf_tracks.append(
            {
                'Type': 'Audio',
                'Codec': audio['codec_name'],
                'Channels': audio['channels'],
                'Profile': audio.get('profile', ''),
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
        if dv in (4, 5) or (provider == 'plex' and dv == 10):
            check(provider + ' legacy DV-only exclusion', parsed.usable(), False)
        check(provider + ' exact cadence', stream_rate(tracks, provider == 'plex'), float(Fraction(fps)))
        badges = []
        variants(provider, item, badges)
        found = {badge['kind']: badge['text'] for _, row in badges for badge in row}
        check(provider + ' range badge', found.get('range'), expected_range)
        check(provider + ' sound badge', found.get('sound', ''), expected_audio)


def check_demo(path, expected, deadline):
    codec, w, h, pix, fps, transfer, dv, ac, ap, ch, hdrplus = expected
    video, audio, dovi = probe_streams(path, deadline)
    for name, value in (('codec_name', codec), ('width', w), ('height', h), ('pix_fmt', pix), ('avg_frame_rate', fps)):
        check(name, video.get(name), value)
    if transfer is not None:
        check('color_transfer', video.get('color_transfer'), transfer)
    check('Dolby Vision profile', dovi.get('dv_profile'), dv)
    if dv:
        check('RPU present flag', dovi.get('rpu_present_flag'), 1)
        check('enhancement layer flag', dovi.get('el_present_flag'), int(dv in (4, 7)))
    frames = probe(
        path,
        ['-select_streams', 'v:0', '-read_intervals', '%+#12', '-show_frames', '-show_entries', 'frame=side_data_list'],
        deadline,
    ).get('frames', [])
    if not frames:
        raise ValueError('No decoded video frames')
    side = [s for f in frames for s in f.get('side_data_list', [])]
    types = {s.get('side_data_type', '') for s in side}
    check('HDR10+ frame metadata', any('SMPTE2094-40' in t for t in types), hdrplus)
    if dv in (4, 5, 7, 8):
        check('Dolby Vision RPU in decoded frame', 'Dolby Vision RPU Data' in types, True)
    if dv == 7:
        check(
            'P7 residual-enabled metadata',
            any(
                s.get('disable_residual_flag') == 0 for s in side if s.get('side_data_type') == 'Dolby Vision Metadata'
            ),
            True,
        )
    if transfer == 'smpte2084' and (dv in (None, 7, 8, 10) or hdrplus):
        check('Mastering display metadata', 'Mastering display metadata' in types, True)
    check('Audio codec', audio.get('codec_name'), ac)
    if ac:
        check('Audio channels', audio.get('channels'), ch)
        if ap and ap not in audio.get('profile', ''):
            raise ValueError(f'Audio profile {audio.get("profile")!r} missing {ap!r}')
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
                '0:a:0',
                '-t',
                '1',
                '-f',
                'null',
                '-',
            ],
            deadline,
        )
    check_marquee_metadata(video, audio, dovi, expected)
    return len(frames)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo_dir', type=Path)
    folder = parser.parse_args().demo_dir.resolve()
    if not folder.is_dir() or not all(shutil.which(executable) for executable in ('ffmpeg', 'ffprobe')):
        parser.error('expected a demo directory and ffmpeg/ffprobe on PATH')
    deadline = time.monotonic() + SUITE_SECONDS
    failures = []
    for name, expected in CASES.items():
        path = folder / name
        try:
            if path.is_symlink() or not path.is_file():
                raise RuntimeError('expected a regular fixture file')
            frames = check_demo(path, expected, deadline)
            print(f'PASS {name} ({frames} decoded frames)', flush=True)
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
        f'{len(CASES) - len(failures)}/{len(CASES)} demo checks passed. Software-only; HDMI/passthrough not verified.'
    )
    return bool(failures)


if __name__ == '__main__':
    sys.exit(main())
