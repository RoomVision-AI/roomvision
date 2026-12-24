"""Files kept in the private bucket: nothing happens without settings; with them, writes are
copied up and missing files come back at start-up."""
import time

from app import storage_sync


class FakeBucket:
    def __init__(self):
        self.files = {"cutouts/vega/1.png": b"png1", "uploads/a.jpg": b"jpg"}
        self.puts = []

    def post(self, url, json=None, data=None, headers=None, timeout=None):
        class R:
            status_code, text = 200, ""
            def raise_for_status(self): pass
        r = R()
        if "/object/list/" in url:
            pre = json["prefix"]
            names = sorted({k[len(pre) + 1:].split("/")[0] for k in self.files if k.startswith(pre + "/")})
            r.json = lambda: [{"name": n, "id": None if f"{pre}/{n}/" in "".join(k + "/" for k in self.files) and
                               f"{pre}/{n}" not in self.files else "x"} for n in names]
        else:
            path = url.split("/object/b/")[1]
            self.files[path] = data
            self.puts.append((path, headers["Content-Type"]))
        return r

    def get(self, url, headers=None, timeout=None):
        path = url.split("/object/b/")[1]
        class R:
            status_code = 200 if path in self.files else 404
            content = self.files.get(path, b"")
            text = "" if path in self.files else "not found"
        return R()


def test_without_settings_nothing_happens(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    assert storage_sync.download(tmp_path) == 0
    storage_sync.keep("uploads/x.jpg", tmp_path)          # no error, no thread doing anything


def test_download_and_keep(tmp_path, monkeypatch):
    bucket = FakeBucket()
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "k")
    monkeypatch.setenv("RV_BUCKET", "b")
    monkeypatch.setattr(storage_sync.requests, "post", bucket.post)
    monkeypatch.setattr(storage_sync.requests, "get", bucket.get)

    assert storage_sync.download(tmp_path, ["cutouts", "uploads", "paint"]) == 2
    assert (tmp_path / "cutouts/vega/1.png").read_bytes() == b"png1"
    assert storage_sync.download(tmp_path, ["cutouts", "uploads"]) == 0      # already there

    (tmp_path / "paint").mkdir()
    (tmp_path / "paint" / "m.png").write_bytes(b"mask")
    storage_sync.keep("paint/m.png", tmp_path)
    for _ in range(50):
        if bucket.puts:
            break
        time.sleep(0.02)
    assert bucket.puts == [("paint/m.png", "image/png")] and bucket.files["paint/m.png"] == b"mask"


def test_a_missing_file_is_fetched_when_needed(tmp_path, monkeypatch):
    bucket = FakeBucket()
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "k")
    monkeypatch.setenv("RV_BUCKET", "b")
    monkeypatch.setattr(storage_sync.requests, "get", bucket.get)
    p = storage_sync.ensure("cutouts/vega/1.png", tmp_path)
    assert p.read_bytes() == b"png1"
    assert not storage_sync.ensure("cutouts/vega/none.png", tmp_path).exists()      # not in the bucket either
    assert not storage_sync.ensure("../secret", tmp_path).exists()
