import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from setlist_spotify.auth import OAuth
from setlist_spotify.cli import choose_concert, choose_track, run
from setlist_spotify.http import APIError
from setlist_spotify.setlists import Song, setlist_id, songs_from_setlist
from setlist_spotify.spotify import PartialPlaylistError, SpotifyClient, create_playlist, exact_matches


def track(name, artist, uri, album="Album"):
    return {"name": name, "artists": [{"name": artist}], "uri": uri, "album": {"name": album}}


class SetlistTests(unittest.TestCase):
    def test_extract_url_id_and_reject_other_hosts(self):
        self.assertEqual(setlist_id("https://www.setlist.fm/setlist/a/2025/a-place-1234abcd.html?x=1"), "1234abcd")
        for url in ["https://setlist.fm.evil.com/setlist/a/2025/a-1234abcd.html", "http://setlist.fm/setlist/a/2025/a-1234abcd.html"]:
            with self.assertRaises(ValueError):
                setlist_id(url)

    def test_order_covers_tapes_and_duplicates(self):
        concert = {"artist": {"name": "Performer"}, "sets": {"set": [
            {"song": [{"name": "One"}, {"name": "Cover", "cover": {"name": "Original"}, "tape": True}]},
            {"encore": 1, "song": [{"name": "One"}]},
        ]}}
        songs = songs_from_setlist(concert)
        self.assertEqual([song.name for song in songs], ["One", "Cover", "One"])
        self.assertTrue(songs[1].tape)
        self.assertEqual(songs[1].cover_artist, "Original")

    def test_paginated_search(self):
        class Client:
            def search(self, artist, page, date, venue):
                return {"setlist": [{"artist": {"name": str(page)}}], "total": 2, "itemsPerPage": 1}
        with patch("builtins.input", side_effect=["n", "1"]), redirect_stdout(io.StringIO()):
            selected = choose_concert(Client(), "artist", None, None)
        self.assertEqual(selected["artist"]["name"], "2")


class MatchingTests(unittest.TestCase):
    def test_exact_matching_needs_title_and_artist(self):
        song = Song("Song!", "Performer", "Original")
        tracks = [track("Song", "Wrong", "1"), track("Song", "Original", "2"), track("Song Live", "Performer", "3")]
        self.assertEqual([t["uri"] for t in exact_matches(song, tracks)], ["2"])

    def test_cover_fallback_and_ambiguous_prompt(self):
        class Client:
            def search(self, title, artist):
                return [] if artist == "Performer" else [track("Song", "Original", "1"), track("Song", "Original", "2")]
        with patch("builtins.input", return_value="2"), redirect_stdout(io.StringIO()):
            result = choose_track(Client(), Song("Song", "Performer", "Original"))
        self.assertEqual(result["uri"], "2")

    def test_revised_search_and_skip(self):
        class Client:
            def search(self, title, artist):
                return [track("Another", "Artist", "1")] if title == "Another" else []
        with patch("builtins.input", side_effect=["r", "Another", "Artist", "1"]), redirect_stdout(io.StringIO()):
            result = choose_track(Client(), Song("Missing", "Artist"))
        self.assertEqual(result["uri"], "1")
        with patch("builtins.input", return_value="s"), redirect_stdout(io.StringIO()):
            self.assertIsNone(choose_track(Client(), Song("Missing", "Artist")))


