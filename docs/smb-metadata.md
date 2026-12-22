# Optional SMB title metadata (Beta8)

The SMB connection itself remains independent of the metadata provider. The
default is offline: no API key or remote lookup is required to browse and play
files. Kodi-compatible XML NFO sidecars can supply movie, show and episode
titles, release years, plots, genres, exact external IDs and named ratings.
No URL, embedded artwork link or script in an NFO is executed or followed.
Only UTF-8 XML within 256 KiB and the expected movie/show/episode root is
accepted; document type and entity declarations are rejected.

## What Kodi does

The official [Kodi movie scraper](https://kodi.wiki/view/Add-on:The_Movie_Database_Python)
uses TMDb for metadata and some artwork, optionally fanart.tv for artwork and
IMDb/Trakt for ratings. Its [source](https://github.com/xbmc/metadata.themoviedb.org.python)
shows the scraper is separate from the playback core. It supports reliable
lookups using external IDs as well as a title/year search. The
[Kodi TV scraper](https://kodi.wiki/view/Add-on:TMDb_TV_Shows) uses TMDb for shows.
[Movie NFO](https://kodi.wiki/view/NFO_files/Movies) and
[episode NFO](https://kodi.wiki/view/NFO_files/Episodes) are documented offline
alternatives to scraping.

Do not reuse Kodi's API keys or copy its scraper implementation. Access to an
API and rights to display redistributable metadata are separate issues.

## Beta8 provider

[OMDb](https://www.omdbapi.com/) provides a documented title/IMDb-ID REST API
with HTTPS. [Get your own API key](https://www.omdbapi.com/apikey.aspx);
the free tier is limited to 1,000 requests/day. OMDb states its data is
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/): use it only
for noncommercial purposes with attribution to OMDb (API by Brian Fritz).
No key, provider contents or API response are distributed in a release.
No OMDb poster API or external image download is implemented in this beta.

Opting in by configuring a key permits Marquee to send an IMDb ID or an exact
title and release year, plus movie/series type, to OMDb. It does not send an SMB
URL, paths, server names, usernames, passwords, watch history, or any Plex or
Jellyfin token. Title-only guesses and episode title lookups are intentionally
not performed, so files without a known year or explicit IMDb ID still play but
may remain unscored. Exact response type, ID or title+year is required.

The provider code uses HTTPS with certificate validation, disables proxy
inheritance and redirects, limits response sizes, applies a four-second
network timeout and a bounded per-scan request/time budget. Auth/rate/network
failures stop further online requests for that scan. Successful requests are
cached locally for seven days, exact-match misses for a day; the cache is
bounded to 1,500 records/8 MiB and uses private file permissions. No API key
or URL is stored in the metadata cache; telemetry contains only a provider
name, operation, status and duration. Local values override online fields.

## Rating provenance

An explicit IMDb rating may be labelled IMDb. The generic Rotten Tomatoes
entry reported by OMDb does not independently identify audience vs critic in
its documented contract, so display it as "Rotten Tomatoes (OMDb)" and do
not use it for the audience ranking. Named local NFO ratings (Tomatometer,
Popcornmeter, IMDb, TMDb, TVDb) retain their explicit source and scale.
Unknown, malformed or out-of-range data is omitted. Never manufacture an
audience score from a critic score or an unspecified community rating.

For direct Rotten Tomatoes data, [its licensing page](https://www.rottentomatoes.com/help_desk/licensing)
requires business approval for API/data feeds and trademark use, attribution
and score links to the original pages; [its terms](https://www.rottentomatoes.com/policies/terms-of-use)
disallow unauthorized scraping. There is no direct RT web scraping in Beta8.
TMDb's [API FAQ](https://developer.themoviedb.org/docs/faq) offers
noncommercial API access with attribution; TheTVDB's
[API licensing](https://www.thetvdb.com/api-information) requires project
access and attribution, with [licensed or user-supported model](https://support.thetvdb.com/kb/faq.php?id=62).
These can be considered separate providers in later releases with their own
credentials and licenses. No IMDb/TVDb/TMDb direct credentials are shipped.

Tests are entirely synthetic. They test identity matching, safe parsing,
network failure handling, key-free logging and the private cache; they do not
prove a live commercial provider key or third-party access.
