# Experimental SMB and NFS libraries

From Home or Settings > Servers, add an SMB or NFS share using its full URL.
SMB accepts guest access (both username and password blank), or a username
(and optional `DOMAIN\user`) with password. Automatic negotiates SMB2/3.
Explicit SMB2 and SMB3 restrict the usable dialect family. SMB1 is not
supported. NFS can use Automatic, v3 or v4; the server's export rule controls
access. For NFSv3 user-space clients on high ports, configure an appropriate
read-only export and limit it to the authorized LAN/client.

Both clients only list and read files. The app passes a private loopback HTTP
range handle to Hades rather than a credential-bearing SMB URL. There are no
kernel mounts, guest-side root operations, writes or deletes on the server.

Films are indexed by video filename. Regular episodes use a separator followed
by S01E01; season folders and Kodi-style tvshow.nfo are recognized. Film years
are inferred only from a trailing year, optionally in parentheses. Local
NFO/artwork are read when present; generic movie.nfo and folder posters are
used only for a directory with one movie. Audio-only local demo files may be
opened as technical clips. No format badges are invented for an unprobed file:
Hades detects the original video and audio streams. This beta does not yet
support watched/history syncing or resume tracking for file-only sources.
SMB/NFS editions remain separately selectable; metadata IDs do not authorize
substitution with a Plex/Jellyfin copy.

Scan work is bounded (depth eight, 1,000 directories, 20,000 entries, scan and
metadata time budgets); a partial first scan can be shown, and an existing
catalogue is retained when a refresh is incomplete. Native SMB calls are
serialized for Samba's thread safety; scan contexts are reused and background
scans defer rather than compete against active playback. A slow in-flight
network operation can still delay a request until its network timeout.

Metadata Scraper Settings allows local NFO-only (default) or optional OMDb
enrichment. See [metadata provenance and API limitations](smb-metadata.md).
Ratings labelled Rotten Tomatoes (OMDb) carry no claim about audience vs critic
and do not affect audience ranking. No provider API requests occur without the
user's explicit key. Credentials and scraper key are stored in the user's
mode-0600 configuration, not exposed to the UI after login, and intentionally
included in configuration backups so server connections can be restored.
Beta8 backups are encrypted; see [the next beta backup changes](next-beta-backup.md)
for the passwordless format, which must be kept private. Raw password, URI or path are never logged by the
app; beta telemetry includes only the provider, operation, result and timing.
