# Backup changes for the next beta

- Create Backup no longer asks for a password. The new configuration archive
  is **not encrypted** and contains login credentials and API keys. Copy it
  to a private, trusted location; do not share or publish it. The checksum
  detects accidental corruption, not deliberate editing.
- An app-only update keeps using the volume on your current boot disk. On older
  images this is still NZLOGS. New OS images use Backup (FAT label BACKUP).
- Copy `nachtzaal-backup.nzb` off the old drive before reflashing. On the new
  drive put it in the root of Backup, then use Restore Backup. New files can
  be restored without a password. Previously encrypted v1 backups still
  require their original password; the prompt appears only for those files.
  Older Marquee versions do not support the new passwordless v2 format.
- Debug snapshots in new images are separate from configuration backups:
  `Backup/logs/`. The paired accounts and live settings still reside on STORAGE.
