"""Run: python tests/test_app.py. Drives the real server through SPEC section 11 tests 2 to 6 in a temp folder."""
import atexit
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
TMP = Path(tempfile.mkdtemp(prefix="vicutera-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)   # also runs when an assert fails
os.environ["VICUTERA_DATA"] = str(TMP / "data")
sys.path.insert(0, str(HERE.parent))
import uvicorn  # noqa: E402

import analyze as az  # noqa: E402
import app as gc  # noqa: E402

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    gc.PORT = s.getsockname()[1]
BASE = f"http://127.0.0.1:{gc.PORT}"


def call(path, body=None, method=None, headers=None, raw=False):
    h = {"Content-Type": "application/json", "X-Vicutera": "1"} if headers is None else headers
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data, h, method=method or ("GET" if body is None else "POST"))
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            out = r.read()
            return r.status, out if raw else json.loads(out)
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def ok(path, *a, **k):
    code, out = call(path, *a, **k)
    assert code in (200, 206), (path, code, out)
    return out


def ff(*args):
    subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", *map(str, args)], check=True)


def wait(what, done, limit=180):
    end = time.time() + limit
    while time.time() < end:
        if done():
            return
        time.sleep(0.2)
    raise AssertionError("timed out: " + what)


def export(**body):
    ok("/api/export", body)
    wait("export", lambda: gc.export["state"] != "running")
    assert gc.export["state"] == "done", gc.export["message"]


# Clip span: hand-worked numbers for a 24.63 s video
def near(got, want):
    return all(abs(x - y) < 0.01 for x, y in zip(got, want))


def span(kind, t, ln=None, lengths=gc.DEFAULT_LENGTHS):
    return gc.clip_span({"kind": kind, "t": t, "len": ln, "start": None, "stop": None}, lengths, 24.63)


assert near(span("shot", 9), (4.2, 12.2))
assert near(span("moment", 2), (0, 4))
assert near(span("shot", 9, lengths={**gc.DEFAULT_LENGTHS, "shot": 6}), (5.4, 11.4))
assert near(span("save", 14.2, 6.5), (10.3, 16.8))
assert near(span("save", 14.2), (12.4, 15.4))
assert gc.clip_span({"kind": "shot", "t": 9, "len": None, "start": 1.0, "stop": 3.0}, gc.DEFAULT_LENGTHS, 24.63) == (1.0, 3.0)

# Test 2: spaces, brackets and non-English letters. Same stem twice, to catch clips overwriting each other.
folder = TMP / "Fútbol [2026] (été) 足球"
folder.mkdir()
sample = HERE / "sample-match.mp4"
a, b = folder / "match [1] été 足球.mp4", folder / "match [1] été 足球.avi"
a.write_bytes(sample.read_bytes())
ff("-t", "20", "-i", sample, "-vf", "scale=640:480", "-c:v", "mpeg4", "-an", b)  # other size, silent, not browser-playable
before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in (a, b)}

