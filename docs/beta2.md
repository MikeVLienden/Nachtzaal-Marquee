# Nachtzaal: backup, restore and app updates

## Back up before reflashing

In Marquee, go to Settings → Settings → Create Backup. Choose a non-empty password and
confirm it. Prefer a strong, unique passphrase. Copy `nachtzaal-backup.nzb` from the existing FAT32 Backup (or legacy NZLOGS)
volume to your computer before flashing; a whole-image flash overwrites all USB
partitions. After flashing, copy it to Backup (or legacy NZLOGS) and use Restore Backup. A restore
replaces Marquee preferences, the selected HDMI audio settings and Plex/Jellyfin
connections. It does not touch the servers or export logs, caches, SSH or OS
settings. Marquee restarts. Use the same password; there is no password reset.

The temporary FAT32 mount is tied to the boot disk and is not executable. Live
configuration stays on the ext4 STORAGE volume. The backup password is not
written to disk, passed in process arguments, or sent to GitHub.

## App releases vs images

The update menu checks published GitHub releases for a compatible signed Marquee
archive. Stable and beta releases are separate choices; GitHub's prerelease
checkbox determines the channel. The user selects a version, confirms, and
Marquee restarts. Nachtzaal, Hades, firmware, drivers, partitions, and account
files are outside the app update. A failing startup returns to a previous release
or the copy bundled in the image. No updates run automatically.

The release repo is configured at image-build time. Set both
`NACHTZAAL_UPDATE_REPO=owner/repo` and `NACHTZAAL_UPDATE_PUBLIC_KEY=/path/release-pub.pem`
when running `build/alpha3/pack-usb.sh`. With neither specified, the menu
explains that no release source is configured. Do not put either the signing
private key or user data in GitHub or in an image.

Create the Ed25519 key in private release infrastructure, retain the private key
there, and give the packer only its public key. Official release builds run
the full real-media, synthetic-media and UI regressions, Python/QML lint,
and the OS tests (when an OS checkout is supplied) before signing. Install
`requirements-test.txt` in a virtual environment and provide the 19 required
local demo clips. A missing clip or failed suite blocks the build and no
signed package is created. The clips remain private and are never bundled.

From a clean source checkout, using the test virtual environment, run:

```sh
python3 tools/package-marquee-release.py vVERSION /private/release-assets \
  --key /private/release-key.pem --demo-dir /path/to/demo-clips --os-source ../Nachtzaal-OS
```

Replace `vVERSION` with the exact app version tag. The local demo and OS paths
may also be supplied through `NACHTZAAL_DEMO_DIR` and `NACHTZAAL_OS_SOURCE`.
For a standalone check without signing, run
`python3 tools/build_check.py --demo-dir /path/to/demo-clips --os-source ../Nachtzaal-OS`.

Upload `marquee-nachtzaal-app-1.zip` and its matching `.sig` as release assets,
not GitHub's auto-generated source ZIP. The tag must match `app/version.py`.
Full, clean USB images are separate release assets and are not read by the
Marquee updater. Build a new image and change the app ABI if the update needs
a new native dependency, trust root or incompatible runtime. Never publish a
personal image containing debug credentials or real user state.
