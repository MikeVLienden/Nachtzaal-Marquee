# Marquee for Nachtzaal

Marquee is the TV-friendly home cinema interface for Nachtzaal. It brings
Plex and Jellyfin libraries together and hands playback to the Nachtzaal player.
The original Marquee Beelink work is credited to Tapvaro; existing source
notices and credits are retained.

- [Beta 2 configuration backup and application updates](docs/beta2.md)
- [USB images and flashing with Etcher](images/README.md)
- [Nachtzaal-OS image build source](https://github.com/MikeVLienden/Nachtzaal-OS)

For development, install `requirements-test.txt` in a Python virtual environment
and run `python3 run-tests.py`. Use `--no-media` if FFmpeg is unavailable.
Run `python3 run-lint.py` for Python, QML, formatting and whitespace checks.
Formatting is configured through `pyproject.toml` and `.qmlformat.ini`; both use
four spaces rather than tab characters. To fix formatting, run `ruff format .`
and `pyside6-qmlformat --inplace app/qml/*.qml`.
App release versions use tags such as `v0.4.0-beta.2`, with beta builds marked
as prereleases. Publish both signed app assets described in the Beta 2 guide
for the release to appear in the Marquee updater.

See [Marquee releases](https://github.com/MikeVLienden/Nachtzaal-Marquee/releases) for signed app updates. No USB flash images have been published yet.
