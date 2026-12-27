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
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from html import escape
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
SHAPES, INKS = {"arrow", "circle", "pen", "player"}, {"white", "yellow", "red", "cyan"}      # what can be drawn on a frozen picture
SLOW = 0.5                                                        # speed of a slow replay
FADE = 2                                                          # seconds a sound takes to fade out
MAX_FOLLOW = 20                                                   # seconds marks follow a player, as long as the longest clip
DIP = 0.25                                                        # seconds to fade to black, and again to come back
SAY = 3                                                           # seconds the text of a clip is shown
# Music under a cheer. Measured on 8 matches at LOUD: play is near -25 dB, goals peak at -14 to -17, so the limit of -24 dB leaves
# play alone. FFmpeg reaches its target in a quarter of these times: 0.1 s down, 0.9 s back. Same rule as `duck` in static/index.html.
DUCK = {"threshold": 0.063, "ratio": 20, "attack": 400, "release": 3600, "knee": 1}
LOUD = -20                                                        # LUFS of a whole match; its cheers are then near -14
BEFORE = 0.6                                                      # 60% of a clip is before the tag
LEN_ERR = "A clip must be between half a second and 20 seconds long"
TRIM_ERR = "A clip must be at least half a second long"
GONE = "File not found. Put it back in the folder to use its moments."
jobs, export = queue.Queue(), {"state": "idle", "done": 0, "total": 0, "message": "", "folder": "", "stop": False}
progress = {}
export_lock, preview_lock, sound_lock, follow_lock = (threading.Lock() for _ in range(4))
following = [None]           # how far the search for marked players is, 0 to 1
follow_job = [0]             # a new search ends the one before it, whose drawing was closed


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
    """Detection cut short by closing Vicutera goes back to "Not checked yet". A cut short export leaves its temp folder."""
    with db() as c:
        c.execute("UPDATE video SET status='new' WHERE status IN ('queued','working')")
    for d in Path(tempfile.gettempdir()).glob("vicutera-export-*"):
        shutil.rmtree(d, ignore_errors=True)
    with db() as c:
        ids = {str(r["id"]) for r in c.execute("SELECT id FROM moment WHERE draw LIKE '%player%'")}
    for f in DATA.glob("moving-*"):         # painted for a moment or a drawing that is gone
        if f.name.split("-")[1].split(".")[0] not in ids:
            f.unlink(missing_ok=True)


def moving(d):
    """Seconds that the marks of a drawing move along with their players, after the freeze."""
    return max(len(s.get("path", [0])) - 1 for s in d["shapes"]) / az.TRACK if d else 0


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


with db() as c:
    if "loud" not in [r["name"] for r in c.execute("PRAGMA table_info(video)")]:
        c.execute("ALTER TABLE video ADD COLUMN loud REAL")     # LUFS, measured when first needed
    if "size" not in [r["name"] for r in c.execute("PRAGMA table_info(video)")]:
        c.execute("ALTER TABLE video ADD COLUMN size INTEGER")  # bytes: tells a renamed or replaced file from a new one
        for v in c.execute("SELECT id,path FROM video").fetchall():
            if Path(v["path"]).is_file():
                c.execute("UPDATE video SET size=? WHERE id=?", (Path(v["path"]).stat().st_size, v["id"]))


def zones_for(c, v):
    return json.loads(v["zones"]) if v["zones"] else get_setting(c, "zones:" + v["folder"], [])


def lengths(c, folder):
    """Auto lengths of one project. "lengths" is the value all folders shared before; it is only the starting point."""
    return {**DEFAULT_LENGTHS, **get_setting(c, "lengths", {}), **get_setting(c, "lengths:" + folder, {})}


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
        used += e.get("order", []) + e.get("hidden", []) + e.get("muted", []) + e.get("slow", []) + [int(i) for i in e.get("text", {})]
        used += [a["clip"] for a in e.get("audio", []) + e.get("gone", []) if "clip" in a]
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
                c.execute("UPDATE video SET status='working',error='',loud=NULL WHERE id=?", (vid,))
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
        return JSONResponse({"detail": "This page and the running app are different versions. Close Vicutera, start it again, then reload this page."}, 403)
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
        yes, no = c.execute("SELECT COUNT(CASE status WHEN 'kept' THEN 1 END),COUNT(CASE status WHEN 'rejected' THEN 1 END)"
                            " FROM moment WHERE source='auto'").fetchone()
        return {"folder": folder, "videos": [{**dict(r), "progress": progress.get(r["id"])} for r in rows],
                "lengths": lengths(c, folder), "export": export, "following": following[0], "answers": yes + no, "learning": min(yes, no) >= az.ENOUGH}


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


