# Marquee source and release compliance

This is a manual release gate for source publication and application ZIP distribution. It does not claim that a build or history has passed.

1. Confirm eligible source rights under the selected GPL-3.0-or-later scope; retain all current and upstream credits. Inventory complete public-intended source/history, LFS, tags, release assets, documents and screenshots.
2. Pin own release commit/tree, Python/PySide6/Qt module versions, all bundled/transitive packages, wheel hashes and runtime ABI. Distinguish runtime from test/build dependencies and document where app-only ZIP relies on the OS.
3. Include license texts, notices, SBOM, source manifest and modification/build/install instructions. If shipping LGPL binaries, provide their exact corresponding source and compatible library replacement or relink route as applicable. If GPL binaries are shipped, include/provide corresponding source under each applicable version's terms.
4. Inspect the actual final ZIP and OS payload for notices, missing sources and unknown binaries. Do not infer compliance solely from requirements.txt.
5. Verify provider opt-in, personal API keys, quota, cache/privacy handling and brand attribution; do not bundle user keys, tokens, private data, example real film posters or media, cached ratings, credentials or signing secrets.
6. Use fictional titles/mock artwork or independently rights-cleared documentation images, screenshots and demo content. Keep license evidence for each asset. No unapproved third-party logos.
7. Independent code/license review, exact file inventory, source and ZIP hashes, signed public release documentation only after all required gates pass. Public source and ZIP may have different dispositions. No release before all applicable approved release conditions are met.

Suggested output: SBOM (SPDX or CycloneDX), exact release-provenance.json, notices/licenses, source archive and checksum, app archive checksum, and redacted compliance checklist.

References: [GPLv3](https://gcc.gnu.org/onlinedocs/libstdc%2B%2B/manual/appendix_gpl.html), [Qt LGPL](https://doc.qt.io/qt-6/lgpl.html), [FFmpeg legal](https://ffmpeg.org/legal.html). See docs/licensing.md for provider obligations.

## Instructions for recipients

For any published app package, obtain the exact tagged app source archive, SHA-256 checksum, applicable licenses/notices and build/install instructions from the corresponding release page. Match the package version and hash rather than assuming the current main branch is the release source. If an app or OTA package relies on the separately distributed Nachtzaal OS runtime, use the matching OS release's corresponding-source documentation for those runtime components. Where required by the applicable license, the release must supply additional installation, replacement/relink or source-access instructions. If material is missing, report the exact package version and artifact checksum through the project's issue tracker, without personal media, credentials or keys. This policy does not mark any existing package legally cleared.
