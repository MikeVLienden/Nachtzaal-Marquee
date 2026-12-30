# Marquee licensing, metadata and brands

## Code and distribution

The project maintainer selected **GPL-3.0-or-later** for eligible independently owned project code: GNU GPL version 3, or at the recipient's option, any later version published by the Free Software Foundation. The unmodified GPLv3 text is in [LICENSE](../LICENSE). This applies only where Marquee has the requisite rights; preserve developer credits, existing grants and third-party licenses. Contributor authority and file-specific eligibility must still be confirmed before public distribution; this license selection does not itself clear binary distribution. The project maintainer confirms original developer permission for the intended use and publication. An app ZIP and a full OS/runtime binary distro require distinct exact provenance, notices and corresponding source checks.

## User metadata/provider risks

| Provider / rights | Verified official position (30 December 2026) | Action before public distribution |
|---|---|---|
| TMDb | Non-commercial API access with attribution; approved logo less prominent, required prominent disclaimer in About/Credits | Include permitted logo/notice: "This product uses the TMDB API but is not endorsed or certified by TMDB." Confirm exact chosen API terms, caching, deletion, user keys and commercial license if use changes. No actual fetched images/data in artifacts. |
| OMDb | API site states CC BY-NC 4.0; legal terms separately limit personal use, indexing, archiving/copying and derivative works | OPEN: confirm that local ratings-only persistent cache and exact use are permitted; keep optional own-key integration, respect quota, retain required notices, don't ship cached data or ratings. Resolve potential conflict between footer and terms. |
| IMDb / Rotten Tomatoes | No independent rights to marks, ratings or logos established by OMDb access | Use neutral descriptive text only unless specific rights confirmed. No real posters or derived dataset within releases or documentation fixtures. |
| Plex | Official developer API supports community-built tools, no endorsement. General ToS constrains competing software/reverse engineering, bypass and unauthorized distribution. Brand-specific guidelines describe permitted descriptive usage and separate approval for other uses. | Compare actual authentication/API endpoints and cached data to official docs/terms; never bypass access controls or distribute private Plex client code. Use neutral independent app identity; "Works with Plex" only within brand terms; obtain permission if intended use falls outside guidelines. |
| Jellyfin | Open-source clients welcomed; third-party client listing has FOSS and configurable-server conditions. Only documented endpoints should be used. Project logo must not be used as own logo without permission. | Review exact API calls; use unique Marquee branding; preserve user-configured server scope. |
| Privacy | Local libraries and account credentials are private; external metadata queries can reveal titles, IP and identification to providers. | Document what is sent and why; user opt-in, secure credential storage, deletion/unlink controls, no raw personal content in logs/cache exports or published artifacts. |

These provider terms affect optional service integrations, not the general right to publish original code under GPL. Keep the product free to be modified; do not impose service restrictions as new GPL restrictions on the application code. The service/content obligations remain independent.

### Primary sources

- [TMDb API FAQ / attribution](https://developer.themoviedb.org/docs/faq).
- [OMDb API key/content notice](https://www.omdbapi.com/apikey.aspx), [OMDb legal terms](https://www.omdbapi.com/legal.htm).
- [Plex developer API](https://developer.plex.tv/), [Plex terms](https://www.plex.tv/about/privacy-legal/plex-terms-of-service/), [Plex trademarks guidelines](https://www.plex.tv/about/privacy-legal/plex-trademarks-and-guidelines/).
- [Jellyfin clients](https://jellyfin.org/docs/general/clients/), [Jellyfin API support policy](https://jellyfin.org/posts/jellyfin-release-12.0/), [Jellyfin branding](https://jellyfin.org/docs/general/contributing/branding.html/).