def move_project(c, new, sizes):
    """A folder never opened before may be a project under a new name or place: its old folder is gone, and at least half of
    its videos are here. Then the whole project moves along."""
    if c.execute("SELECT 1 FROM video WHERE folder=?", (new,)).fetchone():
        return
    for r in c.execute("SELECT folder,json_group_array(size) sizes FROM video GROUP BY folder ORDER BY MAX(id) DESC").fetchall():
        old, had = r["folder"], json.loads(r["sizes"])
        if Path(old).exists() or 2 * sum(x in sizes for x in had) < len(had):
            continue
        c.execute("UPDATE video SET folder=:new, path=:new||substr(path,length(:old)+1) WHERE folder=:old", {"new": new, "old": old})
        for k in ("zones:", "lengths:", "edit:"):
            v = get_setting(c, k + old)
            if v is not None:
                for a in (v["audio"] + v.get("gone", []) if k == "edit:" else []):      # music kept beside the videos
                    if a.get("path", "").startswith(old + os.sep):
                        a["path"] = new + a["path"][len(old):]
                set_setting(c, k + new, v)
                c.execute("DELETE FROM setting WHERE k=?", (k + old,))
        return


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
        sizes = {str(f): f.stat().st_size for f in files}
        move_project(c, str(p), set(sizes.values()))
        rows = c.execute("SELECT * FROM video WHERE folder=?", (str(p),)).fetchall()
        mine = {v["path"]: v["id"] for v in rows if v["path"] in sizes and v["size"] in (None, sizes[v["path"]])}
        away = {v["size"]: v["id"] for v in rows if v["path"] not in mine}
        for path, size in sizes.items():        # the same size under another name: renamed, so its moments go along
            if path not in mine and size in away:
                mine[path] = away.pop(size)
        for v in rows:
            if v["path"] in sizes and v["path"] not in mine:    # another file under the old name: what was measured is no longer true
                c.execute("UPDATE video SET status='new',error='',duration=0,curve='[]',loud=NULL WHERE id=?", (v["id"],))
                drop_preview(v["id"])
                mine[v["path"]] = v["id"]
            c.execute("UPDATE video SET path=path||'?' WHERE id=?", (v["id"],))     # paths are unique, and two files can swap names
        for path, size in sizes.items():
            if path in mine:
                c.execute("UPDATE video SET path=?,name=?,size=? WHERE id=?", (path, Path(path).name, size, mine[path]))
                c.execute("UPDATE video SET error='',status=CASE curve WHEN '[]' THEN 'new' ELSE 'ready' END WHERE id=? AND error=?", (mine[path], GONE))
            else:
                drop_preview(c.execute("INSERT INTO video(path,folder,name,size) VALUES(?,?,?,?)", (path, str(p), Path(path).name, size)).lastrowid)
        for v in rows:
            # Work on a video is never deleted. It waits until the file is back.
            if v["id"] not in mine.values():
                c.execute("UPDATE video SET path=?,status='failed',error=? WHERE id=?",
                          (v["path"] + "?" * (v["path"] in sizes), GONE, v["id"]))      # "?" when another video has that name now
                if c.execute("DELETE FROM video WHERE id=? AND NOT EXISTS(SELECT 1 FROM moment WHERE video_id=video.id"
                             " AND (status<>'new' OR note<>'' OR draw<>''))", (v["id"],)).rowcount:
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
    """One small frame for the timeline filmstrip, or a bigger one for the report and the export window."""
    if not math.isfinite(t) or t < 0:
        raise HTTPException(400, "Bad time")
    with db() as c:
        v = video_or_404(c, vid)
    r = subprocess.run([az.FFMPEG, "-loglevel", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", v["path"], "-map", "0:v:0",
                        "-frames:v", "1", "-vf", f"scale={960 if big else 160}:-2", "-f", "image2", "-c:v", "mjpeg", "pipe:1"], capture_output=True)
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


def read_png(text, w, h):
    """A picture painted by the page. Raises ValueError when it is not a PNG of exactly this size."""
    png = base64.b64decode(text, validate=True)
    if (png[:8] != b"\x89PNG\r\n\x1a\n" or png[16:24] != w.to_bytes(4, "big") + h.to_bytes(4, "big")
            or cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED) is None):
        raise ValueError
    return png


def read_drawing(d):
    """Checks a drawing from the page. Returns it as text for the database, and its picture."""
    if d is None:
        return "", None
    try:
        shapes = [{"k": s["k"], "c": s["c"], "p": [[round(min(1.0, max(0.0, float(v))), 4) for v in (x, y)] for x, y in s["p"]]}
                  for s in d["shapes"]]
        for s, new in zip(d["shapes"], shapes):
            if s["k"] == "player":
                new["name"] = str(s.get("name", "")).strip()[:24]
                new["path"] = [[round(min(2.0, max(-1.0, float(v))), 5) for v in (x, y, h)] for x, y, h in s["path"]]
        png = read_png(d["png"], 1920, 1080)
        follow = num(d.get("follow", 0))
        good = (num(d["t"]) is not None and d["t"] >= 0 and follow is not None and 0 <= follow <= MAX_FOLLOW and d["hold"] in range(0 if all(s["k"] == "player" for s in shapes) else 1, 11)
                and 1 <= len(shapes) <= 100 and all(s["k"] in SHAPES and s["c"] in INKS and (1 <= len(s["path"]) <= MAX_FOLLOW * az.TRACK + 1 if s["k"] == "player" else 2 <= len(s["p"]) <= 5000) for s in shapes))
    except (KeyError, TypeError, ValueError, cv2.error):
        good = False
    if not good:
        raise HTTPException(400, "This drawing could not be read")
    return json.dumps({"t": num(d["t"]), "hold": int(d["hold"]), "link": bool(d.get("link")), "follow": follow, "shapes": shapes}), png


