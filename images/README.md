# Nachtzaal USB images

No flash images are published yet. When available, get the image and SHA-256
checksum from [GitHub Releases](https://github.com/MikeVLienden/Nachtzaal-Marquee/releases).
Installable images are release attachments, not files committed here.
The small signed Marquee update ZIP is **not** a USB image.

1. Before reflashing, use **Settings → Create Backup** in Marquee and copy
   `nachtzaal-backup.nzb` from **Backup** (or **NZLOGS** on older images) to your computer. Flashing erases the entire
   target drive, including its backup partition.
2. Get [balenaEtcher](https://etcher.balena.io/) and verify the image's checksum.
3. In Etcher, choose **Flash from file** and open the flash image. Under **Select
   target**, double-check the USB stick's model and capacity. Choose **Flash!**
   and wait for verification.
4. Eject the USB and choose it in your PC's UEFI boot menu. If Windows offers
   to format a partition, cancel.
5. To restore your settings, copy the backup into the root of the new **Backup** partition
   and choose **Restore Backup** in Marquee with the same password.

Diagnostic logs are written separately to **Backup/logs/**.

Image build instructions are in [Nachtzaal-OS](https://github.com/MikeVLienden/Nachtzaal-OS).
