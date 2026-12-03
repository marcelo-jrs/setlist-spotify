import argparse
import os
import sys

from .auth import OAuth
from .http import APIError
from .setlists import SetlistClient, describe, setlist_id, songs_from_setlist
from .spotify import PartialPlaylistError, SpotifyClient, candidate_label, create_playlist, exact_matches


def choose_concert(client, artist, date, venue):
    page = 1
    while True:
        data = client.search(artist, page, date, venue)
        concerts = data.get("setlist", [])
        if not concerts:
            raise APIError("No matching setlists found.")
        print(f"\nConcerts (page {page}):")
        for index, concert in enumerate(concerts, 1):
            print(f"  {index}. {describe(concert)}")
        total = data.get("total", len(concerts))
        page_size = data.get("itemsPerPage", len(concerts))
        more = page * page_size < total
        prompt = "Choose a number" + (", n for next page" if more else "") + (", p for previous page" if page > 1 else "") + ", or q to quit: "
        answer = input(prompt).strip().lower()
        if answer == "q":
            raise KeyboardInterrupt
        if answer == "n" and more:
            page += 1
        elif answer == "p" and page > 1:
            page -= 1
        elif answer.isdigit() and 1 <= int(answer) <= len(concerts):
            return concerts[int(answer) - 1]
        else:
            print("Invalid selection.")


def choose_track(client, song):
    candidates = client.search(song.name, song.artist)
    if song.cover_artist and not exact_matches(song, candidates):
        seen = {candidate["uri"] for candidate in candidates}
        candidates.extend(candidate for candidate in client.search(song.name, song.cover_artist) if candidate["uri"] not in seen)
    matches = exact_matches(song, candidates)
    if len(matches) == 1:
        print(f"  Matched: {candidate_label(matches[0])}")
        return matches[0]
    while True:
        print(f"\nChoose a recording for {song.name} ({song.artist}" + (f"; cover of {song.cover_artist}" if song.cover_artist else "") + "):")
        for index, track in enumerate(candidates, 1):
            print(f"  {index}. {candidate_label(track)}")
        if not candidates:
            print("  No results.")
        answer = input("Number, r to revise search, or s to skip: ").strip().lower()
        if answer == "s":
            return None
        if answer == "r":
            title = input("Track title: ").strip()
            artist = input("Artist: ").strip()
            if not title or not artist:
                print("Both title and artist are required.")
                continue
            candidates = client.search(title, artist)
        elif answer.isdigit() and 1 <= int(answer) <= len(candidates):
            return candidates[int(answer) - 1]
        else:
            print("Invalid selection.")


def run(args):
    api_key = os.environ.get("SETLIST_FM_API_KEY")
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    if not api_key or not client_id:
        raise ValueError("Set SETLIST_FM_API_KEY and SPOTIFY_CLIENT_ID environment variables.")
    setlists = SetlistClient(api_key)
    if args.url:
        concert = setlists.get(setlist_id(args.url))
    else:
        concert = setlists.get(choose_concert(setlists, args.artist, args.date, args.venue)["id"])
    songs = songs_from_setlist(concert)
    if not songs:
        raise ValueError("This setlist contains no songs.")
    live = [song for song in songs if not song.tape]
    if not live:
        raise ValueError("This setlist contains no non-tape songs.")
    print(f"\nSetlist: {describe(concert)}")
    for song in songs:
        print(f"  {song.name}" + (" [tape, excluded]" if song.tape else "") + (f" [cover: {song.cover_artist}]" if song.cover_artist else ""))
    if input("Match these songs with Spotify? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Cancelled.")
        return
    spotify = SpotifyClient(OAuth(client_id).token())
    selected, skipped = [], []
    for song in live:
        track = choose_track(spotify, song)
        if track:
            selected.append(track)
        else:
            skipped.append(song.name)
    print("\nPlaylist preview:")
    for track in selected:
        print(f"  {candidate_label(track)}")
    if skipped:
        print("Skipped: " + ", ".join(skipped))
    if not selected:
        print("No tracks selected; no playlist created.")
        return
    if input("Create this private playlist? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Cancelled.")
        return
    artist = concert["artist"]["name"]
    date = concert.get("eventDate", "unknown date")
    venue = (concert.get("venue") or {}).get("name", "concert")
    name = f"{artist} — {venue} ({date})"
    description = f"Setlist from setlist.fm: {concert.get('url', '')}"
    url = create_playlist(spotify, name, description, selected)
    print(f"Created: {url}")
    if skipped:
        print("Skipped: " + ", ".join(skipped))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create a Spotify playlist from a setlist.fm concert.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create", help="Find a concert and create a private playlist")
    source = create.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="setlist.fm concert URL")
    source.add_argument("--artist", help="Artist to search for")
    create.add_argument("--date", help="Concert date (dd-MM-yyyy; artist search only)")
    create.add_argument("--venue", help="Venue name (artist search only)")
    args = parser.parse_args(argv)
    if args.url and (args.date or args.venue):
        parser.error("--date and --venue require --artist")
    try:
        run(args)
    except PartialPlaylistError as exc:
        print(f"Error: {exc}\nPlaylist: {exc.playlist_url}", file=sys.stderr)
        return 1
    except (APIError, ValueError, OSError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