threading.Thread(target=gc.worker, daemon=True).start()
srv = uvicorn.Server(uvicorn.Config(gc.app, host="127.0.0.1", port=gc.PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()
wait("server", lambda: srv.started, 20)

assert ok("/api/folder", {"folder": str(folder)})["count"] == 2
ids = {v["name"]: v["id"] for v in ok("/api/state")["videos"]}
va, vb = ids[a.name], ids[b.name]
zones = [{"x": .02, "y": .30, "w": .15, "h": .27}, {"x": .83, "y": .30, "w": .15, "h": .27}]
ok(f"/api/video/{va}/zones", {"zones": zones, "scope": "folder"})
ok("/api/analyze", {"ids": [va]})
wait("analysis", lambda: ok(f"/api/video/{va}")["status"] in ("ready", "failed"))
v = ok(f"/api/video/{va}")
assert v["status"] == "ready" and len(v["moments"]) >= 4, v["status"]

# Seeking and the filmstrip
code, part = call(f"/api/video/{va}/file", headers={"Range": "bytes=100-199"}, raw=True)
assert code == 206 and len(part) == 100
assert ok(f"/api/video/{va}/thumb?t=30", raw=True)[:2] == b"\xff\xd8"
assert call(f"/api/video/{va}/thumb?t=nan")[0] == 400
assert ok(f"/api/video/{va}/wave", raw=True)[1:4] == b"PNG"
assert ok("/static/logo.svg", raw=True)
assert call(f"/api/video/{vb}/wave")[0] == 404    # silent video
assert call(f"/api/video/{va}/thumb?t=99999")[0] == 404

# Test 3: preview copy
ok(f"/api/video/{vb}/preview", {})
assert az.probe(gc.DATA / f"preview-{vb}.mp4")["duration"] > 19

# Test 4: two videos of different size and sound in one reel, plus clips that would share one name
m = v["moments"][0]
ok(f"/api/moment/{m['id']}", {"status": "kept", "kind": "goal", "start": 15.5, "stop": 20.5}, "PATCH")
assert call(f"/api/moment/{m['id']}", {"start": 20}, "PATCH")[0] == 400

# Length and trim edits on a moment that is not kept: a typed length drops the trim, Reset drops both
s = v["moments"][1]["id"]
def moment_now():
    return next(x for x in ok(f"/api/video/{va}")["moments"] if x["id"] == s)
ok(f"/api/moment/{s}", {"len": 6}, "PATCH")
assert moment_now()["len"] == 6 and moment_now()["start"] is None
ok(f"/api/moment/{s}", {"start": 1, "stop": 4}, "PATCH")
assert moment_now()["len"] is None and (moment_now()["start"], moment_now()["stop"]) == (1, 4)
ok(f"/api/moment/{s}", {"len": None}, "PATCH")
assert moment_now()["len"] is None and moment_now()["start"] is None and moment_now()["stop"] is None
assert call(f"/api/moment/{s}", {"len": 0.2}, "PATCH")[0] == 400
assert call(f"/api/moment/{s}", {"start": 1, "stop": 1.2}, "PATCH")[0] == 400

for vid in (va, vb):
    ok(f"/api/video/{vid}/moment", {"t": 10, "kind": "shot"})
export(kinds=["goal", "shot"], clips=True, reel=True)
out = folder / "highlights"
clips = [p for p in out.iterdir() if "_goal" in p.name or "_shot" in p.name]
assert len(clips) == 3, [p.name for p in clips]
reel = az.probe(out / "reel_001.mp4")
assert reel["audio"] and abs(reel["duration"] - (5 + 8 + 8)) < 1, reel

# Fast clips keep the source container and codec; exporting again replaces instead of piling up
export(kinds=["goal", "shot"], clips=True, reel=False, fast=True)
fast = out / (b.name.replace("[", "_").replace("]", "_") + "_00m10s_shot.avi")
assert fast.exists(), [p.name for p in out.iterdir()]
export(kinds=["goal", "shot"], clips=True, reel=True, fast=True)
assert (out / "reel_002.mp4").exists() and len(list(out.glob("*.avi"))) == 1

# Exporting one of two same-named videos alone must leave the other one's clip as it was
other = next(p for p in out.iterdir() if ".mp4_00m10s_shot" in p.name)
size = other.stat().st_size
export(video_id=vb, kinds=["shot"], clips=True, reel=False)
assert other.stat().st_size == size and len(list(out.glob("*_00m10s_shot*"))) == 3

# Test 5: closing during detection loses no reviewed moment
with gc.db() as c:
    c.execute("UPDATE video SET status='working' WHERE id=?", (va,))
code = "import app; app.reset_interrupted(); c = app.sqlite3.connect(app.DATA / 'vicutera.db');" \
       "print(c.execute(\"SELECT (SELECT COUNT(*) FROM video WHERE status='working'), " \
       "(SELECT COUNT(*) FROM moment WHERE status='kept')\").fetchone())"
r = subprocess.run([sys.executable, "-c", code], cwd=HERE.parent, capture_output=True, text=True)
assert r.stdout.strip() == "(0, 3)", (r.stdout, r.stderr[-500:])

# Test 6: other sites are refused
own = {"X-Vicutera": "1", "Content-Type": "application/json"}
assert call("/api/state", headers={"Host": "evil.example"})[0] == 400
assert call("/api/state", headers={"Origin": "http://evil.example"})[0] == 403
assert call(f"/api/video/{va}/thumb?t=1", headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
assert call("/api/lengths", {"shot": 8}, headers={"Content-Type": "application/json"})[0] == 403
assert ok("/api/lengths", {"shot": 50}, headers=own) == {"goal": 5, "shot": 20, "save": 3, "moment": 4}
assert call("/api/lengths", {"pitch": 3}, headers=own)[0] == 400
assert call("/api/lengths", {"save": "3"}, headers=own)[0] == 400
assert ok("/api/state")["lengths"]["shot"] == 20

# A removed video takes its preview copy with it, because ids are reused; sources are never changed
assert {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in (a, b)} == before
b.unlink()
ok("/api/folder", {"folder": str(folder)})
assert not (gc.DATA / f"preview-{vb}.mp4").exists()

# Old database (before len and kinds): untouched automatic edges become "not trimmed", hand trims stay
old = TMP / "old"
old.mkdir()
oc = sqlite3.connect(old / "vicutera.db")
oc.executescript("""
CREATE TABLE video(id INTEGER PRIMARY KEY, path TEXT UNIQUE, folder TEXT, name TEXT,
  status TEXT DEFAULT 'new', error TEXT DEFAULT '', duration REAL DEFAULT 0, curve TEXT DEFAULT '[]',
  zones TEXT, reviewed INTEGER DEFAULT 0);
CREATE TABLE moment(id INTEGER PRIMARY KEY, video_id INTEGER REFERENCES video(id) ON DELETE CASCADE,
  t REAL, start REAL, stop REAL, kind TEXT, source TEXT, status TEXT, score REAL, feats TEXT);
CREATE TABLE setting(k TEXT PRIMARY KEY, v TEXT);
INSERT INTO video(id,path,folder,name,duration,error) VALUES
  (1,'a.mp4','f','a.mp4',600,''),
  (2,'b.mp4','f','b.mp4',600,'The sound looks like music, so goals cannot be heard. Tag them by hand with G, S, V and K.');
INSERT INTO moment(id,video_id,t,start,stop,kind,source,status,feats) VALUES
  (1,1,60,52,64,'skill','auto','new','[]'),
  (2,1,60,50,64,'goal','manual','kept','[]');
INSERT INTO setting VALUES('pad','{"before": 8, "after": 4}');
""")
oc.commit()
oc.close()
r = subprocess.run([sys.executable, "-c", "import app"], cwd=HERE.parent, capture_output=True, text=True,
                   env={**os.environ, "VICUTERA_DATA": str(old)})
assert r.returncode == 0, r.stderr[-500:]
oc = sqlite3.connect(old / "vicutera.db")
assert oc.execute("SELECT id,start,stop,kind FROM moment ORDER BY id").fetchall() == [(1, None, None, "moment"), (2, 50, 64, "goal")]
assert oc.execute("SELECT error FROM video WHERE id=2").fetchone()[0] == "The sound looks like music, so goals cannot be heard."
assert oc.execute("SELECT COUNT(*) FROM setting WHERE k='pad'").fetchone()[0] == 0
oc.close()

srv.should_exit = True
print("PASS")
