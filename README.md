# Marquee for Nachtzaal

Marquee is the TV-friendly home cinema interface for Nachtzaal. It brings
Plex and Jellyfin libraries together and hands playback to the Nachtzaal player.
The original Marquee Beelink work is credited to Tapvaro; existing source
notices and credits are retained.

Eligible independently owned Marquee code is licensed under
[GPL-3.0-or-later](LICENSE), subject to the [license scope and distribution policy](docs/licensing.md).
Existing upstream and contributor rights are preserved. See the [third-party license register](THIRD_PARTY_LICENSES.md) for outstanding release checks. See [corresponding source and release instructions](docs/source-distribution.md).

- [Configuration backup and application updates](docs/beta2.md)
- [Beta 6: native Dolby Vision and real-media regression](docs/beta6.md)
- [USB images and flashing with Etcher](images/README.md)
- [Nachtzaal-OS image build source](https://github.com/MikeVLienden/Nachtzaal-OS)

For development, install `requirements-test.txt` in a Python virtual environment
and run `python3 run-tests.py`. Use `--no-media` if FFmpeg is unavailable.
Run `python3 run-lint.py` for Python, QML, formatting and whitespace checks.
Formatting is configured through `pyproject.toml` and `.qmlformat.ini`; both use
four spaces rather than tab characters. To fix formatting, run `ruff format .`
and `pyside6-qmlformat --inplace app/qml/*.qml`.
App release versions use tags such as `v0.4.0-beta.2`, with beta builds marked
as prereleases. Publish both signed app assets described in the backup and update guide
for the release to appear in the Marquee updater.

See [Marquee releases](https://github.com/MikeVLienden/Nachtzaal-Marquee/releases) for signed app updates. No USB flash images have been published yet.

### Beta 9 compatibility

The signed app-only update includes the interface, catalogue and backup changes.
Wi-Fi, static IPv4/IPv6 and DNS configuration, date/time settings, and automatic
Hades subtitle preferences require the matching Beta 9 Nachtzaal OS image. The
app hides these settings on older images and retains manual subtitle selection.
The Hades palette and boot splash are also part of the full image, not the app
update. Configuration exports are now passwordless by default and may contain
account tokens, API keys and network-share credentials; keep backups private.
Older encrypted configuration backups can still be restored with their password.

### Optional real demo tests

Run `python3 run-tests.py --demo-dir /path/to/demo-clips` to check all nineteen
real-media fixtures listed in `tests/demo_regression.py` in addition to the
regular tests. Nothing is downloaded or added to Git. Omit `--demo-dir` to
skip the real-media suite automatically; `--no-media` skips generated media
tests as well and cannot be combined with `--demo-dir`. When explicitly
requested, a missing or incompatible clip fails the run; additional unrelated
files are ignored.

The real-demo suite is optional for routine development, **mandatory for signed
app packages and full USB image release builds**. Both build entrypoints run the
complete regression suite and lint before creating artifacts. See the [release
build instructions](docs/beta2.md).

Tests differentiate Dolby Vision P7 MEL and FEL by the [Dolby RPU residual parameters](https://ott.dolby.com/OnDelKits/Dolby_Vision_Online_Delivery_Kit/v1/Documentation/Specs/Visio_Profiles/help_files/topics/c_differ_mel_non.html) and check P8.4's HLG base and variable cadence without inventing a
fixed refresh rate. Audio checks cover DTS-HD MA/HR, DTS:X, DD+, TrueHD,
Atmos and the AC-3 secondary track; Marquee's source badges are tested with
representative Plex and Jellyfin metadata derived from the probes.

A compatible FFmpeg and ffprobe on PATH (verified with 6.1.1) check stream
metadata, initial decoded video frames and up to one second of audio per clip.
Marquee also checks source eligibility, quality badges and exact source cadence
using representative Plex/Jellyfin records built from the probed metadata.
The suite is serial and time-limited. Passing does **not** verify HDMI output,
Dolby Vision transport, HDR10+ display switching or audio passthrough.

### Beta diagnostic logging

A beta OS can enable Marquee's local diagnostics by setting
NACHTZAAL_BETA_LOGGING=1 for the Marquee process. It is off by default. Marquee
writes small, versioned MarqueeBeta JSON records to standard error for the
system journal. The OS is responsible for journal retention and USB backup.

Records cover app start/stop, browse and library results, account connected
state, provider-request outcomes and response-header latency, playback
selection and player-bridge state transitions. Repeated events are sampled
and include a suppressed counter on a subsequent sample. A fixed per-minute
budget reserves app/player entries even during provider-request storms.

Records do not include media names, URLs, paths, account identifiers, query
text, headers or credentials. Existing MarqueeError diagnostics separately
include application function and line numbers. Export tools should whitelist
these record formats rather than exporting all Qt or external-player output.
