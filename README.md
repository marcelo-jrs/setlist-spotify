# setlist-spotify

Create a private Spotify playlist from a setlist.fm concert. Search for a concert or use its URL, review uncertain song matches, and confirm the playlist before creation. Song order and repetitions are retained; tape tracks are excluded.

## Requirements

- Python 3.10 or later, managed with [conda](https://docs.conda.io/) (Miniconda or Anaconda).
- A [setlist.fm API key](https://api.setlist.fm/docs). Its API is free for non-commercial projects; review the current terms and attribution requirements.
- A [Spotify developer application](https://developer.spotify.com/dashboard) with Web API access. Spotify currently requires the owner of a development-mode app to have an active Premium subscription; development-mode access and user limits apply. See the [Spotify migration guide](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide).
- A browser on the same machine and an available loopback port 8888.

Register `http://127.0.0.1:8888/callback` as a redirect URI in the Spotify app dashboard. The URI must match exactly. The CLI uses Authorization Code with PKCE and requests only `playlist-modify-private`; no client secret is needed.

## Setup

From this directory:

```sh
conda create -n setlist-spotify python=3.12
conda activate setlist-spotify
python -m pip install .
export SETLIST_FM_API_KEY='your-setlist-fm-api-key'
export SPOTIFY_CLIENT_ID='your-spotify-client-id'
```

On Windows PowerShell, activate the environment and configure credentials instead with:

```powershell
conda create -n setlist-spotify python=3.12
conda activate setlist-spotify
python -m pip install .
$env:SETLIST_FM_API_KEY = 'your-setlist-fm-api-key'
$env:SPOTIFY_CLIENT_ID = 'your-spotify-client-id'
```

Keep credentials out of shell history and shared files; use a secure secrets mechanism instead of literal shell commands where appropriate. On Unix, Spotify access and refresh tokens are stored in `~/.config/setlist-spotify/token.json`, restricted to the current user (mode 0600). The tokens are not encrypted; use an encrypted home directory and a trusted account. Delete that file to sign out locally. On Windows, tokens are not stored and authorization is required on each run. The app does not upload tokens anywhere except Spotify.

## Usage

```sh
setlist-spotify create --url 'https://www.setlist.fm/setlist/artist/2025/concert-1234abcd.html'
setlist-spotify create --artist 'Artist Name'
setlist-spotify create --artist 'Artist Name' --date 20-05-2025 --venue 'Venue Name'
```

The URL above is illustrative. For searches, select a concert from the paginated results. Inspect the setlist and confirm matching; for ambiguous or absent matches select a recording, revise the search, or skip. Exact unambiguous title-and-artist matches are selected automatically. Covers prefer the performing artist, then the original artist. The preview identifies recordings by artist, album and release date. Confirm creation only after reviewing it.

An empty or tape-only setlist is not created. Some songs may be unavailable or represented by multiple versions; a match is not guaranteed to be the exact performance. If an add operation fails, the CLI prints the playlist URL and confirmed count. A failed batch may nevertheless have been applied: inspect Spotify before retrying to avoid duplicates. Likewise, after a failed creation request, inspect your account before retrying.

## Development

The application has no runtime dependencies outside Python's standard library.

```sh
python -m unittest discover -s tests -v
python -m setlist_spotify.cli --help
```
