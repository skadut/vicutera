"""Run: python tests/test_app.py. Drives the real server through SPEC section 11 tests 2 to 6 and 8 to 31 in a temp folder."""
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
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).parent
TMP = Path(tempfile.mkdtemp(prefix="vicutera-test-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)   # also runs when an assert fails
os.environ["VICUTERA_DATA"] = str(TMP / "data")
tempfile.tempdir = os.environ["TMPDIR"] = str(TMP)     # starting the app clears old export folders; not those of a real one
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
version = (HERE.parent / "installer.iss").read_text("utf-8").split("AppVersion=")[1].split()[0]
assert f"<small>{version}</small>".encode() in ok("/", raw=True)     # the page names the version that Setup installs
assert call(f"/api/video/{vb}/wave")[0] == 404    # silent video
assert call(f"/api/video/{va}/thumb?t=99999")[0] == 404

# Test 3: preview copy
ok(f"/api/video/{vb}/preview", {})
assert az.probe(gc.DATA / f"preview-{vb}.mp4")["duration"] > 19

assert call("/api/export/open", {})[0] == 404    # nothing exported yet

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

# Test 31: marks that follow players show from their frame on, after the freeze, for as long as the players were followed
def pngs(n):
    return b"".join([cv2.imencode(".png", pic)[1].tobytes()] * n)
def moving(path, body):
    req = urllib.request.Request(BASE + path, body, {"Content-Type": "application/octet-stream", "X-Vicutera": "1"})
    try:
        return urllib.request.urlopen(req, timeout=60).status
    except urllib.error.HTTPError as e:
        return e.code
man = {"k": "player", "c": "cyan", "name": "Dias", "p": [[.5, .5]], "path": [[.5, .5, .1]] * 11}
marks = {**drawing, "hold": 0, "link": True, "shapes": [man]}
assert call(f"/api/moment/{loud['id']}", {"draw": {**marks, "shapes": [{**man, "path": []}]}}, "PATCH")[0] == 400
assert call(f"/api/moment/{loud['id']}", {"draw": {**marks, "shapes": drawing["shapes"]}}, "PATCH")[0] == 400       # an arrow needs a freeze
assert moving(f"/api/moment/{loud['id']}/moving", b"no picture") == 400 and moving("/api/moment/99999/moving", pngs(1)) == 404
assert moving(f"/api/moment/{loud['id']}/moving", pngs(31)) == 200
for hold in (0, 2):
    ok(f"/api/moment/{loud['id']}", {"draw": {**marks, "hold": hold}}, "PATCH")
    export(edit=True)
    seen = newest()[1]
    red = [bool(f[45, 78, 0] > 180 and f[45, 78, 1] < 90) for f in seen]
    assert abs(len(seen) - len(plain_pic) - 30 * hold) <= 1 and abs(red.index(True) - 60) <= 1, (hold, len(seen), red.index(True))
    assert abs(sum(red) - 31 - 30 * hold) <= 2, (hold, sum(red))
follow = lambda **b: call(f"/api/video/{loud['video_id']}/follow", {"t": 1, "points": [[.5, .5]], **b})
assert follow(seconds=99)[0] == follow(seconds=3, points=[])[0] == 400 and isinstance(follow(seconds=0, points=[])[1]["paths"], list)
long = {**marks, "follow": 20, "shapes": [{**man, "path": [[.5, .5, .1]] * 50 + [[0, 0, 0]] * 20 + [[.6, .5, .1]] * 131}]}      # out of sight for 2 s, then marked again
ok(f"/api/moment/{loud['id']}", {"draw": long}, "PATCH")
kept = next(m for m in ok(f"/api/video/{loud['video_id']}")["moments"] if m["id"] == loud["id"])["draw"]
assert kept["follow"] == 20 and len(kept["shapes"][0]["path"]) == 201 and kept["shapes"][0]["path"][60] == [0, 0, 0], kept["follow"]
assert call(f"/api/moment/{loud['id']}", {"draw": {**marks, "follow": 21}}, "PATCH")[0] == 400
ok(f"/api/moment/{loud['id']}", {"draw": None}, "PATCH")

# Test 15: the time stamp shows only when asked for
export(edit=True, stamp=True)
change = abs(newest()[1][10] - plain_pic[10]).mean(axis=2)
assert change[81:87, 4:14].mean() > 20 > 3 > change[:70].mean(), change[81:87, 4:14].mean()

# Test 17: a slow replay plays the clip once more at half speed, silent. Sounds after it move along, and it is not counted as a clip
ok("/api/edit", {"slow": [loud["id"]]})
assert next(x for x in ok("/api/edit")["clips"] if x["id"] == loud["id"])["slow"]
export(edit=True)
slow, slow_pic = newest()
assert gc.export["message"].startswith("1 clip "), gc.export["message"]
n = len(plain_pic)
assert abs(len(slow_pic) - 3 * n) <= 3, (len(slow_pic), n)
assert all(abs(slow_pic[n + 2 * i] - plain_pic[i]).mean() < 3 for i in (15, 60, 120))
assert abs(slow[:n * 8000 // 30]).max() > 0.05 and abs(slow[n * 8000 // 30 + 2000:]).max() < 0.005
rows = [{**loud, "draw": None, "id": i} for i in (1, 1, 2)]
rows[1]["speed"] = gc.SLOW
placed = list(gc.placed_sounds({"audio": [{"clip": 2, "skip": loud["start"], "shift": 0, "len": 1, "vol": 1}]}, [{**r, "path": ""} for r in rows]))
assert abs(placed[0]["at"] - 3 * (loud["stop"] - loud["start"])) < 0.01, placed
ok("/api/edit", {"slow": []})

# Test 18: vertical files have their own names, hold the whole picture and never replace the wide ones
wide = {p.name: p.stat().st_mtime_ns for p in out.iterdir()}
export(edit=True, vertical=True, stamp=True)
export(video_id=va, kinds=["shot"], clips=True, reel=True, vertical=True, fast=True)
tall = [p for p in out.iterdir() if p.name not in wide]
assert sorted(p.name.rsplit("_", 1)[-1] for p in tall) == ["001.mp4", "001.mp4", "vertical.mp4"], tall
for p in tall:
    film = cv2.VideoCapture(str(p))
    assert (film.get(cv2.CAP_PROP_FRAME_WIDTH), film.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (1080, 1920), p
    film.release()
assert all((out / k).stat().st_mtime_ns == t for k, t in wide.items())
film = cv2.VideoCapture(str(out / "edit_vertical_001.mp4"))
middle = cv2.cvtColor(cv2.resize(film.read()[1][656:1264], (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
film.release()
assert abs(middle.astype(int) - plain_pic[0])[:70].mean() < 5, abs(middle.astype(int) - plain_pic[0])[:70].mean()
for p in tall:
    p.unlink()

# Test 20: a quiet match is raised to the level of a loud one, and a clip's separated sound with it
quiet = folder / "quiet.mp4"
ff("-i", a, "-c:v", "copy", "-af", "volume=-14dB", quiet)
ok("/api/folder", {"folder": str(folder)})
vq = next(x["id"] for x in ok("/api/state")["videos"] if x["name"] == quiet.name)
low = ok(f"/api/video/{vq}/moment", {"t": loud["t"], "kind": loud["kind"]})["id"]
ok(f"/api/moment/{low}", {"start": loud["start"], "stop": loud["stop"]}, "PATCH")
e = ok("/api/edit")
gain = {x["id"]: x["gain"] for x in e["clips"]}
assert 13 < 20 * np.log10(gain[low] / gain[loud["id"]]) < 15 and gain[silent] == 1, gain
ok("/api/edit", {"order": [loud["id"], low], "hidden": [x["id"] for x in e["clips"] if x["id"] not in (loud["id"], low)]})
def halves():
    both = newest()[0]
    return [np.sqrt((x ** 2).mean()) for x in (both[2000:len(both) // 2 - 2000], both[len(both) // 2 + 2000:-2000])]
export(edit=True)
one, two = halves()
assert 0.75 < two / one < 1.33, (one, two)
ok("/api/edit/audio", {"clip": low})
export(edit=True)
assert 0.75 < halves()[1] / one < 1.33, (one, halves())
ok("/api/edit", {"audio": [], "muted": []})

# Test 21: fading to black between clips changes neither the length nor the first and last picture
export(edit=True)
flat = newest()[1]
ok("/api/edit", {"fade": True})
export(edit=True)
faded_sound, faded = newest()
n = len(flat) // 2
assert ok("/api/edit")["fade"] and abs(len(faded) - len(flat)) <= 1, (len(faded), len(flat))
assert faded[n - 3:n + 3].mean(axis=(1, 2, 3)).min() < 5 < 40 < min(faded[0].mean(), faded[-2].mean(), faded[n - 15].mean(), faded[n + 15].mean())
assert abs(faded_sound[n * 8000 // 30 - 150:n * 8000 // 30 + 150]).max() < 0.02
ok("/api/edit", {"fade": False})

# Test 22: a stopped export leaves no reel behind and keeps the clips it had finished; the next export runs as usual
had = set(out.iterdir())
ok("/api/export", {"edit": True})
ok("/api/export/stop", {})
wait("stop", lambda: gc.export["state"] != "running")
assert gc.export["state"] == "stopped" and set(out.iterdir()) == had, gc.export
export(edit=True)
ok(f"/api/moment/{low}", method="DELETE")
quiet.unlink()
ok("/api/folder", {"folder": str(folder)})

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
(TMP / "vicutera-export-old").mkdir()       # left by an export that was cut short
code = "import app; app.reset_interrupted(); c = app.sqlite3.connect(app.DATA / 'vicutera.db');" \
       "print(c.execute(\"SELECT (SELECT COUNT(*) FROM video WHERE status='working'), " \
       "(SELECT COUNT(*) FROM moment WHERE status='kept')\").fetchone())"
r = subprocess.run([sys.executable, "-c", code], cwd=HERE.parent, capture_output=True, text=True)
assert r.stdout.strip() == "(0, 3)", (r.stdout, r.stderr[-500:])
assert not (TMP / "vicutera-export-old").exists()

# Test 6: other sites are refused
own = {"X-Vicutera": "1", "Content-Type": "application/json"}
assert call("/api/state", headers={"Host": "evil.example"})[0] == 400
assert call("/api/state", headers={"Origin": "http://evil.example"})[0] == 403
assert call(f"/api/video/{va}/thumb?t=1", headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
assert call("/api/lengths", method="POST", headers={})[0] == 403      # no body: the answer can come before it is read, which resets the connection
assert ok("/api/lengths", {"shot": 50}, headers=own) == {"goal": 5, "shot": 20, "save": 3, "moment": 4}
assert call("/api/lengths", {"pitch": 3}, headers=own)[0] == 400
assert call("/api/lengths", {"save": "3"}, headers=own)[0] == 400
assert ok("/api/state")["lengths"]["shot"] == 20

# Test 19: auto lengths belong to the open folder. A folder without its own starts from the ones all folders shared before
with gc.db() as c:
    assert gc.lengths(c, "elsewhere") == gc.DEFAULT_LENGTHS
    gc.set_setting(c, "lengths", {"goal": 9})
    assert gc.lengths(c, "elsewhere")["goal"] == 9 and gc.lengths(c, str(folder))["goal"] == 5

# Test 23: tags outlive a missing file and a new name. Sources are never changed
assert {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in (a, b)} == before
def reopen():
    ok("/api/folder", {"folder": str(folder)})
    return {v["name"]: v for v in ok("/api/state")["videos"]}
aside = TMP / "aside.avi"
b.rename(aside)
gone = reopen()[b.name]
assert gone["id"] == vb and gone["kept"] == 1 and gone["error"] == gc.GONE
reopen()
with gc.db() as c:
    assert gc.video_or_404(c, vb)["path"] == str(b)

# Test 24: one missing or locked file costs one clip, not the export. The Edit tab says it before cutting
export(kinds=["shot"], clips=True, reel=True)
assert gc.export["message"].startswith("1 clip exported. 1 not saved: ") and "was not found" in gc.export["message"], gc.export["message"]
ok("/api/edit", {"hidden": []})
code, why = call("/api/export", {"edit": True})
assert code == 400 and "was not found" in json.loads(why)["detail"], why
mine = next(p for p in out.iterdir() if ".mp4_00m10s_shot.mp4" in p.name)
with open(mine, "rb"):
    export(video_id=va, kinds=["goal", "shot"], clips=True, reel=False)
assert "1 clip exported. 1 not saved: " in gc.export["message"] and "open in another program" in gc.export["message"], gc.export["message"]
assert not list(out.glob("*.part*"))

aside.rename(folder / "back.avi")
back = reopen()
assert back["back.avi"]["id"] == vb and back["back.avi"]["kept"] == 1 and not back["back.avi"]["error"] and len(back) == 2
a.rename(folder / "x.mp4")      # both files move one name on: match 1 becomes match 2, match 2 becomes match 3
(folder / "back.avi").rename(folder / "y.avi")
(folder / "x.mp4").rename(folder / "back.avi")
both = reopen()
assert (both["back.avi"]["id"], both["y.avi"]["id"], len(both)) == (va, vb, 2)
assert (gc.DATA / f"preview-{vb}.mp4").exists()

# Another file under an old name: what was measured of the old one is dropped. A video without any work leaves the list
ff("-t", "5", "-i", sample, "-c", "copy", folder / "new.mp4")
(folder / "y.avi").write_bytes((folder / "new.mp4").read_bytes() + b"0")
both = reopen()
assert both["y.avi"]["id"] == vb and both["y.avi"]["status"] == "new" and len(both) == 3
assert not (gc.DATA / f"preview-{vb}.mp4").exists()
(folder / "new.mp4").unlink()
assert len(reopen()) == 2

# Test 25: a half-copied file is reported, and cutting beyond its real end stops with an error instead of running forever
half = folder / "half.mkv"
ff("-i", sample, "-c", "copy", half)
half.write_bytes(half.read_bytes()[:half.stat().st_size // 2])
hid = reopen()["half.mkv"]["id"]
ok("/api/analyze", {"ids": [hid]})
wait("half file", lambda: ok(f"/api/video/{hid}")["status"] == "failed", 30)
assert "not complete" in next(v["error"] for v in ok("/api/state")["videos"] if v["id"] == hid)
n = az.probe(half)["duration"]
try:
    gc.cut({"path": str(half), "start": n - 5, "stop": n - 2, "draw": None}, TMP / "cut.mp4", True)
    raise AssertionError("nothing to cut there")
except RuntimeError as e:
    assert "damaged" in str(e)

# A second project for the tests of the Edit tab: 20 s of green, quiet at first and loud from 10 s on, with music beside it
cup = TMP / "cup 2025"
cup.mkdir()
ff("-f", "lavfi", "-i", "color=green:s=640x360:r=25:d=20", "-f", "lavfi", "-i", "sine=1000:r=48000:d=20,volume='if(lt(t,10),0.02,0.8)':eval=frame",
   "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", cup / "final.mp4")
ff("-f", "lavfi", "-i", "sine=440:r=48000:d=30", cup / "song.wav")
ok("/api/folder", {"folder": str(cup)})
vid = ok("/api/state")["videos"][0]["id"]
clip = ok(f"/api/video/{vid}/moment", {"t": 10, "kind": "goal"})["id"]
ok(f"/api/moment/{clip}", {"start": 5, "stop": 15}, "PATCH")
song = ok("/api/edit/audio", {"path": str(cup / "song.wav")})["id"]
edited = lambda: max((cup / "highlights").glob("edit*.mp4"), key=lambda p: p.stat().st_mtime_ns)

# Test 26: the text of a clip shows for its first 3 seconds, in the reel only, and never in the slow replay
def white(sec):
    cap = cv2.VideoCapture(str(edited()))
    cap.set(cv2.CAP_PROP_POS_MSEC, sec * 1000)
    return cap.read()[1][900:1000, 100:300].min() > 200
def painted(w, h):
    pic = np.zeros((h, w, 4), np.uint8)
    pic[880:1020, 80:320] = 255
    return base64.b64encode(cv2.imencode(".png", pic)[1].tobytes()).decode()
ok("/api/edit", {"text": {str(clip): " Cup final "}, "slow": [clip]})
assert ok("/api/edit")["clips"][0]["text"] == "Cup final"
assert call("/api/edit", {"text": {str(clip): "x" * 81}})[0] == 400
assert call("/api/export", {"edit": True, "texts": {str(clip): painted(640, 360)}})[0] == 400
export(edit=True, texts={str(clip): painted(1920, 1080)})
assert [white(x) for x in (1, 2, 4, 9, 11, 13)] == [True, True, False, False, False, False]
assert abs(az.probe(edited())["duration"] - 30) < 0.1

# Test 27: a sound taken out of the reel comes back with undo, and its number is never given to another sound
was = ok("/api/edit")["audio"]
ok("/api/edit", {"audio": []})
other = ok("/api/edit/audio", {"path": str(cup / "song.wav")})["id"]
assert other != song
ok("/api/edit", {"audio": was})
assert [a["id"] for a in ok("/api/edit")["audio"]] == [song]

# Test 28: music goes down under the loud part of a match and stays where it is under the quiet part
def music(sec):
    """Level of the 440 Hz tone in one second of the reel, in dB."""
    raw = subprocess.run([az.FFMPEG, "-loglevel", "error", "-ss", str(sec), "-t", "1", "-i", str(edited()), "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.int16)[:8000] / 32768
    return 20 * np.log10(abs((x * np.hanning(len(x)) * np.exp(-2j * np.pi * 440 * np.arange(len(x)) / 8000)).sum()) / len(x) * 4)
ok("/api/edit", {"slow": [], "audio": [{**was[0], "at": 0, "skip": 0, "len": None, "vol": 0.3, "fade": False}]})
export(edit=True)
flat = music(2), music(8)
ok("/api/edit", {"duck": True})
export(edit=True)
low = music(2), music(8)
assert abs(flat[0] - flat[1]) < 1 and abs(low[0] - flat[0]) < 1 and 2.5 < flat[1] - low[1] < 5, (flat, low)     # -20 dB is 4 over the limit

# Test 29: the timeline file has every cut and sound at its place, in frames, and points to the original files
png = base64.b64encode(cv2.imencode(".png", np.zeros((1080, 1920, 4), np.uint8))[1].tobytes()).decode()
ok(f"/api/moment/{clip}", {"draw": {"t": 8, "hold": 2, "shapes": [{"k": "arrow", "c": "red", "p": [[.1, .1], [.5, .5]]}], "png": png}}, "PATCH")
ok("/api/edit", {"slow": [clip]})
export(edit=True, timeline=True)
assert gc.export["message"].endswith(".xml")
seq = ET.parse(edited().with_suffix(".xml")).getroot().find("sequence")
def items(kind, name):
    return [tuple(int(i.find(k).text) for k in ("start", "end", "in", "out")) for i in seq.find(f"media/{kind}").iter("clipitem") if i.find("name").text == name]
# 5 to 8 s of the match, 2 s of drawing from the reel, 8 to 15 s of the match, then the slow replay from the reel. The match has 25 frames a second.
assert items("video", "final.mp4") == [(0, 90, 125, 200), (150, 360, 200, 375)]
assert items("video", edited().name) == [(90, 150, 90, 150), (360, 960, 360, 960)]
assert items("audio", "final.mp4") == items("video", "final.mp4") * 2
assert items("audio", "song.wav") == [(0, 900, 0, 900)] * 2
assert seq.find(".//pathurl").text.endswith("/cup%202025/final.mp4") and int(seq.find("duration").text) == 960

# Test 30: a project follows its folder to a new name, with its reel, its lengths and the music beside the videos
ok("/api/lengths", {"goal": 7})
before = ok("/api/edit"), ok("/api/report"), ok("/api/state")["lengths"]
moved = TMP / "cup 2026"
wait("folder free", lambda: not cup.exists() or cup.rename(moved), 20)
ok("/api/folder", {"folder": str(moved)})
assert (ok("/api/edit"), ok("/api/report"), ok("/api/state")["lengths"]) == before and not before[0]["audio"][0]["missing"]
assert str(cup) not in [f["folder"] for f in ok("/api/folders")]
ok("/api/folder", {"folder": str(folder)})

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
assert call("/api/quit", method="POST", headers={})[0] == 403 and p.poll() is None     # another site cannot close it
ok("/api/quit", {})
assert p.wait(10) == 0

srv.should_exit = True
print("PASS")
