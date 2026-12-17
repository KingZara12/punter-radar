"""Polite HTTP: per-host delay, retries, no logins."""
import time
from urllib.parse import urlparse
import requests
from .config import REQUEST_DELAY, USER_AGENT

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en,*;q=0.5"})
_last_hit: dict[str, float] = {}


def post_json(url: str, payload: dict, *, timeout: int = 20, headers: dict | None = None):
    host = urlparse(url).netloc
    wait = REQUEST_DELAY - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.time()
    try:
        r = _session.post(url, json=payload, timeout=timeout, headers=headers or {})
        return r.status_code, (r.json() if "json" in r.headers.get("content-type", "") else r.text)
    except (requests.RequestException, ValueError) as e:
        return 0, str(e)


def get(url: str, *, json: bool = False, timeout: int = 20, retries: int = 2, headers: dict | None = None):
    host = urlparse(url).netloc
    for attempt in range(retries + 1):
        wait = REQUEST_DELAY - (time.time() - _last_hit.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_hit[host] = time.time()
        try:
            r = _session.get(url, timeout=timeout, headers=headers or {})
            if r.status_code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code >= 400:
                return None
            return r.json() if json else r.text
        except (requests.RequestException, ValueError):
            time.sleep(2 * (attempt + 1))
    return None
