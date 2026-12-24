"""Run: python tests/test_app.py. Drives the real server through SPEC section 11 tests 2 to 6 and 8 to 16 in a temp folder."""
import base64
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
import cv2  # noqa: E402
import numpy as np  # noqa: E402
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

# Test 13: detecting again replaces the suggestions, but not one with a note
noted, count = v["moments"][1]["id"], len(v["moments"])
ok(f"/api/moment/{noted}", {"note": "Show the team"}, "PATCH")
ok("/api/analyze", {"ids": [va]})
wait("second analysis", lambda: ok(f"/api/video/{va}")["status"] in ("ready", "failed"))
v = ok(f"/api/video/{va}")
assert v["status"] == "ready" and len(v["moments"]) == count, v["moments"]
assert next(m for m in v["moments"] if m["id"] == noted)["note"] == "Show the team"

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

# Original quality joins clips of one format without encoding; different formats fall back to 1080p
def picture_width(p):
    return int(cv2.VideoCapture(str(p)).get(cv2.CAP_PROP_FRAME_WIDTH))
assert picture_width(out / "reel_002.mp4") == 1920 and "1080p" in gc.export["message"]
export(video_id=va, kinds=["goal", "shot"], clips=False, reel=True, fast=True)
assert picture_width(out / "reel_003.mp4") == picture_width(a) != 1920, gc.export["message"]
assert az.probe(out / "reel_003.mp4")["duration"] >= 12.9

# Edit: order, hidden clips and a sound that must be heard only where it was put
tone = TMP / "tone ü.wav"
ff("-f", "lavfi", "-i", "sine=f=3000:d=8", tone)
assert call("/api/edit/audio", {"path": str(b)})[0] == 400
sound = ok("/api/edit/audio", {"path": str(tone)})["id"]
e = ok("/api/edit")
assert len(e["clips"]) == 3 and e["audio"][0]["name"] == tone.name and "path" not in e["audio"][0]
first, second, third = (x["id"] for x in e["clips"])
place = {"id": sound, "at": 4, "skip": 1, "len": 3, "vol": 1, "fade": False}
ok("/api/edit", {"order": [third, first, second], "hidden": [second], "game": 0, "audio": [place]})
assert [x["id"] for x in ok("/api/edit")["clips"]] == [third, first, second]
assert call("/api/edit", {"game": 7})[0] == 400
export(edit=True)
total = sum(x["stop"] - x["start"] for x in e["clips"] if x["id"] != second)
made = az.probe(out / "edit_001.mp4")
assert made["audio"] and abs(made["duration"] - total) < 0.3, (made, total)
raw = subprocess.run([az.FFMPEG, "-loglevel", "error", "-i", str(out / "edit_001.mp4"), "-f", "f32le", "-ac", "1", "-ar", "8000", "pipe:1"],
                     capture_output=True, check=True).stdout
level = [float(abs(np.frombuffer(raw, np.float32)[int(8000 * x):int(8000 * (x + .5))]).max()) for x in (1, 3.2, 4.3, 6.2, 7.4)]
assert max(level[0], level[1], level[4]) < 0.005 < 0.05 < min(level[2], level[3]), level
assert ok(f"/api/edit/audio/{sound}/wave?t=0.5&dt=2", raw=True)[1:4] == b"PNG"

