import re
import unicodedata

from .http import APIError, request_json

BASE = "https://api.spotify.com/v1"


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def candidate_label(track):
    artists = ", ".join(artist["name"] for artist in track.get("artists", []))
    album = track.get("album") or {}
    return f"{track.get('name', '?')} — {artists} | {album.get('name', '?')} ({album.get('release_date', '?')})"


def exact_matches(song, tracks):
    artists = {normalize(song.artist)}
    if song.cover_artist:
        artists.add(normalize(song.cover_artist))
    return [
        track for track in tracks
        if normalize(track.get("name", "")) == normalize(song.name)
        and any(normalize(artist.get("name", "")) in artists for artist in track.get("artists", []))
    ]


class SpotifyClient:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}"}

    def search(self, title, artist):
        title = title.replace('"', "")
        artist = artist.replace('"', "")
        data = request_json(f"{BASE}/search", headers=self.headers, params={
            "q": f'track:"{title}" artist:"{artist}"', "type": "track", "limit": 10,
        })
        return [
            item for item in data.get("tracks", {}).get("items", [])
            if item.get("uri") and item.get("is_playable") is not False
        ]

    def create_playlist(self, name, description):
        return request_json(f"{BASE}/me/playlists", method="POST", headers=self.headers, data={
            "name": name, "description": description, "public": False,
        })

    def add_items(self, playlist_id, uris):
        return request_json(f"{BASE}/playlists/{playlist_id}/items", method="POST", headers=self.headers, data={"uris": uris})


class PartialPlaylistError(APIError):
    def __init__(self, playlist_url, confirmed, message):
        super().__init__(message)
        self.playlist_url = playlist_url
        self.confirmed = confirmed


def create_playlist(client, name, description, tracks):
    if not tracks:
        raise ValueError("Cannot create an empty playlist.")
    try:
        playlist = client.create_playlist(name, description)
    except APIError as exc:
        raise APIError(
            f"Playlist creation failed: {exc}. The playlist may have been created; "
            "check your Spotify account before retrying."
        ) from exc
    playlist_id = playlist.get("id")
    url = (playlist.get("external_urls") or {}).get("spotify")
    if not playlist_id:
        raise APIError("Spotify created a playlist but returned no ID. Check your Spotify account before retrying.")
    url = url or f"https://open.spotify.com/playlist/{playlist_id}"
    uris = [track["uri"] for track in tracks]
    for offset in range(0, len(uris), 100):
        try:
            client.add_items(playlist_id, uris[offset:offset + 100])
        except APIError as exc:
            raise PartialPlaylistError(
                url, offset,
                f"Adding tracks failed after {offset} confirmed items: {exc}. "
                "The failed batch may have been added; inspect the playlist before retrying.",
            ) from exc
    return url
