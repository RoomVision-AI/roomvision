"""A polite HTTP client for collecting public product pages.

Our rules (from the build plan):
  * say who we are: an identifiable User-Agent with a contact address
  * obey robots.txt, and never fetch an address with a query string (?sort=, ?page=, ...)
  * stay on the one store's website
  * wait between requests (default 3 s + a little randomness), stop at once if the store
    signals overload (429 / 503)
  * keep a local copy of everything downloaded, so the same page is never fetched twice
    by accident and the parser can be re-run offline
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

USER_AGENT_TEMPLATE = (
    "RoomVisionAI-student-project/0.1 (UFAR university project; contact: {contact})"
)


class BlockedByRules(Exception):
    """We refused to fetch this address because one of our rules forbids it."""


class StoreAskedUsToStop(Exception):
    """The store answered 429 or 503: it is overloaded or limiting us. We stop the run."""


@dataclass
class FetchResult:
    url: str
    path: Path          # where the local copy is
    from_cache: bool    # True = we did not contact the store
    status: int


class PoliteClient:
    def __init__(self, base_url: str, cache_dir: Path, contact: str,
                 delay_s: float = 3.0, timeout_s: float = 20.0, max_retries: int = 2,
                 session: requests.Session | None = None):
        if not contact or "@" not in contact:
            raise ValueError("Set SCRAPER_CONTACT in backend/.env to a team e-mail address")
        self.base_url = base_url.rstrip("/")
        self.host = urlsplit(self.base_url).netloc
        self.cache_dir = Path(cache_dir)
        self.delay_s = delay_s
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.user_agent = USER_AGENT_TEMPLATE.format(contact=contact)
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = self.user_agent
        self._robots: robotparser.RobotFileParser | None = None
        self._last_request_at = 0.0
        self.requests_made = 0
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._index_file = self.cache_dir / "index.jsonl"

    # ---------- rules ----------
    def _load_robots(self) -> None:
        rp = robotparser.RobotFileParser()
        resp = self._request(self.base_url + "/robots.txt")
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
        elif 400 <= resp.status_code < 500:
            rp.parse([])            # no robots.txt: the standard says everything is allowed
        else:
            raise StoreAskedUsToStop(f"robots.txt answered {resp.status_code}; not continuing")
        self._robots = rp

    def check_allowed(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.netloc != self.host:
            raise BlockedByRules(f"not on {self.host}: {url}")
        if parts.query:
            # Python's robotparser does not understand wildcard rules such as
            # "Disallow: /*?sort=", so we enforce the stricter rule ourselves.
            raise BlockedByRules(f"addresses with a query string are never fetched: {url}")
        if self._robots is None:
            self._load_robots()
        if not self._robots.can_fetch(self.user_agent, url):
            raise BlockedByRules(f"robots.txt disallows: {url}")

    # ---------- network ----------
    def _wait_turn(self) -> None:
        wait = self._last_request_at + self.delay_s * random.uniform(1.0, 1.3) - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _request(self, url: str, timeout_s: float | None = None) -> requests.Response:
        attempt = 0
        while True:
            self._wait_turn()
            self._last_request_at = time.monotonic()
            self.requests_made += 1
            try:
                resp = self.session.get(url, timeout=timeout_s or self.timeout_s)
            except requests.RequestException as exc:
                if attempt >= self.max_retries:
                    raise
                attempt += 1
                log.warning("network error on %s (%s), retry %d", url, exc, attempt)
                time.sleep(5 * attempt)
                continue
            if resp.status_code in (429, 503):
                raise StoreAskedUsToStop(f"{url} answered {resp.status_code}: stopping the run")
            if resp.status_code >= 500 and attempt < self.max_retries:
                attempt += 1
                log.warning("%s answered %d, retry %d", url, resp.status_code, attempt)
                time.sleep(5 * attempt)
                continue
            return resp

    # ---------- cache ----------
    def cache_path(self, url: str, kind: str) -> Path:
        return cache_path_for(self.cache_dir, url, kind)

    def get(self, url: str, kind: str, refresh: bool = False, max_age_s: float | None = None,
            timeout_s: float | None = None) -> FetchResult:
        """Return a local copy of url, downloading it only if needed.
        refresh=True always downloads again; max_age_s re-downloads copies older than that."""
        path = self.cache_path(url, kind)
        if path.exists() and not refresh:
            too_old = max_age_s is not None and time.time() - path.stat().st_mtime > max_age_s
            if not too_old:
                return FetchResult(url, path, True, 200)
        self.check_allowed(url)
        resp = self._request(url, timeout_s)
        if resp.status_code != 200:
            log.warning("%s answered %d, not saved", url, resp.status_code)
            return FetchResult(url, path, False, resp.status_code)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
        with self._index_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"url": url, "file": str(path.relative_to(self.cache_dir)),
                                "kind": kind, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                "bytes": len(resp.content)}) + "\n")
        return FetchResult(url, path, False, 200)


def cache_path_for(cache_dir: Path, url: str, kind: str) -> Path:
    """Where the local copy of url lives (the same address always gives the same file)."""
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
    ext = Path(urlsplit(url).path).suffix.lower() or ".bin"
    return Path(cache_dir) / kind / f"{name}{ext}"
