import base64
import hashlib
import json
import os
import secrets
import stat
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from .http import APIError, request_json

TOKEN_URL = "https://accounts.spotify.com/api/token"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
REDIRECT_URI = "http://127.0.0.1:8888/callback"


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


class OAuth:
    def __init__(self, client_id, token_path=None):
        self.client_id = client_id
        self.token_path = Path(token_path or Path.home() / ".config" / "setlist-spotify" / "token.json")

    def _save(self, token):
        self.token_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.token_path
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(path, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as stream:
                fd = -1
                json.dump(token, stream)
        finally:
            if fd != -1:
                os.close(fd)

    def _load(self):
        if not self.token_path.exists():
            return None
        if self.token_path.is_symlink() or stat.S_IMODE(self.token_path.stat().st_mode) & 0o077:
            raise APIError(f"Token file permissions are unsafe: {self.token_path}; make it private or remove it.")
        try:
            with self.token_path.open() as stream:
                token = json.load(stream)
        except (OSError, ValueError) as exc:
            raise APIError(f"Cannot read token file {self.token_path}: {exc}") from exc
        if token.get("client_id") != self.client_id:
            return None
        return token

    def token(self):
        token = self._load() if os.name != "nt" else None
        if token and token.get("access_token") and token.get("expires_at", 0) > time.time() + 60:
            return token["access_token"]
        if token and token.get("refresh_token"):
            refreshed = request_json(TOKEN_URL, method="POST", form={
                "grant_type": "refresh_token", "refresh_token": token["refresh_token"], "client_id": self.client_id,
            })
            refreshed.setdefault("refresh_token", token["refresh_token"])
            return self._store_response(refreshed)
        return self._authorize()

    def _store_response(self, response):
        if not response.get("access_token") or not response.get("expires_in"):
            raise APIError("Spotify returned an incomplete token response.")
        response["expires_at"] = time.time() + response["expires_in"]
        response["client_id"] = self.client_id
        if os.name == "nt":
            print("Spotify tokens are not saved on Windows; authorization is required on each run.")
        else:
            self._save(response)
        return response["access_token"]

    def _authorize(self):
        verifier = _b64(secrets.token_bytes(64))
        challenge = _b64(hashlib.sha256(verifier.encode()).digest())
        state = secrets.token_urlsafe(32)
        result = {}

        class Callback(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_error(404)
                    return
                result.update(parse_qs(parsed.query))
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"You can return to the terminal.")

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 8888), Callback)
        server.timeout = 180
        url = AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "scope": "playlist-modify-private",
            "redirect_uri": REDIRECT_URI, "state": state, "code_challenge_method": "S256", "code_challenge": challenge,
        })
        try:
            print(f"Open this URL to authorize Spotify:\n{url}")
            webbrowser.open(url)
            server.handle_request()
        finally:
            server.server_close()
        if result.get("state", [None])[0] != state:
            raise APIError("Spotify authorization failed or callback state did not match.")
        if result.get("error"):
            raise APIError(f"Spotify authorization denied: {result['error'][0]}")
        code = result.get("code", [None])[0]
        if not code:
            raise APIError("Spotify authorization timed out or returned no code.")
        response = request_json(TOKEN_URL, method="POST", form={
            "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
            "client_id": self.client_id, "code_verifier": verifier,
        })
        return self._store_response(response)
