# Backup changes for the next beta

- Create Backup accepts short passwords, including a single character. Enter
  the same nonempty password twice. The backup remains encrypted; prefer a
  longer password if the file is going somewhere other people can access.
- An app-only update keeps using the volume on your current boot disk. On older
  images this is still NZLOGS. New OS images use Backup (FAT label BACKUP).
- Copy `nachtzaal-backup.nzb` off the old drive before reflashing. On the new
  drive put it in the root of Backup, then use Restore Backup and the original
  password. Existing backup files do not need to be converted.
- Debug snapshots in new images are separate from configuration backups:
  `Backup/logs/`. The paired accounts and live settings still reside on STORAGE.