def retime_sounds(c, m, new):
    """A separated sound counts the freeze of its clip too, so it moves along when the drawing changes."""
    old, new = json.loads(m["draw"] or "null"), json.loads(new or "null")
    folder = c.execute("SELECT folder FROM video WHERE id=?", (m["video_id"],)).fetchone()["folder"]
    edit = get_edit(c, folder)
    for a in edit["audio"] + edit["gone"]:
        if a.get("clip") == m["id"]:
            end = a["len"] and held(new, unheld(old, a["skip"] + a["len"]))
            a["skip"] = held(new, unheld(old, a["skip"]))
            a["len"] = end and end - a["skip"]
    if edit["audio"] or edit["gone"]:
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


@app.post("/api/video/{vid}/follow")
def follow_players(vid: int, b: dict = Body(...)):
    """Where the players at `points` are from second `t` on, for `seconds`. 0 seconds only finds who stands there, and without points everyone in the picture."""
    try:
        t, n, points = num(b["t"]), num(b["seconds"]), [(float(x), float(y)) for x, y in b["points"]]
        good = t is not None and t >= 0 and n is not None and 0 <= n <= MAX_FOLLOW and (0 if n == 0 else 1) <= len(points) <= 6 and all(0 <= v <= 1 for p in points for v in p)
    except (KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise HTTPException(400, "These players could not be read")
    with db() as c:
        path = video_or_404(c, vid)["path"]
    if not Path(path).exists():
        raise HTTPException(404, GONE)
    follow_job[0] += 1
    job = follow_job[0]
    def stop(f):
        following[0] = round(f, 2)
        return job != follow_job[0]
    with follow_lock:
        try:
            following[0] = 0
            return {"paths": az.follow(path, t, n, points, stop)}
        finally:
            following[0] = None


@app.post("/api/moment/{mid}/moving")
def save_moving(mid: int, b: bytes = Body(..., media_type="application/octet-stream")):
    """The marks that move with the players, painted by the page: one 1920x1080 PNG per frame, 30 a second, one after another."""
    if b[:8] != b"\x89PNG\r\n\x1a\n" or b[16:24] != (1920).to_bytes(4, "big") + (1080).to_bytes(4, "big") or len(b) > 200_000_000:
        raise HTTPException(400, "This drawing could not be read")
    with db() as c:
        if not c.execute("SELECT 1 FROM moment WHERE id=?", (mid,)).fetchone():
            raise HTTPException(404, "That moment was removed")
    out, tmp = DATA / f"moving-{mid}.mkv", DATA / f"moving-{mid}.part.mkv"
    r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", "30", "-i", "-", "-c", "copy", str(tmp)],
                       input=b, capture_output=True)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, "The drawing could not be saved")
    tmp.replace(out)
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
        folder = get_setting(c, "folder", "")
        merged = {**lengths(c, folder), **{k: round(min(20, max(1, num(v)))) for k, v in b.items()}}
        set_setting(c, "lengths:" + folder, merged)
    return merged


