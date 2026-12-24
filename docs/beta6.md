# Marquee 0.4.0 Beta 6

## Native Dolby Vision source selection

Nachtzaal's bundled Hades/Kodi socket player may attempt the original Dolby
Vision stream directly, including HEVC profiles 4/5 and AV1 profile 10. The
older mandatory SDR/HDR10-base-layer rule remains active in Qt, software HDR
preview and explicit mpv boot mode. Direct-play constraints, supported codec
checks, 4K limit, verified copy identity and user source preference are retained.

A known native Dolby Vision source may rank ahead of HDR10+ and HDR10 in automatic mode.
Explicit HDR10+ metadata also outranks static HDR10 on the Hades route.
Profile 4 and unclassified DV-only sources may be handed to Hades as an
experiment, but are not automatically promoted over a known HDR10 original.
Labels describe the source, not a confirmed HDMI output mode. The donor
documents P5 and AV1 P10 playback (different hardware); P4 support is unverified.
The actual RTX/TV/receiver combination must still be tested.

## Optional real media regression

Run `python3 run-tests.py --demo-dir /path/to/demo-clips`.
See [README](../README.md) for requirements. External media remains local and
is never included in the release or flash image. The suite validates actual
stream/initial frame metadata, bounded software decoding, and representative
Plex/Jellyfin source decisions and badges, including exact 23.976/24/59.94
cadence. Neither software decoding nor metadata establishes the HDMI mode,
audio passthrough, or hardware support for all Dolby Vision profiles.
