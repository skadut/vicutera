"""Vicutera: private, local football highlight cutter. Listens on 127.0.0.1 only."""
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
KINDS = {"goal", "shot", "save", "moment"}
DEFAULT_LENGTHS = {"goal": 5, "shot": 8, "save": 3, "moment": 4}   # seconds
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
    try:
        (DATA / f"preview-{vid}.mp4").unlink(missing_ok=True)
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
                c.execute("DELETE FROM moment WHERE video_id=? AND source='auto' AND status='new'", (vid,))
                old = [r["t"] for r in c.execute("SELECT t FROM moment WHERE video_id=?", (vid,))]
                for m in res["moments"]:
                    if any(abs(m["t"] - o) < 6 for o in old):
                        continue
                    c.execute("INSERT INTO moment(video_id,t,kind,source,status,score,feats)"
                              " VALUES(?,?,'moment','auto','new',?,?)", (vid, m["t"], m["score"], json.dumps(m["feats"])))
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


@app.post("/api/browse")
def browse():
    code = ("import tkinter as t;from tkinter import filedialog as f;r=t.Tk();r.withdraw();"
            "r.attributes('-topmost',True);import sys;sys.stdout.reconfigure(encoding='utf-8');"
            "print(f.askdirectory(title='Choose your video folder'))")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"folder": ""}
    if r.returncode:
        raise HTTPException(500, "The folder window could not open. Paste the folder path instead.")
    return {"folder": r.stdout.decode("utf-8").strip()}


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
        ms = c.execute("SELECT id,t,start,stop,len,kind,source,status,score,feats FROM moment WHERE video_id=? ORDER BY t",
                       (vid,)).fetchall()
        return {"id": vid, "name": v["name"], "status": v["status"], "duration": v["duration"],
                "curve": json.loads(v["curve"]), "step": az.STEP, "zones": zones_for(c, v), "own_zones": bool(v["zones"]),
                "moments": [{**dict(m), "feats": json.loads(m["feats"] or "[]")} for m in ms]}


@app.get("/api/video/{vid}/file")
def video_file(vid: int, preview: int = 0):
    with db() as c:
        v = video_or_404(c, vid)
    f = DATA / f"preview-{vid}.mp4" if preview else Path(v["path"])
    if not f.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(f)


@app.get("/api/video/{vid}/thumb")
def thumb(vid: int, t: float):
    """One small frame for the timeline filmstrip."""
    if not math.isfinite(t) or t < 0:
        raise HTTPException(400, "Bad time")
    with db() as c:
        v = video_or_404(c, vid)
    r = subprocess.run([az.FFMPEG, "-loglevel", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", v["path"], "-map", "0:v:0",
                        "-frames:v", "1", "-vf", "scale=160:-2", "-f", "image2", "-c:v", "mjpeg", "pipe:1"], capture_output=True)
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
        raise HTTPException(404, "This video has no sound")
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
        cur = c.execute("INSERT INTO moment(video_id,t,kind,source,status,score,feats)"
                        " VALUES(?,?,?,'manual','kept',1,'[]')", (vid, t, b["kind"]))
        return {"id": cur.lastrowid}


@app.patch("/api/moment/{mid}")
def edit_moment(mid: int, b: dict = Body(...)):
    with db() as c:
        m = c.execute("SELECT * FROM moment WHERE id=?", (mid,)).fetchone()
        if not m:
            raise HTTPException(404, "That moment was removed")
        kind, status = b.get("kind", m["kind"]), b.get("status", m["status"])
        if kind not in KINDS or status not in ("new", "kept", "rejected"):
            raise HTTPException(400, "Unknown moment type or status")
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
        c.execute("UPDATE moment SET kind=:kind,status=:status,start=:start,stop=:stop,len=:len WHERE id=:id",
                  {**span, "kind": kind, "status": status, "id": mid})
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


def cut(src, start, stop, out, has_audio):
    # Re-encoded, so cuts are frame-accurate and clips from different videos can be joined.
    a = [az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{stop - start:.3f}", "-i", src]
    if not has_audio:
        a += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    a += ["-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-shortest", "-vf",
          "scale=trunc(iw*sar/2)*2:ih,setsar=1,"     # non-square pixels, common on older camcorders
          "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
          "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-video_track_timescale", "30000",
          "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    r = subprocess.run(a, capture_output=True)
    if r.returncode:
        raise RuntimeError(f"Cutting failed for {Path(src).name}: " + r.stderr.decode("utf-8", "replace")[-200:])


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


def run_export(rows, folder, clips, reel, fast=False):
    tmp = Path(tempfile.mkdtemp(prefix="vicutera-"))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        audio, parts, used = {}, [], set()
        for i, r in enumerate(rows):
            if reel or not fast:
                if r["path"] not in audio:
                    audio[r["path"]] = az.probe(r["path"])["audio"]
                part = tmp / f"{i:04d}.mp4"
                cut(r["path"], r["start"], r["stop"], part, audio[r["path"]])
                parts.append(part)
            if clips:
                if fast:
                    part = tmp / f"fast{i:04d}{Path(r['path']).suffix.lower()}"
                    cut_fast(r["path"], r["start"], r["stop"], part)
                shutil.copyfile(part, folder / clip_name(r, part.suffix, used))
            export["done"] = i + 1
        if reel:
            lst = tmp / "list.txt"
            lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
            n = 1
            while (folder / f"reel_{n:03d}.mp4").exists():
                n += 1
            r = subprocess.run([az.FFMPEG, "-y", "-loglevel", "error", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(lst),
                                "-c", "copy", "-movflags", "+faststart", str(folder / f"reel_{n:03d}.mp4")], capture_output=True)
            if r.returncode:
                raise RuntimeError("Joining the clips failed")
        export.update(state="done", message=f"{len(rows)} clip{'s' if len(rows) != 1 else ''} exported")
    except Exception as e:
        traceback.print_exc()
        export.update(state="failed", message=str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.post("/api/export")
def start_export(b: dict = Body(...)):
    kinds = [k for k in b.get("kinds", []) if k in KINDS]
    if not kinds or not (b.get("clips") or b.get("reel")):
        raise HTTPException(400, "Choose at least one moment type and one output")
    with db() as c:
        folder = get_setting(c, "folder", "")
        q = (f"SELECT m.*,v.path,v.name,v.duration FROM moment m JOIN video v ON v.id=m.video_id WHERE m.status='kept' AND v.folder=?"
             f" AND m.kind IN({','.join('?' * len(kinds))})")
        args = [folder, *kinds]
        if b.get("video_id"):
            q += " AND v.id=?"
            args.append(int(b["video_id"]))
        rows = [dict(r) for r in c.execute(q, args)]
        stems = [Path(r["name"]).stem.lower() for r in c.execute("SELECT name FROM video WHERE folder=?", (folder,))]
        L = lengths(c)
    dur = {}
    for r in rows:      # the same spans as the timeline; a video with no stored duration is probed once
        if r["path"] not in dur:
            dur[r["path"]] = r["duration"] or az.probe(r["path"])["duration"]
        r["start"], r["stop"] = clip_span(r, L, dur[r["path"]])
    rows.sort(key=lambda r: (r["name"], r["start"]))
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
    threading.Thread(target=run_export, args=(rows, out, b.get("clips"), b.get("reel"), bool(b.get("fast"))), daemon=True).start()
    return {"total": len(rows)}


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