def loudness(path):
    """Loudness of a whole video in LUFS (EBU R128). None when it has no sound or cannot be read."""
    r = subprocess.run([az.FFMPEG, "-hide_banner", "-nostdin", "-vn", "-i", path, "-map", "0:a:0", "-af", "ebur128=framelog=quiet",
                        "-f", "null", "-"], capture_output=True)
    found = re.findall(rb"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(found[-1]) if found else None


def level(rows):
    """Sets `gain` on every clip, so no match is louder than another. One value per match keeps a cheer louder than a pass."""
    with db() as c:
        loud = {r["id"]: r["loud"] for r in c.execute("SELECT id,loud FROM video")}
    new = {r["video_id"]: r["path"] for r in rows if loud.get(r["video_id"]) is None}
    if new:
        with ThreadPoolExecutor(4) as pool:
            loud.update(zip(new, pool.map(loudness, new.values())))
        with db() as c:
            c.executemany("UPDATE video SET loud=? WHERE id=?", [(loud[i], i) for i in new])
    for r in rows:
        x = loud[r["video_id"]]
        r["gain"] = 1 if x is None or x < -60 else round(10 ** (min(20, LOUD - x) / 20), 3)     # below -60 is silence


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


def cut(r, out, has_audio, stamp=False, tall=False):
    # Re-encoded, so cuts are frame-accurate and clips from different videos can be joined.
    start, stop, d, speed = r["start"], r["stop"], freeze(r), r.get("speed", 1)
    a = [az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{stop - start:.3f}", "-i", r["path"]]
    if not has_audio:
        a += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    v = (f"[0:v:0]setpts=PTS/{speed},scale=trunc(iw*sar/2)*2:ih,setsar=1,"     # non-square pixels, common on older camcorders
         "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
         "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30")
    if stamp:       # before the freeze, so the time stands still with the picture
        v += (f",drawtext=fontfile=arialbd.ttf:fontsize={66 if tall else 44}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=14:x=48:y=h-th-48"
              f":text='%{{eif\\:(t*{speed}+{start:.3f})/60\\:d}}\\:%{{eif\\:mod(t*{speed}+{start:.3f},60)\\:d\\:2}}'")
    sound = "1:a:0"
    if moving(d):       # from the frame of the freeze on, so the frozen picture shows the marks at their first place
        a += ["-i", str(DATA / f"moving-{r['id']}.mkv")]
        v += f"[still];[{a.count('-i') - 1}:v]setpts=PTS-STARTPTS+{round((d['t'] - start) * 30)}/30/TB[marks];[still][marks]overlay=eof_action=pass"
    if d and d["hold"]:
        n, h = min(round((d["t"] - start) * 30), int((stop - start) * 30) - 1), d["hold"] * 30
        png = out.with_suffix(".png")
        png.write_bytes(r["png"])
        a += ["-i", str(png)]
        v += f",loop=loop={h}:size=1:start={n},setpts=N/30/TB[f];[f][{a.count('-i') - 1}:v]overlay=enable='between(n,{n},{n + h})'"
    if tall:
        # ponytail: the whole picture over a blurred copy of itself, so no player or goal is cut off. Filling the
        # screen would need a crop that follows the ball.
        v += (",split[w1][w2];[w1]scale=108:192:force_original_aspect_ratio=increase,crop=108:192,gblur=sigma=6,"
              "scale=1080:1920,eq=brightness=-0.12[back];[w2]scale=1080:-2[front];[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1")
    length = (held(d, stop) - start) / speed
    if r.get("text"):       # painted by the page for this shape, so it is as big on a vertical video
        n, png = min(SAY, length), out.with_suffix(".text.png")
        png.write_bytes(r["text"])
        a += ["-loop", "1", "-framerate", "30", "-t", f"{n:.3f}", "-i", str(png)]
        v += (f"[bare];[{a.count('-i') - 1}:v]fade=d={DIP}:alpha=1,fade=t=out:st={n - DIP:.3f}:d={DIP}:alpha=1[text];"
              "[bare][text]overlay=eof_action=pass")
    fades = ""
    if r.get("dip"):        # whether it comes from black, and goes to black
        fades = f",fade=d={DIP}" * r["dip"][0] + f",fade=t=out:st={length - DIP:.3f}:d={DIP}" * r["dip"][1]
    v += fades
    if has_audio:
        gain = r.get("gain", 1)
        v, sound = (f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo{pause_sound(d, start, math.inf)}"
                    + (f",volume={gain},alimiter=limit=0.97:level=disabled:latency=1" if gain != 1 else "")
                    + fades.replace("fade=", "afade=") + f",apad=whole_dur={length:.3f}[a];" + v), "[a]"
    a += ["-filter_complex", v + "[v]", "-map", "[v]", "-map", sound, "-shortest",
          "-t", f"{length:.3f}",       # some camcorder files give more video than asked for
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-video_track_timescale", "30000",
          "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    # Run from the Windows font folder: a font path holds a colon, which FFmpeg filters would need escaped twice.
    r2 = subprocess.run(a, capture_output=True, cwd=Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" if stamp else None)
    if r2.returncode:
        print(r2.stderr.decode("utf-8", "replace")[-500:], file=sys.stderr)
        raise RuntimeError(f"{Path(r['path']).name} " + ("could not be cut. The file may be damaged" if Path(r["path"]).exists() else "was not found"))


def cut_fast(src, start, stop, out):
    # Stream copy: no quality loss, but the cut starts at the keyframe before `start`. -ss must stay before -i.
    r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", src,
                        "-t", f"{stop - start:.3f}", "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                        "-avoid_negative_ts", "make_zero", str(out)], capture_output=True)
    if r.returncode:
        print(r.stderr.decode("utf-8", "replace")[-500:], file=sys.stderr)
        raise RuntimeError(f"{Path(src).name} could not be cut in its own format. Try 1080p")


def put(src, out):
    """Copies under another name first, so a full disk or a sudden stop never leaves half a clip in place of a good one."""
    tmp = out.with_name(out.name + ".part")
    try:
        shutil.copyfile(src, tmp)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)


def clip_name(r, ext, used, tall=False):
    """Same moment, same name on every export; two clips in one export never share a name."""
    stem = re.sub(r"[^\w .-]", "_", r["stem"])[:80]
    base = f"{stem}_{int(r['t']) // 60:02d}m{int(r['t']) % 60:02d}s_{r['kind']}{'_vertical' if tall else ''}"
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
        begin.setdefault(r["id"], (t, r))       # a slow replay has the id of its clip and comes after it
        t += (held(freeze(r), r["stop"]) - r["start"]) / r.get("speed", 1)
    for a in edit["audio"]:
        if "clip" in a:
            if a["clip"] not in begin:
                continue
            t0, r = begin[a["clip"]]
            at = t0 + a["skip"] - held(r["draw"], r["start"]) + a["shift"]
            early = max(0, -at)         # starts before the reel does: that part is not heard
            a = {**a, "at": at + early, "skip": a["skip"] + early, "path": r["path"], "draw": r["draw"], "dur": held(r["draw"], r["duration"]),
                 "vol": a["vol"] * r.get("gain", 1), "len": a["len"] and a["len"] - early}
        yield {**a, "n": min(math.inf if a["len"] is None else a["len"], a["dur"] - a["skip"], t - a["at"])}


def mix_sounds(reel, out, edit, rows):
    """Adds the sounds of the Edit tab to a finished reel. The picture is copied, not encoded again."""
    args, chains, music = ["-i", str(reel)], [f"[0:a]volume={edit['game']}[s0]"], []
    for a in placed_sounds(edit, rows):
        n, skip, pause = a["n"], a["skip"], ""
        if n < 0.05:
            continue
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
        if "clip" not in a:
            music.append(k)

    def mix(ids):
        return "".join(f"[s{k}]" for k in ids) + f"amix=inputs={len(ids)}:duration={'longest' if ids == music else 'first'}:normalize=0"
    ids = list(range(len(chains)))
    if edit["duck"] and music:      # the sound of the match pushes the music down
        chains += [mix([k for k in ids if k not in music]) + ",asplit[match][key]", mix(music) + "[music]",
                   "[music][key]sidechaincompress=" + ":".join(f"{k}={v}" for k, v in DUCK.items()) + "[low]",
                   "[match][low]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.97:level=disabled[out]"]
    else:
        chains.append(mix(ids) + ",alimiter=limit=0.97:level=disabled[out]")
    r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", *args, "-filter_complex", ";".join(chains),
                        "-map", "0:v", "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                        "-movflags", "+faststart", str(out)], capture_output=True)
    if r.returncode:
        raise RuntimeError("Adding the sound failed: " + r.stderr.decode("utf-8", "replace")[-200:])


def pieces(d, start, n):
    """What plays of `n` seconds from `start`, both counting the freeze of drawing `d`: (seconds later, second in the recording, length)."""
    if not d or not d["hold"]:
        return [(0, start, n)]
    late = max(start, d["t"] + d["hold"])
    return [(o, s, x) for o, s, x in ((0, start, min(n, d["t"] - start)), (late - start, late - d["hold"], start + n - late)) if x > 0.01]


def timeline_xml(reel, edit, rows):
    """The edited reel as a Final Cut Pro 7 XML file, which Premiere, Resolve and FilmCraft open. Clips and sounds point to the
    original files, so every cut can still be changed. A drawing and a slow replay come from the finished reel."""
    files, video, over, audio, count = {}, [], [], [], 0      # over: a second picture track, for marks that move with the players

    def media(path):
        if path not in files:
            cap, info = cv2.VideoCapture(str(path)), az.probe(path)
            fps = cap.get(cv2.CAP_PROP_FPS) if info["video"] else 30
            base = max(1, round(fps))
            files[path] = {"n": len(files) + 1, "info": info, "base": base, "ntsc": abs(fps - base / 1.001) < abs(fps - base), "said": False,
                           "w": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "h": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}
            cap.release()
        return files[path]

    def rate(f):
        return f"<rate><timebase>{f['base']}</timebase><ntsc>{'TRUE' if f['ntsc'] else 'FALSE'}</ntsc></rate>"

    def item(path, at, start, n, sound=0, gain=1.0, first=0):
        """One clip on a track. Its place counts frames of the reel, its cut counts frames of its own file.
        `first` is the number of a picture whose sound comes right after it; the three then move together."""
        nonlocal count
        count += 1
        f, name = media(path), escape(Path(path).name)
        fps = f["base"] / (1.001 if f["ntsc"] else 1)
        body = f'<file id="file-{f["n"]}"/>'
        if not f["said"]:       # a file is described once, later clips only name it
            f["said"] = True
            uri = Path(path).as_uri().replace("file:///", "file://localhost/")
            body = (f'<file id="file-{f["n"]}"><name>{name}</name><pathurl>{escape(uri)}</pathurl>{rate(f)}'
                    f'<duration>{round(f["info"]["duration"] * fps)}</duration><media>'
                    + (f"<video><samplecharacteristics>{rate(f)}<width>{f['w']}</width><height>{f['h']}</height></samplecharacteristics></video>" if f["info"]["video"] else "")
                    + ("<audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics><channelcount>2</channelcount></audio>" if f["info"]["audio"] else "")
                    + "</media></file>")
        if sound:
            body += f"<sourcetrack><mediatype>audio</mediatype><trackindex>{sound}</trackindex></sourcetrack>"
            if gain != 1:       # 3.98 is the loudest these programs know, +12 dB
                body += ("<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid><effectcategory>audiolevels</effectcategory>"
                         "<effecttype>audiolevels</effecttype><mediatype>audio</mediatype><parameter><parameterid>level</parameterid><name>Level</name>"
                         f"<valuemin>0</valuemin><valuemax>3.98109</valuemax><value>{min(3.98, gain):.4f}</value></parameter></effect></filter>")
        if first:
            body += "".join(f"<link><linkclipref>clipitem-{first + k}</linkclipref><mediatype>{'audio' if k else 'video'}</mediatype></link>" for k in range(3))
        return (f'<clipitem id="clipitem-{count}"><name>{name}</name><enabled>TRUE</enabled>{rate(f)}<start>{round(at * 30)}</start><end>{round((at + n) * 30)}</end>'
                f"<in>{round(start * fps)}</in><out>{round(start * fps) + max(1, round(n * fps))}</out>{body}</clipitem>")

    def lane(at, n):
        """The first pair of sound tracks that is free from `at` on."""
        a = next((a for a in audio if a["end"] <= at + 0.001), None)
        if not a:
            a = {"items": ([], [])}
            audio.append(a)
        a["end"] = at + n
        return a["items"]

    def add_sound(path, at, start, n, gain, first=0):
        if media(path)["info"]["audio"]:
            for side, items in enumerate(lane(at, n), 1):
                items.append(item(path, at, start, n, side, gain, first))

    at = 0
    for r in rows:
        d, speed = freeze(r), r.get("speed", 1)
        n = (held(d, r["stop"]) - r["start"]) / speed
        if speed != 1:
            video.append(item(reel, at, at, n))
        else:
            for o, s, x in pieces(d, r["start"], n):
                first = count + 1 if media(r["path"])["info"]["audio"] and not r.get("muted") else 0
                video.append(item(r["path"], at + o, s, x, first=first))
                if first:
                    add_sound(r["path"], at + o, s, x, r.get("gain", 1) * edit["game"], first)
            if d and moving(d):
                o = d["t"] - r["start"]
                over.append(item(reel, at + o, at + o, min(d["hold"] + moving(d), n - o)))
            elif d:
                o = d["t"] - r["start"]
                video.insert(len(video) - (o + d["hold"] < n - 0.01), item(reel, at + o, at + o, min(d["hold"], n - o)))
        at += n
    for a in placed_sounds(edit, rows):
        for o, s, x in pieces(a.get("draw"), a["skip"], a["n"]) if a["n"] >= 0.05 else []:
            add_sound(a["path"], a["at"] + o, s, x, a["vol"])
    tracks = "".join(f"<track>{''.join(items)}<outputchannelindex>{side}</outputchannelindex></track>" for a in audio for side, items in enumerate(a["items"], 1))
    seq = "<rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate>"
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence id="sequence-1"><name>{escape(Path(reel).stem)}</name>'
            f"<duration>{round(at * 30)}</duration>{seq}<media><video><format><samplecharacteristics>{seq}<width>1920</width><height>1080</height>"
            "<pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics></format>"
            f"<track>{''.join(video)}</track>{'<track>' + ''.join(over) + '</track>' if over else ''}</video><audio><numOutputChannels>2</numOutputChannels>"
            "<format><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics></format>"
            f"{tracks}</audio></media></sequence></xmeml>\n")


class Stopped(Exception):
    pass


def go_on():
    # ponytail: checked between clips, so stopping waits for the clip in work, a few seconds. Kill FFmpeg if that is too slow.
    if export["stop"]:
        raise Stopped


def run_export(rows, folder, clips, reel, fast=False, edit=None, stamp=False, tall=False):
    tmp, half = Path(tempfile.mkdtemp(prefix="vicutera-export-")), folder / "reel.part.mp4"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        audio, parts, used, note, saved, left = {}, [], set(), "", 0, []     # left: why a clip is missing
        if not fast:
            level(rows)

        def exact(i, r):
            go_on()
            if r["path"] not in audio:
                audio[r["path"]] = az.probe(r["path"])["audio"]
            cut(r, tmp / f"{i:04d}.mp4", audio[r["path"]] and not r.get("muted"), stamp, tall)
            return tmp / f"{i:04d}.mp4"

        for i, r in enumerate(rows):
            go_on()
            export["done"] = i
            try:
                if fast and freeze(r):      # a drawing changes the picture, so this one has to be encoded
                    part, note = exact(i, r), ". Clips with a drawing were made in 1080p"
                elif fast:
                    part = tmp / f"fast{i:04d}{Path(r['path']).suffix.lower()}"
                    cut_fast(r["path"], r["start"], r["stop"], part)
                else:
                    part = exact(i, r)
            except RuntimeError as e:
                if edit:        # its sounds are placed by time, so a reel with a hole would be wrong
                    raise
                left.append(str(e))
                continue
            parts.append((r, part))
            if clips:
                name = clip_name(r, part.suffix, used, tall)
                try:
                    put(part, folder / name)
                    saved += 1
                except PermissionError:
                    left.append(f"{name} is open in another program")
        export["done"] = len(rows)
        if not parts:
            raise RuntimeError(left[0])
        if reel and fast:
            keys = {join_key(r["path"], p) for r, p in parts}
            if len(keys) > 1 or None in keys:
                note = ". These clips have different formats, so the reel was made in 1080p"
                level(rows)
                for i, (r, _) in enumerate(parts):
                    export["done"] = i
                    parts[i] = r, exact(i, r)
        go_on()
        if reel:
            lst = tmp / "list.txt"
            lst.write_text("".join(f"file '{p.name}'\n" for _, p in parts), encoding="utf-8")
            n, name = 1, ("edit" if edit else "reel") + ("_vertical" if tall else "")
            while (folder / f"{name}_{n:03d}.mp4").exists():
                n += 1
            out = folder / f"{name}_{n:03d}.mp4"
            joined = tmp / "joined.mp4" if edit else half
            r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
                                "-c", "copy", "-movflags", "+faststart", str(joined)], capture_output=True)
            if r.returncode:
                raise RuntimeError("Joining the clips failed")
            if edit:
                go_on()
                mix_sounds(joined, half, edit, rows)
                note = f" as {out.name}"
            half.replace(out)
            if edit and edit.get("xml"):
                out.with_suffix(".xml").write_text(timeline_xml(out, edit, rows), encoding="utf-8")
                note += f", with {out.stem}.xml"
        n = sum("speed" not in r for r, _ in parts) if reel else saved
        if left:
            note = f". {len(left)} not saved: {left[0]}"
        export.update(state="done", message=f"{n} clip{'s' if n != 1 else ''} exported{note}")
    except Stopped:
        n = saved
        export.update(state="stopped", message="Export stopped" + (f". {n} finished clip{'s are' if n != 1 else ' is'} in the highlights folder" if n else ""))
    except Exception as e:
        traceback.print_exc()
        export.update(state="failed", message=str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        half.unlink(missing_ok=True)


def kept_clips(c, folder, kinds=KINDS, video_id=None):
    """Kept moments of a folder with the same start and stop as the timeline, in match order."""
    q = ("SELECT m.*,v.path,v.name,v.duration FROM moment m JOIN video v ON v.id=m.video_id WHERE m.status='kept' AND v.folder=?"
         f" AND m.kind IN({','.join('?' * len(kinds))})")
    args = [folder, *kinds]
    if video_id:
        q += " AND v.id=?"
        args.append(int(video_id))
    rows, L, dur = [dict(r) for r in c.execute(q, args)], lengths(c, folder), {}
    for r in rows:      # a video with no stored duration is probed once
        if r["path"] not in dur:
            dur[r["path"]] = r["duration"] or az.probe(r["path"])["duration"] or 86400       # file gone: its clips stay in the list
        r["duration"], r["draw"] = dur[r["path"]], json.loads(r["draw"] or "null")
        r["auto"] = r["start"] is None
        r["start"], r["stop"] = clip_span(r, L, r["duration"])
    return sorted(rows, key=lambda r: (r["name"], r["start"]))


def get_edit(c, folder):
    """`gone` holds sounds taken out of the reel, so undo can bring them back."""
    return {"order": [], "hidden": [], "muted": [], "slow": [], "text": {}, "fade": False, "duck": False, "game": 1, "audio": [], "gone": [],
            **get_setting(c, "edit:" + folder, {})}


def new_sound_id(edit):
    return max([a["id"] for a in edit["audio"] + edit["gone"]], default=0) + 1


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
    level(rows)
    by_id = {r["id"]: r for r in rows}
    audio = []
    for a in edit["audio"]:
        r = by_id.get(a.get("clip"))
        if "clip" in a and not r:       # its moment is no longer kept; it returns with it
            continue
        path = Path(r["path"] if r else a["path"])
        audio.append({**{k: v for k, v in a.items() if k != "path"}, "name": path.name, "missing": not path.exists(),
                      **({"dur": held(r["draw"], r["duration"])} if r else {})})
    return {"game": edit["game"], "fade": edit["fade"], "duck": edit["duck"], "audio": audio,
            "clips": [{**{k: r[k] for k in ("id", "video_id", "name", "kind", "t", "start", "stop", "auto", "len", "duration", "note", "draw", "gain")},
                       "text": edit["text"].get(str(r["id"]), ""),
                       "hidden": r["id"] in edit["hidden"], "muted": r["id"] in edit["muted"],
                       "slow": r["id"] in edit["slow"]} for r in rows]}


@app.post("/api/edit")
def save_edit(b: dict = Body(...)):
    def within(v, lo, hi):
        if num(v) is None or not lo <= v <= hi:
            raise HTTPException(400, "Bad edit value")
        return num(v)

    with db() as c:
        folder = get_setting(c, "folder", "")
        edit = get_edit(c, folder)
        for k in ("order", "hidden", "muted", "slow"):
            if k in b:
                edit[k] = [int(i) for i in b[k]]
        for k in ("fade", "duck"):
            if k in b:
                edit[k] = bool(b[k])
        kept = {r["id"] for r in kept_clips(c, folder)} if "text" in b or "audio" in b else set()
        if "text" in b:
            new = {str(int(i)): v.strip() for i, v in b["text"].items() if isinstance(v, str) and v.strip()}
            if any(len(v) > 80 for v in new.values()):
                raise HTTPException(400, "The text of a clip can be up to 80 characters")
            edit["text"] = {**{i: v for i, v in edit["text"].items() if int(i) not in kept}, **new}
        if "game" in b:
            edit["game"] = within(b["game"], 0, 1)
        if "audio" in b:        # paths are never taken from the page; a sound left out is removed
            known = {a["id"]: a for a in edit["gone"] + edit["audio"]}
            away = [a for a in edit["audio"] if "clip" in a and a["clip"] not in kept]     # not on the page, so not left out
            edit["audio"] = [{**known[a["id"]], "skip": within(a["skip"], 0, known[a["id"]].get("dur", 86400)),
                              "len": None if a["len"] is None else within(a["len"], 0.05, 86400),
                              "vol": within(a["vol"], 0, 1), "fade": bool(a["fade"]),
                              **({"shift": within(a["shift"], -86400, 86400)} if "clip" in known[a["id"]]
                                 else {"at": within(a["at"], 0, 86400)})}
                             for a in b["audio"] if a["id"] in known] + away
            edit["gone"] = [a for i, a in known.items() if i not in {a["id"] for a in edit["audio"]}][-50:]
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
        new = new_sound_id(edit)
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
        new = new_sound_id(edit)
        edit["muted"].append(mid)
        edit["audio"].append({"id": new, "clip": mid, "shift": 0, "skip": held(r["draw"], r["start"]),
                              "len": held(r["draw"], r["stop"]) - held(r["draw"], r["start"]),
                              "vol": edit["game"], "fade": False})
        set_setting(c, "edit:" + folder, edit)
    return {"id": new}


def clip_sound(vid, path):
    """The soundtrack of a match as its own small file, for the preview. Export reads the original."""
    out, tmp = DATA / f"sound-{vid}.m4a", DATA / f"sound-{vid}.part.m4a"
    with sound_lock:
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
        folder = get_setting(c, "folder", "")
        L = lengths(c, folder)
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
    edit, stamp, tall = None, bool(b.get("stamp")), bool(b.get("vertical"))     # both have to be encoded, so they rule out `fast`
    with db() as c:
        folder = get_setting(c, "folder", "")
        if b.get("edit"):       # exact cuts only: sounds are placed by time, so every clip must have its exact length
            edit = {**get_edit(c, folder), "xml": bool(b.get("timeline"))}
            rows = [r for r in edit_clips(c, folder, edit) if r["id"] not in edit["hidden"]]
            try:
                texts = {int(i): read_png(x, *((1080, 1920) if tall else (1920, 1080))) for i, x in b.get("texts", {}).items()}
            except (TypeError, ValueError, AttributeError):
                raise HTTPException(400, "The text of a clip could not be read")
            for r in rows:
                r["muted"], r["text"] = r["id"] in edit["muted"], texts.get(r["id"])
            # A slow replay is the same clip once more: half speed, silent, without its drawing. Same rule as `reel` in static/index.html.
            rows = [x for r in rows for x in ([r, {**r, "draw": None, "text": None, "muted": True, "speed": SLOW}] if r["id"] in edit["slow"] else [r])]
            for i, r in enumerate(rows):
                r["dip"] = edit["fade"] and (i > 0, i < len(rows) - 1)
            b = {"reel": True}
        else:
            rows = kept_clips(c, folder, kinds, b.get("video_id"))
        stems = [Path(r["name"]).stem.lower() for r in c.execute("SELECT name FROM video WHERE folder=?", (folder,))]
    for r in rows:      # match.mp4 and match.avi must not replace each other's clips
        stem = Path(r["name"]).stem
        r["stem"] = r["name"] if stems.count(stem.lower()) > 1 else stem
    if not rows:
        raise HTTPException(400, "No kept moments match. Keep or tag some first.")
    if edit:        # said now, not after every clip has been cut
        lost = next((x["path"] for x in [*rows, *placed_sounds(edit, rows)] if x.get("n", 1) >= 0.05 and not Path(x["path"]).exists()), None)
        if lost:
            raise HTTPException(400, f"{Path(lost).name} was not found. Put it back, or take it out of the reel.")
    out = Path(folder) / "highlights"
    with export_lock:
        if export["state"] == "running":
            raise HTTPException(409, "An export is already running")
        export.update(state="running", done=0, total=len(rows), message="", folder=str(out), stop=False)
    threading.Thread(target=run_export, args=(rows, out, b.get("clips"), b.get("reel"),
                                              bool(b.get("fast")) and not stamp and not tall, edit, stamp, tall), daemon=True).start()
    return {"total": len(rows)}


@app.post("/api/export/stop")
def stop_export():
    export["stop"] = True
    return {"ok": True}


@app.post("/api/export/open")
def open_export():
    """Shows the last export in File Explorer. The folder is never taken from the page."""
    if not export["folder"] or not Path(export["folder"]).is_dir():
        raise HTTPException(404, "The highlights folder is no longer there")
    os.startfile(export["folder"])
    return {"ok": True}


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