# A clip's own sound can be separated: the clip goes silent and the sound stays in step until it is moved
loud = next(x for x in e["clips"] if x["video_id"] == va)
silent = next(x["id"] for x in e["clips"] if x["video_id"] == vb)
assert call("/api/edit/audio", {"clip": silent})[0] == 400      # that video has no sound
def tracks(p):
    raw = subprocess.run([az.FFMPEG, "-loglevel", "error", "-i", str(p), "-f", "f32le", "-ac", "1", "-ar", "8000", "pipe:1"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)
ok("/api/edit", {"order": [loud["id"]], "hidden": [x["id"] for x in e["clips"] if x["id"] != loud["id"]], "game": 1, "audio": []})
export(edit=True)
own = ok("/api/edit/audio", {"clip": loud["id"]})["id"]
assert call("/api/edit/audio", {"clip": loud["id"]})[0] == 400
export(edit=True)
joined, apart = tracks(out / "edit_002.mp4"), tracks(out / "edit_003.mp4")
k = min(len(joined), len(apart)) - 4000
off = np.argmax(np.correlate(joined[4000:k], apart[4400:k - 400], "valid")) - 400     # samples the two are apart
# joining AAC parts delays the normal reel by one audio frame, 21 ms
assert abs(off) <= 200 and np.corrcoef(joined[4000:k - 400], apart[4000 - off:k - 400 - off])[0, 1] > 0.95, off
own_sound = next(a for a in ok("/api/edit")["audio"] if a["id"] == own)
ok("/api/edit", {"audio": [{**own_sound, "shift": 1.5, "len": 2}]})
export(edit=True)
moved = tracks(out / "edit_004.mp4")
assert abs(moved[:11000]).max() < 0.005 < abs(moved[12800:27000]).max() and abs(moved[29000:]).max() < 0.005
ok(f"/api/moment/{loud['id']}", {"status": "new"}, "PATCH")
ok("/api/edit", {"audio": []})
assert ok("/api/edit")["audio"] == []
ok(f"/api/moment/{loud['id']}", {"status": "kept"}, "PATCH")
assert ok("/api/edit")["audio"][0]["shift"] == 1.5      # came back with its moment
ok("/api/edit", {"audio": [], "muted": []})

# Test 14: a drawing freezes the picture. The clip gets longer, its sound pauses, and both go on together
def frames(p):
    raw = subprocess.run([az.FFMPEG, "-loglevel", "error", "-i", str(p), "-vf", "scale=160:90", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 90, 160, 3).astype(int)
def newest():
    return tracks(max(out.glob("edit_*.mp4"))), frames(max(out.glob("edit_*.mp4")))
pic = np.zeros((1080, 1920, 4), np.uint8)
pic[400:700, 800:1100] = (0, 0, 255, 255)       # a red box, BGRA
drawing = {"t": loud["start"] + 2, "hold": 3, "shapes": [{"k": "arrow", "c": "red", "p": [[.1, .2], [.5, .5]]}],
           "png": base64.b64encode(cv2.imencode(".png", pic)[1]).decode()}
for bad in ({**drawing, "hold": 99}, {**drawing, "shapes": []}, {**drawing, "png": "AAAA"}, {**drawing, "t": None}, {"t": 1}):
    assert call(f"/api/moment/{loud['id']}", {"draw": bad}, "PATCH")[0] == 400
export(edit=True)
plain, plain_pic = newest()
ok(f"/api/moment/{loud['id']}", {"draw": drawing}, "PATCH")
assert next(x for x in ok("/api/edit")["clips"] if x["id"] == loud["id"])["draw"]["hold"] == 3
export(edit=True)
drawn, drawn_pic = newest()
assert abs(len(drawn_pic) - len(plain_pic) - 90) <= 1, (len(drawn_pic), len(plain_pic))
red = [bool(f[45, 78, 0] > 180 and f[45, 78, 1] < 90) for f in drawn_pic]
assert 89 <= sum(red) <= 92 and abs(red.index(True) - 60) <= 1, (sum(red), red.index(True))
assert abs(drawn_pic[65] - drawn_pic[145]).mean() < 3 and abs(drawn_pic[160] - plain_pic[70]).mean() < 3
assert abs(drawn[17500:38500]).max() < 0.005                                  # quiet while it stands still
assert np.corrcoef(drawn[41000:56000], plain[17000:32000])[0, 1] > 0.95         # and in step after it
own = ok("/api/edit/audio", {"clip": loud["id"]})["id"]
export(edit=True)
apart = newest()[0]
k = min(len(apart), len(drawn)) - 4000
off = np.argmax(np.correlate(drawn[4000:k], apart[4400:k - 400], "valid")) - 400
assert abs(off) <= 200 and np.corrcoef(drawn[4000:k - 400], apart[4000 - off:k - 400 - off])[0, 1] > 0.95, off
assert ok(f"/api/edit/audio/{own}/wave?t={loud['start'] + 1}&dt=6", raw=True)[1:4] == b"PNG"
ok(f"/api/moment/{loud['id']}", {"draw": None}, "PATCH")                       # the separated sound follows
own_sound = next(x for x in ok("/api/edit")["audio"] if x["id"] == own)
assert abs(own_sound["len"] - (loud["stop"] - loud["start"])) < 0.001
ok("/api/edit", {"audio": [], "muted": []})

# Test 15: the time stamp shows only when asked for
export(edit=True, stamp=True)
change = abs(newest()[1][10] - plain_pic[10]).mean(axis=2)
assert change[81:87, 4:14].mean() > 20 > 3 > change[:70].mean(), change[81:87, 4:14].mean()

# Test 16: the report lists what was kept, and suggestions with a note
rep = ok("/api/report")
assert noted in [m["id"] for m in rep] and loud["id"] in [m["id"] for m in rep]
assert all(m["status"] == "kept" or m["note"] for m in rep)

# A new moment never inherits the silence of a deleted one
gone = ok(f"/api/video/{va}/moment", {"t": 60, "kind": "shot"})["id"]
ok("/api/edit/audio", {"clip": gone})
ok(f"/api/moment/{gone}", method="DELETE")
fresh = ok(f"/api/video/{va}/moment", {"t": 60, "kind": "shot"})["id"]
assert not next(x for x in ok("/api/edit")["clips"] if x["id"] == fresh)["muted"]
ok(f"/api/moment/{fresh}", method="DELETE")

# Notes stay with their moment
ok(f"/api/moment/{loud['id']}", {"note": " Watch the run by No. 7 \u8db3 "}, "PATCH")
ok(f"/api/moment/{loud['id']}", {"status": "kept"}, "PATCH")
assert next(x for x in ok("/api/edit")["clips"] if x["id"] == loud["id"])["note"] == "Watch the run by No. 7 \u8db3"
assert call(f"/api/moment/{loud['id']}", {"note": "x" * 501}, "PATCH")[0] == 400

sound = ok("/api/edit/audio", {"path": str(tone)})["id"]
tone.unlink()
assert ok("/api/edit")["audio"][0]["missing"]
ok("/api/edit", {"audio": []})
assert ok("/api/edit")["audio"] == []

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

# Exit ends the program with code 0, so start.bat closes its window
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
p = subprocess.Popen([sys.executable, "-c", f"import app,uvicorn;app.PORT={port};uvicorn.run(app.app,port={port},log_level='error')"],
                     cwd=HERE.parent, env={**os.environ, "VICUTERA_DATA": str(old)})
BASE = f"http://127.0.0.1:{port}"
def up():
    try:
        return call("/api/folders")[0] == 200
    except OSError:
        return False
wait("second app", up, 30)
assert ok("/api/folders") == [{"folder": "f", "videos": 2, "fresh": 1, "kept": 1}]
assert call("/api/quit", {}, headers={})[0] == 403 and p.poll() is None     # another site cannot close it
ok("/api/quit", {})
assert p.wait(10) == 0

srv.should_exit = True
print("PASS")
