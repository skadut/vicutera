"""Vicutera: private, local football highlight cutter. Listens on 127.0.0.1 only."""
import base64
import json
import math
import os
import queue
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import traceback
import webbrowser
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import analyze as az

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("VICUTERA_DATA", ROOT / "data"))   # tests point this at a temp folder
DATA.mkdir(exist_ok=True)
if (DATA / "goalcut.db").exists() and not (DATA / "vicutera.db").exists():
    (DATA / "goalcut.db").rename(DATA / "vicutera.db")    # the app was called GoalCut before; keep the tags
PORT = 8000
EXT = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".mts", ".m2ts", ".ts", ".webm", ".wmv", ".3gp"}
SOUNDS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac"}      # what browsers can play
KINDS = {"goal", "shot", "save", "moment"}
DEFAULT_LENGTHS = {"goal": 5, "shot": 8, "save": 3, "moment": 4}   # seconds
SHAPES, INKS = {"arrow", "circle", "pen"}, {"white", "yellow", "red"}      # what can be drawn on a frozen picture
FADE = 2                                                          # seconds a sound takes to fade out
BEFORE = 0.6                                                      # 60% of a clip is before the tag
LEN_ERR = "A clip must be between half a second and 20 seconds long"
TRIM_ERR = "A clip must be at least half a second long"
jobs, export = queue.Queue(), {"state": "idle", "done": 0, "total": 0, "message": "", "folder": ""}
progress = {}
export_lock, preview_lock = threading.Lock(), threading.Lock()


@contextmanager
def db():
    c = sqlite3.connect(DATA / "vicutera.db", timeout=20)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            yield c
    finally:
        c.close()


def reset_interrupted():
    """Detection cut short by closing Vicutera goes back to "Not checked yet"."""
    with db() as c:
        c.execute("UPDATE video SET status='new' WHERE status IN ('queued','working')")


def drop_preview(vid):
    # SQLite reuses ids, so a leftover preview would play for the wrong video.
    for f in (DATA / f"preview-{vid}.mp4", DATA / f"sound-{vid}.m4a"):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass    # still open in the player; the next video to get this id clears it


def get_setting(c, k, default=None):
    r = c.execute("SELECT v FROM setting WHERE k=?", (k,)).fetchone()
    return json.loads(r["v"]) if r else default


