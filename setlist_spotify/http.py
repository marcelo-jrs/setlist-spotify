import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class APIError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def request_json(url, *, method="GET", headers=None, params=None, data=None, form=None):
    if params:
        url += "?" + urlencode(params)
    headers = dict(headers or {})
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    elif form is not None:
        body = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        body = None
    headers.setdefault("Accept", "application/json")
    request = Request(url, data=body, headers=headers, method=method)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                payload = response.read()
                return json.loads(payload) if payload else {}
        except HTTPError as exc:
            if method == "GET" and exc.code == 429 and attempt < 2:
                retry_after = exc.headers.get("Retry-After", "1")
                try:
                    delay = min(max(float(retry_after), 0), 30)
                except ValueError:
                    delay = 1
                time.sleep(delay)
                continue
            raise APIError(f"HTTP {exc.code} from {url.split('?')[0]}", exc.code) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise APIError(f"Network error accessing {url.split('?')[0]}: {exc.reason if isinstance(exc, URLError) else exc}") from exc
        except (ValueError, UnicodeDecodeError) as exc:
            raise APIError(f"Invalid JSON from {url.split('?')[0]}") from exc