class PlaylistTests(unittest.TestCase):
    def test_create_is_explicitly_private(self):
        with patch("setlist_spotify.spotify.request_json", return_value={"id": "id"}) as request:
            SpotifyClient("token").create_playlist("name", "description")
        self.assertIs(request.call_args.kwargs["data"]["public"], False)
        self.assertEqual(request.call_args.kwargs["method"], "POST")

    def test_batches_and_preserves_order(self):
        class Client:
            def __init__(self):
                self.batches = []
            def create_playlist(self, name, description):
                return {"id": "id", "external_urls": {"spotify": "url"}}
            def add_items(self, playlist_id, uris):
                self.batches.append(uris)
        client = Client()
        tracks = [{"uri": str(i)} for i in range(101)]
        self.assertEqual(create_playlist(client, "name", "desc", tracks), "url")
        self.assertEqual([len(batch) for batch in client.batches], [100, 1])
        self.assertEqual(client.batches[0] + client.batches[1], [t["uri"] for t in tracks])

    def test_partial_failure_reports_uncertain_batch(self):
        class Client:
            def create_playlist(self, name, description):
                return {"id": "id"}
            def add_items(self, playlist_id, uris):
                if uris[0] == "100":
                    raise APIError("network")
        with self.assertRaises(PartialPlaylistError) as ctx:
            create_playlist(Client(), "name", "", [{"uri": str(i)} for i in range(101)])
        self.assertEqual(ctx.exception.confirmed, 100)
        self.assertIn("may have been added", str(ctx.exception))
        self.assertEqual(ctx.exception.playlist_url, "https://open.spotify.com/playlist/id")

    def test_empty_playlist_never_created(self):
        with self.assertRaises(ValueError):
            create_playlist(None, "name", "", [])

    def test_creation_error_warns_against_blind_retry(self):
        class Client:
            def create_playlist(self, name, description):
                raise APIError("network")
        with self.assertRaisesRegex(APIError, "may have been created"):
            create_playlist(Client(), "name", "", [{"uri": "1"}])


class OAuthTests(unittest.TestCase):
    def test_windows_does_not_save_token(self):
        oauth = OAuth("client", "/tmp/unused-token.json")
        with patch("setlist_spotify.auth.os.name", "nt"), \
             patch.object(oauth, "_save") as save, redirect_stdout(io.StringIO()):
            self.assertEqual(oauth._store_response({"access_token": "token", "expires_in": 3600}), "token")
        save.assert_not_called()

    def test_token_saved_with_private_permissions_and_refreshed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "token.json"
            oauth = OAuth("client", path)
            oauth._save({"client_id": "client", "refresh_token": "refresh", "expires_at": 0})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with patch("setlist_spotify.auth.request_json", return_value={"access_token": "new", "expires_in": 3600}):
                self.assertEqual(oauth.token(), "new")
            self.assertEqual(json.loads(path.read_text())["refresh_token"], "refresh")
            os.chmod(path, 0o644)
            with self.assertRaisesRegex(APIError, "unsafe"):
                oauth.token()


class FlowTests(unittest.TestCase):
    def test_tape_exclusion_duplicate_order_and_private_confirmation(self):
        concert = {"artist": {"name": "Artist"}, "eventDate": "01-01-2025", "venue": {"name": "Venue"},
                   "sets": {"set": [{"song": [{"name": "One"}, {"name": "Tape", "tape": True}, {"name": "One"}]}]}}
        class Args:
            url = "https://www.setlist.fm/setlist/a/2025/a-1234abcd.html"
            artist = date = venue = None
        item = track("One", "Artist", "spotify:track:1")
        with patch.dict(os.environ, {"SETLIST_FM_API_KEY": "key", "SPOTIFY_CLIENT_ID": "id"}), \
             patch("setlist_spotify.cli.SetlistClient") as setlists, \
             patch("setlist_spotify.cli.OAuth") as oauth, \
             patch("setlist_spotify.cli.SpotifyClient") as spotify, \
             patch("setlist_spotify.cli.create_playlist", return_value="url") as create, \
             patch("builtins.input", side_effect=["y", "y"]), redirect_stdout(io.StringIO()):
            setlists.return_value.get.return_value = concert
            oauth.return_value.token.return_value = "token"
            spotify.return_value.search.return_value = [item]
            run(Args())
        self.assertEqual(create.call_args.args[3], [item, item])
        self.assertEqual(spotify.return_value.search.call_count, 2)


if __name__ == "__main__":
    unittest.main()