def set_setting(c, k, v):
    c.execute("INSERT INTO setting VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))


with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS video(id INTEGER PRIMARY KEY, path TEXT UNIQUE, folder TEXT, name TEXT,
      status TEXT DEFAULT 'new', error TEXT DEFAULT '', duration REAL DEFAULT 0, curve TEXT DEFAULT '[]',
      zones TEXT, reviewed INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS moment(id INTEGER PRIMARY KEY, video_id INTEGER REFERENCES video(id) ON DELETE CASCADE,
      t REAL, start REAL, stop REAL, kind TEXT, source TEXT, status TEXT, score REAL, feats TEXT, len REAL);
    CREATE TABLE IF NOT EXISTS setting(k TEXT PRIMARY KEY, v TEXT);
    """)
    c.execute("UPDATE moment SET kind='moment' WHERE kind='skill'")
    c.execute("UPDATE video SET error='The sound looks like music, so goals cannot be heard.' WHERE error LIKE 'The sound looks like music%'")
    if "len" not in [r["name"] for r in c.execute("PRAGMA table_info(moment)")]:
        c.execute("ALTER TABLE moment ADD COLUMN len REAL")
        # Moments still on the old automatic edges were never trimmed: they get no edges, so the length rules place them.
        pad = get_setting(c, "pad", {"before": 8, "after": 4})
        for m in c.execute("SELECT m.id,m.t,m.start,m.stop,v.duration FROM moment m JOIN video v ON v.id=m.video_id").fetchall():
            t, a = m["t"], pad["after"]
            if abs(m["start"] - max(0, t - pad["before"])) <= 0.05 and \
                    min(abs(m["stop"] - (t + a)), abs(m["stop"] - min(m["duration"], t + a))) <= 0.05:
                c.execute("UPDATE moment SET start=NULL,stop=NULL WHERE id=?", (m["id"],))
        c.execute("DELETE FROM setting WHERE k='pad'")
    if "note" not in [r["name"] for r in c.execute("PRAGMA table_info(moment)")]:
        c.execute("ALTER TABLE moment ADD COLUMN note TEXT NOT NULL DEFAULT ''")
    if "draw" not in [r["name"] for r in c.execute("PRAGMA table_info(moment)")]:
        c.execute("ALTER TABLE moment ADD COLUMN draw TEXT NOT NULL DEFAULT ''")   # JSON: t, hold, shapes
        c.execute("ALTER TABLE moment ADD COLUMN png BLOB")                        # the same drawing as the page painted it


def zones_for(c, v):
    return json.loads(v["zones"]) if v["zones"] else get_setting(c, "zones:" + v["folder"], [])


def lengths(c):
    return {**DEFAULT_LENGTHS, **get_setting(c, "lengths", {})}


def clip_span(m, lengths, duration):
    """Start and stop of a clip. A hand trim wins; otherwise the clip is placed around the tag."""
    if m.get("start") is not None:
        return m["start"], m["stop"]
    n = min(duration, m.get("len") or lengths[m["kind"]])
    start = max(0, min(duration - n, m["t"] - n * BEFORE))
    return start, start + n


def held(d, x):
    """A time in the recording, on the clock that also counts the seconds the picture stands still for drawing `d`."""
    return x + d["hold"] if d and x > d["t"] else x


def unheld(d, x):
    """The opposite of `held`."""
    return x if not d or x <= d["t"] else max(d["t"], x - d["hold"])


def freeze(r):
    """The drawing of a clip, when its frame is inside the clip."""
    return r["draw"] if r["draw"] and r["start"] <= r["draw"]["t"] < r["stop"] else None


def num(v):
    """The value as a float when it is a finite JSON number, else None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def video_or_404(c, vid):
    v = c.execute("SELECT * FROM video WHERE id=?", (vid,)).fetchone()
    if not v:
        raise HTTPException(404, "That video is no longer in the list")
    return v


def new_moment_id(c):
    """SQLite hands a deleted id out again, and an edited reel may still name the old moment. So ids only count up."""
    used = [c.execute("SELECT MAX(id) FROM moment").fetchone()[0] or 0]
    for r in c.execute("SELECT v FROM setting WHERE k LIKE 'edit:%'"):
        e = json.loads(r["v"])
        used += e.get("order", []) + e.get("hidden", []) + e.get("muted", []) + [a["clip"] for a in e.get("audio", []) if "clip" in a]
    return max(used) + 1


def learned(c):
    rows = c.execute("SELECT feats,status FROM moment WHERE source='auto' AND status IN('kept','rejected')").fetchall()
    return az.fit_weights([(json.loads(r["feats"]), int(r["status"] == "kept")) for r in rows])


def worker():
    while True:
        vid = jobs.get()
        try:
            with db() as c:
                v = c.execute("SELECT * FROM video WHERE id=?", (vid,)).fetchone()
                if not v or v["status"] != "queued":
                    continue
                c.execute("UPDATE video SET status='working',error='' WHERE id=?", (vid,))
                zones, weights = zones_for(c, v), learned(c)
            res = az.analyze(v["path"], zones, weights, lambda s, f: progress.__setitem__(vid, [s, round(f, 2)]))
            with db() as c:
                c.execute("DELETE FROM moment WHERE video_id=? AND source='auto' AND status='new' AND note='' AND draw=''", (vid,))
                old = [r["t"] for r in c.execute("SELECT t FROM moment WHERE video_id=?", (vid,))]
                for m in res["moments"]:
                    if any(abs(m["t"] - o) < 6 for o in old):
                        continue
                    c.execute("INSERT INTO moment(id,video_id,t,kind,source,status,score,feats)"
                              " VALUES(?,?,?,'moment','auto','new',?,?)", (new_moment_id(c), vid, m["t"], m["score"], json.dumps(m["feats"])))
                c.execute("UPDATE video SET status='ready',duration=?,curve=? WHERE id=?",
                          (res["duration"], json.dumps(res["curve"]), vid))
        except Exception as e:
            traceback.print_exc()
            with db() as c:
                c.execute("UPDATE video SET status='failed',error=? WHERE id=?", (str(e)[:300], vid))
        finally:
            progress.pop(vid, None)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def same_origin(req: Request, call_next):
    # Other websites open in your browser must not be able to drive this app.
    origin = req.headers.get("origin")
    if origin and origin not in (f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"):
        return JSONResponse({"detail": "Blocked: request came from another site"}, 403)
    # Image and video tags on other sites send no Origin header, but browsers label them here.
    if req.url.path.startswith("/api/") and req.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return JSONResponse({"detail": "Blocked: request came from another site"}, 403)
    if req.method != "GET" and req.headers.get("x-vicutera") != "1":
        return JSONResponse({"detail": "This page and the running app are different versions. Close the black window, run start.bat, then reload this page."}, 403)
    return await call_next(req)


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/state")
def state():
    with db() as c:
        folder = get_setting(c, "folder", "")
        rows = c.execute("""SELECT v.id,v.name,v.status,v.error,v.duration,v.reviewed,
            SUM(m.status='new') fresh, SUM(m.status='kept') kept
            FROM video v LEFT JOIN moment m ON m.video_id=v.id WHERE v.folder=? GROUP BY v.id ORDER BY v.name""",
                         (folder,)).fetchall()
        n = c.execute("SELECT COUNT(*) FROM moment WHERE source='auto' AND status IN('kept','rejected')").fetchone()[0]
        return {"folder": folder, "videos": [{**dict(r), "progress": progress.get(r["id"])} for r in rows],
                "lengths": lengths(c), "export": export, "answers": n, "learning": learned(c) is not None}


def ask_windows(call):
    """Runs one tkinter file dialog in its own process and returns the chosen path, or "" when cancelled."""
    code = ("import tkinter as t;from tkinter import filedialog as f;r=t.Tk();r.withdraw();"
            "r.attributes('-topmost',True);import sys;sys.stdout.reconfigure(encoding='utf-8');"
            f"print(f.{call})")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return ""
    if r.returncode:
        raise HTTPException(500, "The Windows file window could not open.")
    return r.stdout.decode("utf-8").strip()


@app.post("/api/browse")
def browse():
    return {"folder": ask_windows("askdirectory(title='Choose your video folder')")}


@app.get("/api/folders")
def folders():
    """Every folder opened so far, newest first. A folder is a project: its tags stay in the database."""
    with db() as c:
        return [dict(r) for r in c.execute("""SELECT v.folder, COUNT(DISTINCT v.id) videos,
            COALESCE(SUM(m.status='new'),0) fresh, COALESCE(SUM(m.status='kept'),0) kept
            FROM video v LEFT JOIN moment m ON m.video_id=v.id GROUP BY v.folder ORDER BY MAX(v.id) DESC""")]


@app.post("/api/folder")
def set_folder(b: dict = Body(...)):
    raw = str(b.get("folder", "")).strip().strip('"')
    p = Path(raw)
    if not raw or not p.is_dir():
        raise HTTPException(400, "That folder does not exist. Check the path and try again.")
    p = p.resolve()
    files = [f for f in sorted(p.iterdir()) if f.is_file() and f.suffix.lower() in EXT]
    if not files:
        raise HTTPException(400, "No video files in that folder. Pick the folder that holds the videos directly.")
    with db() as c:
        set_setting(c, "folder", str(p))
        for f in files:
            cur = c.execute("INSERT OR IGNORE INTO video(path,folder,name) VALUES(?,?,?)", (str(f), str(p), f.name))
            if cur.rowcount:
                drop_preview(cur.lastrowid)
        for v in c.execute("SELECT id,path FROM video WHERE folder=?", (str(p),)).fetchall():
            if not Path(v["path"]).exists():
                c.execute("DELETE FROM video WHERE id=?", (v["id"],))
                drop_preview(v["id"])
    return {"count": len(files)}


@app.get("/api/video/{vid}")
def video(vid: int):
    with db() as c:
        v = video_or_404(c, vid)
        ms = c.execute("SELECT id,t,start,stop,len,kind,source,status,score,feats,note,draw FROM moment WHERE video_id=? ORDER BY t",
                       (vid,)).fetchall()
        return {"id": vid, "name": v["name"], "status": v["status"], "duration": v["duration"],
                "curve": json.loads(v["curve"]), "step": az.STEP, "zones": zones_for(c, v), "own_zones": bool(v["zones"]),
                "moments": [{**dict(m), "feats": json.loads(m["feats"] or "[]"), "draw": json.loads(m["draw"] or "null")} for m in ms]}


@app.get("/api/video/{vid}/file")
def video_file(vid: int, preview: int = 0):
    with db() as c:
        v = video_or_404(c, vid)
    f = DATA / f"preview-{vid}.mp4" if preview else Path(v["path"])
    if not f.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(f)


@app.get("/api/video/{vid}/thumb")
def thumb(vid: int, t: float, big: int = 0):
    """One small frame for the timeline filmstrip, or a bigger one for the report."""
    if not math.isfinite(t) or t < 0:
        raise HTTPException(400, "Bad time")
    with db() as c:
        v = video_or_404(c, vid)
    r = subprocess.run([az.FFMPEG, "-loglevel", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", v["path"], "-map", "0:v:0",
                        "-frames:v", "1", "-vf", f"scale={480 if big else 160}:-2", "-f", "image2", "-c:v", "mjpeg", "pipe:1"], capture_output=True)
    if r.returncode or not r.stdout:
        raise HTTPException(404, "No frame at that time")
    return Response(r.stdout, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/video/{vid}/wave")
def wave(vid: int):
    """The whole soundtrack as one wide picture. The page uses it as a mask, so its colour does not matter."""
    with db() as c:
        v = video_or_404(c, vid)
    r = subprocess.run([az.FFMPEG, "-loglevel", "error", "-nostdin", "-i", v["path"], "-filter_complex",
                        "[0:a:0]aresample=8000,aformat=channel_layouts=mono,showwavespic=s=16000x200:colors=white:scale=lin:filter=peak",
                        "-frames:v", "1", "-f", "image2", "-c:v", "png", "pipe:1"], capture_output=True)
    if r.returncode or not r.stdout:
        raise HTTPException(404, "There is no sound in this file")
    pic = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_UNCHANGED)
    loud = np.flatnonzero(pic[:, :, 3].any(axis=1))    # cut to the loudest point, so quiet recordings fill the lane too
    if len(loud):
        pic = pic[loud[0]:loud[-1] + 1]
    return Response(cv2.imencode(".png", pic)[1].tobytes(), media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/video/{vid}/preview")
def make_preview(vid: int):
    """Some recordings (HEVC, AVI, MTS) do not play in browsers. Analysis and export use the original."""
    with db() as c:
        v = video_or_404(c, vid)
    out, tmp = DATA / f"preview-{vid}.mp4", DATA / f"preview-{vid}.part.mp4"
    with preview_lock:
        if not out.exists():
            r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-i", v["path"], "-map", "0:v:0",
                                "-map", "0:a:0?", "-vf", "scale=-2:540", "-c:v", "libx264", "-preset", "ultrafast",
                                "-crf", "27", "-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac", "-movflags",
                                "+faststart", str(tmp)], capture_output=True)
            if r.returncode:
                raise HTTPException(500, "This video could not be converted for playback")
            tmp.replace(out)
    return {"ok": True}


@app.post("/api/analyze")
def start_analysis(b: dict = Body(...)):
    queued = []
    with db() as c:
        for vid in b.get("ids", []):
            cur = c.execute("UPDATE video SET status='queued',error='' WHERE id=? AND status NOT IN('queued','working')",
                            (int(vid),))
            if cur.rowcount:
                queued.append(int(vid))
    for vid in queued:      # only after the commit, or the worker may not see them as queued yet
        jobs.put(vid)
    return {"queued": len(queued)}


@app.post("/api/video/{vid}/zones")
def save_zones(vid: int, b: dict = Body(...)):
    zones = [{k: min(1.0, max(0.0, float(z[k]))) for k in "xywh"} for z in b["zones"][:2]]
    with db() as c:
        v = video_or_404(c, vid)
        if b.get("scope") == "video":
            c.execute("UPDATE video SET zones=? WHERE id=?", (json.dumps(zones), vid))
        else:
            set_setting(c, "zones:" + v["folder"], zones)
            c.execute("UPDATE video SET zones=NULL WHERE id=?", (vid,))
    return {"ok": True}


@app.post("/api/video/{vid}/reviewed")
def reviewed(vid: int, b: dict = Body(...)):
    with db() as c:
        c.execute("UPDATE video SET reviewed=? WHERE id=?", (int(bool(b["value"])), vid))
    return {"ok": True}


@app.post("/api/video/{vid}/moment")
def add_moment(vid: int, b: dict = Body(...)):
    if b["kind"] not in KINDS:
        raise HTTPException(400, "Unknown moment type")
    t = num(b["t"])
    if t is None or t < 0:
        raise HTTPException(400, "Bad time")
    with db() as c:
        video_or_404(c, vid)
        cur = c.execute("INSERT INTO moment(id,video_id,t,kind,source,status,score,feats)"
                        " VALUES(?,?,?,?,'manual','kept',1,'[]')", (new_moment_id(c), vid, t, b["kind"]))
        return {"id": cur.lastrowid}


def read_drawing(d):
    """Checks a drawing from the page. Returns it as text for the database, and its picture."""
    if d is None:
        return "", None
    try:
        shapes = [{"k": s["k"], "c": s["c"], "p": [[round(min(1.0, max(0.0, float(v))), 4) for v in (x, y)] for x, y in s["p"]]}
                  for s in d["shapes"]]
        png = base64.b64decode(d["png"], validate=True)
        good = (num(d["t"]) is not None and d["t"] >= 0 and d["hold"] in range(1, 11)
                and 1 <= len(shapes) <= 100 and all(s["k"] in SHAPES and s["c"] in INKS and 2 <= len(s["p"]) <= 5000 for s in shapes)
                and png[:8] == b"\x89PNG\r\n\x1a\n" and png[16:24] == (1920).to_bytes(4, "big") + (1080).to_bytes(4, "big")
                and cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED) is not None)
    except (KeyError, TypeError, ValueError, cv2.error):
        good = False
    if not good:
        raise HTTPException(400, "This drawing could not be read")
    return json.dumps({"t": num(d["t"]), "hold": int(d["hold"]), "shapes": shapes}), png


def retime_sounds(c, m, new):
    """A separated sound counts the freeze of its clip too, so it moves along when the drawing changes."""
    old, new = json.loads(m["draw"] or "null"), json.loads(new or "null")
    folder = c.execute("SELECT folder FROM video WHERE id=?", (m["video_id"],)).fetchone()["folder"]
    edit = get_edit(c, folder)
    for a in edit["audio"]:
        if a.get("clip") == m["id"]:
            end = a["len"] and held(new, unheld(old, a["skip"] + a["len"]))
            a["skip"] = held(new, unheld(old, a["skip"]))
            a["len"] = end and end - a["skip"]
    if edit["audio"]:
        set_setting(c, "edit:" + folder, edit)


@app.patch("/api/moment/{mid}")
def edit_moment(mid: int, b: dict = Body(...)):
    with db() as c:
        m = c.execute("SELECT * FROM moment WHERE id=?", (mid,)).fetchone()
        if not m:
            raise HTTPException(404, "That moment was removed")
        kind, status = b.get("kind", m["kind"]), b.get("status", m["status"])
        if kind not in KINDS or status not in ("new", "kept", "rejected"):
            raise HTTPException(400, "Unknown moment type or status")
        note = b.get("note", m["note"])
        if not isinstance(note, str) or len(note) > 500:
            raise HTTPException(400, "A note can be up to 500 characters")
        if ("start" in b) != ("stop" in b) or ("len" in b and "start" in b):
            raise HTTPException(400, "Send start and stop together, or a length alone")
        if "len" in b:      # null is Reset: back to the type's length around the tag
            n = num(b["len"])
            if b["len"] is not None and (n is None or not 0.5 <= n <= 20):
                raise HTTPException(400, LEN_ERR)
            span = {"start": None, "stop": None, "len": n}
        elif "start" in b:
            s, e = num(b["start"]), num(b["stop"])
            if s is None or e is None or s < 0 or e - s < 0.49:    # the UI rounds to 0.01
                raise HTTPException(400, TRIM_ERR)
            span = {"start": s, "stop": e, "len": None}
        else:
            span = {"start": m["start"], "stop": m["stop"], "len": m["len"]}
        draw, png = read_drawing(b["draw"]) if "draw" in b else (m["draw"], m["png"])
        if draw != m["draw"]:
            retime_sounds(c, m, draw)
        c.execute("UPDATE moment SET kind=:kind,status=:status,start=:start,stop=:stop,len=:len,note=:note,draw=:draw,png=:png WHERE id=:id",
                  {**span, "note": note.strip(), "draw": draw, "png": png, "kind": kind, "status": status, "id": mid})
    return {"ok": True}


@app.delete("/api/moment/{mid}")
def delete_moment(mid: int):
    with db() as c:
        c.execute("DELETE FROM moment WHERE id=? AND source='manual'", (mid,))
    return {"ok": True}


@app.post("/api/lengths")
def save_lengths(b: dict = Body(...)):
    if set(b) - set(DEFAULT_LENGTHS):
        raise HTTPException(400, "Unknown moment type")
    if any(num(v) is None for v in b.values()):
        raise HTTPException(400, "A length must be a number")
    with db() as c:
        merged = {**lengths(c), **{k: round(min(20, max(1, num(v)))) for k, v in b.items()}}
        set_setting(c, "lengths", merged)
    return merged


def pause_sound(d, start, n, k=""):
    """Filter that keeps sound silent while the picture stands still. `start` and `n` count the freeze; `k` keeps labels apart."""
    if not d:
        return ""
    at, h = max(0, d["t"] - start), min(start + n, d["t"] + d["hold"]) - max(start, d["t"])
    if h <= 0 or at >= n:
        return ""
    if at < 0.01:
        return f",adelay={h * 1000:.0f}:all=1"
    return (f",asplit[x{k}][y{k}];[x{k}]atrim=end={at:.3f}[p{k}];[y{k}]atrim=start={at:.3f},asetpts=PTS-STARTPTS,"
            f"adelay={h * 1000:.0f}:all=1[q{k}];[p{k}][q{k}]concat=n=2:v=0:a=1")


def cut(r, out, has_audio, stamp=False):
    # Re-encoded, so cuts are frame-accurate and clips from different videos can be joined.
    start, stop, d = r["start"], r["stop"], freeze(r)
    a = [az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{stop - start:.3f}", "-i", r["path"]]
    if not has_audio:
        a += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    v = ("[0:v:0]scale=trunc(iw*sar/2)*2:ih,setsar=1,"     # non-square pixels, common on older camcorders
         "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
         "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30")
    if stamp:       # before the freeze, so the time stands still with the picture
        v += (f",drawtext=fontfile=arialbd.ttf:fontsize=44:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=14:x=48:y=h-th-48"
              f":text='%{{eif\\:(t+{start:.3f})/60\\:d}}\\:%{{eif\\:mod(t+{start:.3f},60)\\:d\\:2}}'")
    sound = "0:a:0" if has_audio else "1:a:0"
    if d:
        n, h = min(round((d["t"] - start) * 30), int((stop - start) * 30) - 1), d["hold"] * 30
        png = out.with_suffix(".png")
        png.write_bytes(r["png"])
        a += ["-i", str(png)]
        v += f",loop=loop={h}:size=1:start={n},setpts=N/30/TB[f];[f][{1 if has_audio else 2}:v]overlay=enable='between(n,{n},{n + h})'"
        if has_audio:
            v, sound = (f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo{pause_sound(d, start, math.inf)},apad[a];" + v), "[a]"
    a += ["-filter_complex", v + "[v]", "-map", "[v]", "-map", sound, "-shortest",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-video_track_timescale", "30000",
          "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    # Run from the Windows font folder: a font path holds a colon, which FFmpeg filters would need escaped twice.
    r2 = subprocess.run(a, capture_output=True, cwd=Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" if stamp else None)
    if r2.returncode:
        raise RuntimeError(f"Cutting failed for {Path(r['path']).name}: " + r2.stderr.decode("utf-8", "replace")[-200:])


def cut_fast(src, start, stop, out):
    # Stream copy: no quality loss, but the cut starts at the keyframe before `start`. -ss must stay before -i.
    r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", src,
                        "-t", f"{stop - start:.3f}", "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                        "-avoid_negative_ts", "make_zero", str(out)], capture_output=True)
    if r.returncode:
        raise RuntimeError(f"Fast cutting failed for {Path(src).name}. Try exact cuts: "
                           + r.stderr.decode("utf-8", "replace")[-200:])


def clip_name(r, ext, used):
    """Same moment, same name on every export; two clips in one export never share a name."""
    stem = re.sub(r"[^\w .-]", "_", r["stem"])[:80]
    base = f"{stem}_{int(r['t']) // 60:02d}m{int(r['t']) % 60:02d}s_{r['kind']}"
    name, n = base + ext, 2
    while name.lower() in used:
        name, n = f"{base} ({n}){ext}", n + 1
    used.add(name.lower())
    return name


def join_key(path, part):
    """Two parts can be joined without re-encoding only when their keys are equal. None: not joinable."""
    info = subprocess.run([az.FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True).stderr.decode("utf-8", "replace")
    streams = [re.sub(r"\d+ kb/s|\(default\)|Stream #\S+", "", s) for s in re.findall(r"Stream #.*(?:Video|Audio):.*|rotation of.*", info)]
    data = part.read_bytes()
    i = max(data.rfind(b"avcC"), data.rfind(b"hvcC"))      # decoder setup, near the end of an MP4
    if i < 4:
        return None
    return tuple(streams), data[i:i - 4 + int.from_bytes(data[i - 4:i], "big")]


def placed_sounds(edit, rows):
    """The sounds of the Edit tab with their place in the reel. A clip's own sound is placed from its clip: in step with
    the picture, plus `shift`. Same rule as `spot` in static/index.html."""
    begin, t = {}, 0
    for r in rows:
        begin[r["id"]], t = (t, r), t + held(freeze(r), r["stop"]) - r["start"]
    for a in edit["audio"]:
        if "clip" in a:
            if a["clip"] not in begin:
                continue
            t0, r = begin[a["clip"]]
            at = t0 + a["skip"] - held(r["draw"], r["start"]) + a["shift"]
            early = max(0, -at)         # starts before the reel does: that part is not heard
            a = {**a, "at": at + early, "skip": a["skip"] + early, "path": r["path"], "draw": r["draw"], "dur": held(r["draw"], r["duration"]),
                 "len": a["len"] and a["len"] - early}
        yield {**a, "n": min(math.inf if a["len"] is None else a["len"], a["dur"] - a["skip"], t - a["at"])}


def mix_sounds(reel, out, edit, rows):
    """Adds the sounds of the Edit tab to a finished reel. The picture is copied, not encoded again."""
    args, chains = ["-i", str(reel)], [f"[0:a]volume={edit['game']}[s0]"]
    for a in placed_sounds(edit, rows):
        n, skip, pause = a["n"], a["skip"], ""
        if n < 0.05:
            continue
        if not Path(a["path"]).exists():
            raise RuntimeError(f"Sound file not found: {Path(a['path']).name}. Put it back or remove it in Edit.")
        k = len(chains)
        if "clip" in a:     # a match video is long, so jump there instead of decoding up to it
            pause = pause_sound(a["draw"], skip, n, k)
            args, skip = args + ["-ss", f"{unheld(a['draw'], skip):.3f}", "-t", f"{n:.3f}"], 0
        args += ["-i", a["path"]]
        fade = min(FADE, n / 2)
        chains.append(f"[{k}:a:0]aresample=48000,aformat=channel_layouts=stereo{pause},"
                      f"atrim={skip:.3f}:{skip + n:.3f},asetpts=PTS-STARTPTS,volume={a['vol']}"
                      + (f",afade=t=out:st={n - fade:.3f}:d={fade:.3f}" if a["fade"] else "")
                      + f",adelay={round(a['at'] * 1000)}:all=1[s{k}]")
    chains.append("".join(f"[s{k}]" for k in range(len(chains)))
                  + f"amix=inputs={len(chains)}:duration=first:normalize=0,alimiter=limit=0.97:level=disabled[out]")
    r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", *args, "-filter_complex", ";".join(chains),
                        "-map", "0:v", "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                        "-movflags", "+faststart", str(out)], capture_output=True)
    if r.returncode:
        raise RuntimeError("Adding the sound failed: " + r.stderr.decode("utf-8", "replace")[-200:])


def run_export(rows, folder, clips, reel, fast=False, edit=None, stamp=False):
    tmp = Path(tempfile.mkdtemp(prefix="vicutera-"))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        audio, parts, used, note = {}, [], set(), ""

        def exact(i, r):
            if r["path"] not in audio:
                audio[r["path"]] = az.probe(r["path"])["audio"]
            cut(r, tmp / f"{i:04d}.mp4", audio[r["path"]] and not r.get("muted"), stamp)
            return tmp / f"{i:04d}.mp4"

        for i, r in enumerate(rows):
            if fast and freeze(r):      # a drawing changes the picture, so this one has to be encoded
                part, note = exact(i, r), ". Clips with a drawing were made in 1080p"
            elif fast:
                part = tmp / f"fast{i:04d}{Path(r['path']).suffix.lower()}"
                cut_fast(r["path"], r["start"], r["stop"], part)
            else:
                part = exact(i, r)
            parts.append(part)
            if clips:
                shutil.copyfile(part, folder / clip_name(r, part.suffix, used))
            export["done"] = i + 1
        if reel and fast:
            keys = {join_key(r["path"], p) for r, p in zip(rows, parts)}
            if len(keys) > 1 or None in keys:
                note, parts = ". These clips have different formats, so the reel was made in 1080p", []
                for i, r in enumerate(rows):
                    export["done"] = i
                    parts.append(exact(i, r))
        if reel:
            lst = tmp / "list.txt"
            lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
            n, name = 1, "edit" if edit else "reel"
            while (folder / f"{name}_{n:03d}.mp4").exists():
                n += 1
            out = folder / f"{name}_{n:03d}.mp4"
            joined = tmp / "joined.mp4" if edit else out
            r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
                                "-c", "copy", "-movflags", "+faststart", str(joined)], capture_output=True)
            if r.returncode:
                raise RuntimeError("Joining the clips failed")
            if edit:
                mix_sounds(joined, out, edit, rows)
                note = f" as {out.name}"
        export.update(state="done", message=f"{len(rows)} clip{'s' if len(rows) != 1 else ''} exported{note}")
    except Exception as e:
        traceback.print_exc()
        export.update(state="failed", message=str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def kept_clips(c, folder, kinds=KINDS, video_id=None):
    """Kept moments of a folder with the same start and stop as the timeline, in match order."""
    q = ("SELECT m.*,v.path,v.name,v.duration FROM moment m JOIN video v ON v.id=m.video_id WHERE m.status='kept' AND v.folder=?"
         f" AND m.kind IN({','.join('?' * len(kinds))})")
    args = [folder, *kinds]
    if video_id:
        q += " AND v.id=?"
        args.append(int(video_id))
    rows, L, dur = [dict(r) for r in c.execute(q, args)], lengths(c), {}
    for r in rows:      # a video with no stored duration is probed once
        if r["path"] not in dur:
            dur[r["path"]] = r["duration"] or az.probe(r["path"])["duration"]
        r["duration"], r["draw"] = dur[r["path"]], json.loads(r["draw"] or "null")
        r["start"], r["stop"] = clip_span(r, L, r["duration"])
    return sorted(rows, key=lambda r: (r["name"], r["start"]))


def get_edit(c, folder):
    return {"order": [], "hidden": [], "muted": [], "game": 1, "audio": [], **get_setting(c, "edit:" + folder, {})}


def edit_clips(c, folder, edit):
    """Kept clips in the order chosen in Edit. Ones kept since then come last."""
    place = {mid: i for i, mid in enumerate(edit["order"])}
    return sorted(kept_clips(c, folder), key=lambda r: place.get(r["id"], math.inf))


@app.get("/api/edit")
def edit_state():
    with db() as c:
        folder = get_setting(c, "folder", "")
        edit = get_edit(c, folder)
        rows = edit_clips(c, folder, edit)
    by_id = {r["id"]: r for r in rows}
    audio = []
    for a in edit["audio"]:
        r = by_id.get(a.get("clip"))
        if "clip" in a and not r:       # its moment is no longer kept; it returns with it
            continue
        path = Path(r["path"] if r else a["path"])
        audio.append({**{k: v for k, v in a.items() if k != "path"}, "name": path.name, "missing": not path.exists(),
                      **({"dur": held(r["draw"], r["duration"])} if r else {})})
    return {"game": edit["game"], "audio": audio,
            "clips": [{**{k: r[k] for k in ("id", "video_id", "name", "kind", "t", "start", "stop", "duration", "note", "draw")},
                       "hidden": r["id"] in edit["hidden"], "muted": r["id"] in edit["muted"]} for r in rows]}


@app.post("/api/edit")
def save_edit(b: dict = Body(...)):
    def within(v, lo, hi):
        if num(v) is None or not lo <= v <= hi:
            raise HTTPException(400, "Bad edit value")
        return num(v)

    with db() as c:
        folder = get_setting(c, "folder", "")
        edit = get_edit(c, folder)
        for k in ("order", "hidden", "muted"):
            if k in b:
                edit[k] = [int(i) for i in b[k]]
        if "game" in b:
            edit["game"] = within(b["game"], 0, 1)
        if "audio" in b:        # paths are never taken from the page; a sound left out is removed
            known, kept = {a["id"]: a for a in edit["audio"]}, {r["id"] for r in kept_clips(c, folder)}
            away = [a for a in edit["audio"] if "clip" in a and a["clip"] not in kept]     # not on the page, so not left out
            edit["audio"] = [{**known[a["id"]], "skip": within(a["skip"], 0, known[a["id"]].get("dur", 86400)),
                              "len": None if a["len"] is None else within(a["len"], 0.05, 86400),
                              "vol": within(a["vol"], 0, 1), "fade": bool(a["fade"]),
                              **({"shift": within(a["shift"], -86400, 86400)} if "clip" in known[a["id"]]
                                 else {"at": within(a["at"], 0, 86400)})}
                             for a in b["audio"] if a["id"] in known] + away
        set_setting(c, "edit:" + folder, edit)
    return {"ok": True}


@app.post("/api/edit/audio")
def add_sound(b: dict = Body(...)):
    if "clip" in b:
        return separate_sound(b["clip"])
    path = b.get("path") or ask_windows("askopenfilename(title='Choose music or a sound',filetypes=[('Sound','"
                                        + " ".join("*" + s for s in sorted(SOUNDS)) + "')])")
    if not path:
        return {"id": None}
    p = Path(str(path).strip().strip('"'))
    if p.suffix.lower() not in SOUNDS or not p.is_file():
        raise HTTPException(400, "Choose an MP3, M4A, AAC, WAV, OGG, OPUS or FLAC file")
    info = az.probe(p)
    if not info["audio"] or info["duration"] <= 0:
        raise HTTPException(400, "That file has no sound in it")
    with db() as c:
        folder = get_setting(c, "folder", "")
        edit = get_edit(c, folder)
        new = max([a["id"] for a in edit["audio"]], default=0) + 1
        edit["audio"].append({"id": new, "path": str(p.resolve()), "dur": info["duration"], "at": 0, "skip": 0,
                              "len": None, "vol": 0.6, "fade": True})
        set_setting(c, "edit:" + folder, edit)
    return {"id": new}


def separate_sound(mid):
    """Turns a clip's own sound into a sound of the Edit tab. The clip itself goes silent."""
    with db() as c:
        folder = get_setting(c, "folder", "")
        r = next((r for r in kept_clips(c, folder) if r["id"] == mid), None)
    if not r:
        raise HTTPException(404, "That clip is no longer in the reel")
    clip_sound(r["video_id"], r["path"])
    with db() as c:
        edit = get_edit(c, folder)
        if mid in edit["muted"]:
            raise HTTPException(400, "The sound of this clip is already separate")
        new = max([a["id"] for a in edit["audio"]], default=0) + 1
        edit["muted"].append(mid)
        edit["audio"].append({"id": new, "clip": mid, "shift": 0, "skip": held(r["draw"], r["start"]),
                              "len": held(r["draw"], r["stop"]) - held(r["draw"], r["start"]),
                              "vol": edit["game"], "fade": False})
        set_setting(c, "edit:" + folder, edit)
    return {"id": new}


def clip_sound(vid, path):
    """The soundtrack of a match as its own small file, for the preview. Export reads the original."""
    out, tmp = DATA / f"sound-{vid}.m4a", DATA / f"sound-{vid}.part.m4a"
    with preview_lock:
        if not out.exists():
            info = subprocess.run([az.FFMPEG, "-hide_banner", "-i", path], capture_output=True).stderr
            r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-i", path, "-map", "0:a:0",
                                "-c:a", "copy" if b"Audio: aac" in info else "aac", "-movflags", "+faststart", str(tmp)],
                               capture_output=True)
            if r.returncode:
                raise HTTPException(400, "This clip has no sound")
            tmp.replace(out)
    return str(out)


def sound_path(aid):
    """The file of a sound, and the drawing whose freeze it counts."""
    with db() as c:
        a = next((a for a in get_edit(c, get_setting(c, "folder", ""))["audio"] if a["id"] == aid), {})
        r = c.execute("SELECT v.id,v.path,m.draw FROM moment m JOIN video v ON v.id=m.video_id WHERE m.id=?", (a.get("clip"),)).fetchone()
    path = r["path"] if r else a.get("path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "Sound file not found")
    return (clip_sound(r["id"], path), json.loads(r["draw"] or "null")) if r else (path, None)


@app.get("/api/edit/audio/{aid}/file")
def sound_file(aid: int):
    return FileResponse(sound_path(aid)[0])


@app.get("/api/edit/audio/{aid}/wave")
def sound_wave(aid: int, t: float, dt: float):
    """The loudness of `dt` seconds from `t`. Always on the same scale, so pictures side by side fit together."""
    if not (math.isfinite(t) and t >= 0 and 0.01 <= dt <= 86400):
        raise HTTPException(400, "Bad time")
    path, d = sound_path(aid)
    r = subprocess.run([az.FFMPEG, "-loglevel", "error", "-nostdin", "-ss", f"{unheld(d, t):.4f}", "-t", f"{dt:.4f}", "-i", path,
                        "-filter_complex", f"[0:a:0]aresample=48000,aformat=channel_layouts=mono{pause_sound(d, t, dt)},atrim=end={dt:.4f},apad=whole_dur={dt:.4f},"
                        "showwavespic=s=1024x80:colors=white:scale=sqrt:filter=peak",
                        "-frames:v", "1", "-f", "image2", "-c:v", "png", "pipe:1"], capture_output=True)
    if r.returncode or not r.stdout:
        raise HTTPException(404, "There is no sound at that time")
    return Response(r.stdout, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/report")
def report():
    """Every kept moment of the folder, and suggestions that have a note or a drawing."""
    with db() as c:
        L, folder = lengths(c), get_setting(c, "folder", "")
        rows = [dict(r) for r in c.execute("""SELECT m.id,m.video_id,v.name,v.duration,m.t,m.start,m.stop,m.len,m.kind,m.status,m.note,m.draw
            FROM moment m JOIN video v ON v.id=m.video_id
            WHERE v.folder=? AND (m.status='kept' OR (m.status='new' AND (m.note<>'' OR m.draw<>''))) ORDER BY v.name,m.t""", (folder,))]
    for r in rows:
        r["start"], r["stop"] = clip_span(r, L, r["duration"] or math.inf)
        r["draw"] = json.loads(r["draw"] or "null")
    return rows


@app.post("/api/export")
def start_export(b: dict = Body(...)):
    kinds = [k for k in b.get("kinds", []) if k in KINDS]
    if not b.get("edit") and (not kinds or not (b.get("clips") or b.get("reel"))):
        raise HTTPException(400, "Choose at least one moment type and one output")
    edit, stamp = None, bool(b.get("stamp"))        # a time stamp has to be encoded, so it rules out `fast`
    with db() as c:
        folder = get_setting(c, "folder", "")
        if b.get("edit"):       # exact cuts only: sounds are placed by time, so every clip must have its exact length
            edit = get_edit(c, folder)
            rows = [r for r in edit_clips(c, folder, edit) if r["id"] not in edit["hidden"]]
            for r in rows:
                r["muted"] = r["id"] in edit["muted"]
            b = {"reel": True}
        else:
            rows = kept_clips(c, folder, kinds, b.get("video_id"))
        stems = [Path(r["name"]).stem.lower() for r in c.execute("SELECT name FROM video WHERE folder=?", (folder,))]
    for r in rows:      # match.mp4 and match.avi must not replace each other's clips
        stem = Path(r["name"]).stem
        r["stem"] = r["name"] if stems.count(stem.lower()) > 1 else stem
    if not rows:
        raise HTTPException(400, "No kept moments match. Keep or tag some first.")
    out = Path(folder) / "highlights"
    with export_lock:
        if export["state"] == "running":
            raise HTTPException(409, "An export is already running")
        export.update(state="running", done=0, total=len(rows), message="", folder=str(out))
    threading.Thread(target=run_export, args=(rows, out, b.get("clips"), b.get("reel"),
                                              bool(b.get("fast")) and not stamp, edit, stamp), daemon=True).start()
    return {"total": len(rows)}


@app.post("/api/quit")
def quit_app():
    # Same as closing the black window: every change is already saved, and unfinished detection is reset at the next start.
    threading.Timer(0.3, os._exit, [0]).start()     # after the answer has been sent
    return {"ok": True}


if __name__ == "__main__":
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            sys.exit(f"Port {PORT} is in use. Vicutera may already be running: http://127.0.0.1:{PORT}")
    reset_interrupted()
    threading.Thread(target=worker, daemon=True).start()
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    print(f"Vicutera is running at http://127.0.0.1:{PORT}  (close this window to stop)")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
