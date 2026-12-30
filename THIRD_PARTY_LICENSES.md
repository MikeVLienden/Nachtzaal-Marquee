# Marquee third-party register

This is a checklist, not an audited release-specific SBOM. Exact shipped files and licenses must be derived from the actual source revision, ZIP and OS runtime. Existing notices must be retained.

| Component | Baseline | Status |
|---|---|---|
| Original Marquee Beelink project (Tapvaro) | The project maintainer confirms developer permission for intended publication and modification; original credits retained | GPL-3.0-or-later selected for eligible independently owned code; confirm contributor authority and preserve existing grants |
| Python | PSF plus component notices | OPEN: exact runtime, bundled standard library and licenses |
| Qt/PySide6/Shiboken6 | Module-specific LGPL-3.0/GPL-3.0 or commercial terms | OPEN: exact version/modules, source and replacement/relink evidence, notices |
| PyAV | BSD-3-Clause; linked FFmpeg rights separate | OPEN: exact runtime vs optional/dev and library linkage/build flags |
| NumPy | BSD-3-Clause; wheel dependencies separate | OPEN: exact wheel notices and bundled libraries |
| Other runtime packages (including any Pillow, network/client packages) | Per package | OPEN: actual runtime vs build/test inventory; exact versions, license texts, bundled/transitive dependencies |
| FFmpeg/mpv/Hades playback helpers if shipped | Component/build-specific | OPEN: exact runtime and libraries; see OS compliance |
| Fonts, iconography, artwork, translations | Individual asset terms | OPEN: record origin, copyright/attribution, rights for documentation and binary recipients |
| TMDb/OMDb/Plex/Jellyfin service assets and metadata | Separate API/brand/content terms; not GPL code | OPEN: actual usage and opt-in cache policy; no redistribution of fetched content by default |

The release packaging gate requires that the exact recipient archive include the applicable license and notice documents. Validate the packaged artifact, not just repository contents.

Reference: [Qt licensing](https://doc.qt.io/QT-6/licensing.html), [Qt LGPL](https://doc.qt.io/qt-6/lgpl.html), [FFmpeg legal](https://ffmpeg.org/legal.html), [PyAV upstream](https://github.com/PyAV-Org/PyAV). Use exact original licenses and source archives for the released versions, not only upstream HEAD.

For each actual distributed component and asset, record path, version/commit, hash, license expression, original notice text, relevant source and rights, source evidence and disposition. Review the app archive separately from any OS runtime it uses.
