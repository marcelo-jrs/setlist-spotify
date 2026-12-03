import re
from dataclasses import dataclass
from urllib.parse import urlparse

from .http import request_json

BASE = "https://api.setlist.fm/rest/1.0"


@dataclass(frozen=True)
class Song:
    name: str
    artist: str
    cover_artist: str | None = None
    tape: bool = False


def setlist_id(url):
    parsed = urlparse(url)
    match = re.fullmatch(r"/setlist/[^/]+/[^/]+/[^/]+-([a-zA-Z0-9]+)\.html", parsed.path)
    if parsed.scheme != "https" or parsed.hostname not in {"setlist.fm", "www.setlist.fm"} or parsed.username or parsed.password or parsed.port is not None or not match:
        raise ValueError("Expected an HTTPS setlist.fm concert URL.")
    return match.group(1)


class SetlistClient:
    def __init__(self, api_key):
        self.headers = {"x-api-key": api_key}

    def get(self, identifier):
        return request_json(f"{BASE}/setlist/{identifier}", headers=self.headers)

    def search(self, artist, page=1, date=None, venue=None):
        params = {"artistName": artist, "p": page}
        if date:
            params["date"] = date
        if venue:
            params["venueName"] = venue
        return request_json(f"{BASE}/search/setlists", headers=self.headers, params=params)


def songs_from_setlist(concert):
    artist = concert["artist"]["name"]
    result = []
    for section in concert.get("sets", {}).get("set", []):
        for song in section.get("song", []):
            name = song.get("name")
            if name:
                result.append(Song(name, artist, (song.get("cover") or {}).get("name"), bool(song.get("tape", False))))
    return result


def describe(concert):
    venue = concert.get("venue") or {}
    city = venue.get("city") or {}
    return f"{concert.get('eventDate', 'unknown date')} | {(concert.get('artist') or {}).get('name', 'unknown artist')} | {venue.get('name', 'unknown venue')} | {city.get('name', 'unknown city')}"
