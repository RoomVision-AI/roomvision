"""Product cutouts on the server, without putting store images in Git.

The cutouts (data/cutouts/...) are made on the team laptop and are store images, so they
must not go into the public repository. Instead they are kept in a PRIVATE Supabase Storage
bucket and copied onto the server when it starts.

Free servers lose their disk on every restart, so what users make (room photos, wall paint,
saved renders) is also copied to the bucket as soon as it is written (keep()) and comes back
at start-up.

On the laptop, after `python -m render.cli cutouts` (from the backend folder):
    python -m app.storage_sync upload        # sends cutouts, room photos, paint, renders
    python -m app.storage_sync download      # brings back rooms made on the server

On the server this runs by itself at start-up (see main.py) when these are set:
    SUPABASE_URL           https://<project>.supabase.co
    SUPABASE_SERVICE_KEY   the project's secret (service_role) key: server only, never in the web app
    RV_BUCKET              bucket name, default "roomvision-private"

Create the bucket once in Supabase: Storage -> New bucket -> name roomvision-private,
"Public bucket" OFF.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import requests

from app import config

log = logging.getLogger("roomvision.storage")
FOLDERS = ["cutouts", "uploads", "paint", "seg", "renders/app"]   # brought back at start-up
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def _settings() -> tuple[str, str, str] | None:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_KEY", "")
    if not url or not key:
        return None
    return url, key, os.environ.get("RV_BUCKET", "roomvision-private")


def _headers(key: str) -> dict[str, str]:
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def _list(url: str, key: str, bucket: str, prefix: str) -> list[str]:
    """All file paths under prefix (Storage lists one folder at a time, so walk the folders)."""
    files, offset = [], 0
    while True:
        r = requests.post(f"{url}/storage/v1/object/list/{bucket}", headers=_headers(key), timeout=30,
                          json={"prefix": prefix, "limit": 1000, "offset": offset,
                                "sortBy": {"column": "name", "order": "asc"}})
        r.raise_for_status()
        entries = r.json()
        for e in entries:
            path = f"{prefix}/{e['name']}" if prefix else e["name"]
            if e.get("id") is None:            # a folder
                files.extend(_list(url, key, bucket, path))
            else:
                files.append(path)
        if len(entries) < 1000:
            return files
        offset += 1000


def download(data_dir: Path = config.DATA_DIR, folders: list[str] = FOLDERS) -> int:
    """Copy missing files from the bucket to data_dir (8 at a time). Returns how many were downloaded."""
    from concurrent.futures import ThreadPoolExecutor
    s = _settings()
    if s is None:
        log.info("SUPABASE_URL / SUPABASE_SERVICE_KEY not set: using the local data folder only")
        return 0
    url, key, bucket = s

    missing = [p for folder in folders for p in _list(url, key, bucket, folder) if not (data_dir / p).exists()]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda p: ensure(p, data_dir), missing))
    got = sum((data_dir / p).exists() for p in missing)
    log.info("bucket %s: %d of %d missing files downloaded (%s)", bucket, got, len(missing), ", ".join(folders))
    return got


def ensure(rel: str, data_dir: Path | None = None) -> Path:
    """The local path of a saved file; if it is missing here but in the bucket, fetch it first.
    So a server that lost its disk (or missed files at start-up) heals itself on first use."""
    d = data_dir or config.DATA_DIR
    target = d / rel
    s = _settings()
    if target.exists() or s is None or not rel or ".." in rel:
        return target
    url, key, bucket = s
    try:
        r = requests.get(f"{url}/storage/v1/object/{bucket}/{rel}", headers=_headers(key), timeout=30)
        if r.status_code == 200:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(target)
        else:
            log.warning("%s is not in bucket %s: %s %s", rel, bucket, r.status_code, r.text[:120])
    except Exception as e:
        log.error("could not fetch %s: %s", rel, e)
    return target


def _put(url: str, key: str, bucket: str, data_dir: Path, path: str) -> requests.Response:
    f = data_dir / path
    return requests.post(f"{url}/storage/v1/object/{bucket}/{path}", data=f.read_bytes(), timeout=60,
                         headers={**_headers(key), "Content-Type": TYPES.get(f.suffix.lower(), "application/octet-stream"),
                                  "x-upsert": "true"})


def keep(rel: str, data_dir: Path | None = None) -> None:
    """Copy one file the app just wrote to the bucket, in the background (no-op without settings)."""
    import threading
    s = _settings()
    if s is None:
        return
    d = data_dir or config.DATA_DIR

    def run() -> None:
        try:
            r = _put(*s, d, rel)
            if r.status_code >= 300:
                log.error("could not keep %s: %s %s", rel, r.status_code, r.text[:200])
        except Exception as e:
            log.error("could not keep %s: %s", rel, e)
    threading.Thread(target=run, daemon=True).start()


def upload(data_dir: Path = config.DATA_DIR) -> int:
    """Send the laptop's cutouts, room photos, paint and renders to the bucket (replacing older
    copies), so rooms made on the laptop also open on the server (same database)."""
    s = _settings()
    if s is None:
        raise SystemExit("Set SUPABASE_URL and SUPABASE_SERVICE_KEY in backend/.env first.")
    url, key, bucket = s
    count = 0
    for folder in FOLDERS:
        for f in sorted((data_dir / folder).rglob("*")) if (data_dir / folder).exists() else []:
            if not f.is_file() or f.suffix.lower() not in TYPES:
                continue
            path = f.relative_to(data_dir).as_posix()
            r = _put(url, key, bucket, data_dir, path)
            if r.status_code >= 300:
                raise SystemExit(f"upload of {path} failed: {r.status_code} {r.text[:200]}")
            count += 1
            print(f"  {path}")
    print(f"{count} files uploaded to bucket '{bucket}'")
    return count


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if sys.argv[1:] == ["upload"]:
        upload()
    elif sys.argv[1:] == ["download"]:
        print(download(), "files downloaded")
    else:
        print(__doc__)
