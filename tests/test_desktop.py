"""Run by build.bat, after PyInstaller: python tests/test_desktop.py. Drives build/Vicutera/Vicutera.exe with a temporary data folder."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
EXE = HERE.parent / "build" / "Vicutera" / "Vicutera.exe"
TMP = Path(tempfile.mkdtemp(prefix="vicutera-exe-"))
ENV = {**os.environ, "VICUTERA_DATA": str(TMP / "data"), "VICUTERA_QUIET": "1"}

def call(path, body=None):
    r = urllib.request.Request("http://127.0.0.1:47816/api/" + path, None if body is None else json.dumps(body).encode(),
                               {"Content-Type": "application/json", "X-Vicutera": "1"})
    with urllib.request.urlopen(r, timeout=60) as x:
        return json.loads(x.read())

def wait(what, done, limit=120):
    end = time.time() + limit
    while not done():
        assert time.time() < end, what + " took too long"
        time.sleep(.3)

(TMP / "games").mkdir()
shutil.copy(HERE / "sample-match.mp4", TMP / "games")
for args in ([], ["--browser"]):
    p = subprocess.Popen([EXE, *args], env=ENV)
    time.sleep(.5)
    assert p.poll() is None, "it ended at once; is Vicutera already running?"
    call("state")       # waits until the server answers
    # A second start hands over to the first one
    assert subprocess.run([EXE, *args], env=ENV, timeout=60).returncode == 0 and p.poll() is None
    # Detection and export need the model, FFmpeg and OpenCV inside the package
    call("folder", {"folder": str(TMP / "games")})
    vid = call("state")["videos"][0]["id"]
    zones = [{"x": .02, "y": .30, "w": .15, "h": .27}, {"x": .83, "y": .30, "w": .15, "h": .27}]
    call(f"video/{vid}/zones", {"zones": zones, "scope": "video"})
    call("analyze", {"ids": [vid]})
    wait("detection", lambda: call("state")["videos"][0]["status"] in ("ready", "failed"))
    found = call(f"video/{vid}")["moments"]
    assert len(found) >= 4 and any(m["feats"][4] > 0 for m in found if m["feats"]), "the players were not seen: is the model packed?"
    call(f"video/{vid}/moment", {"t": 21, "kind": "goal"})
    call("export", {"video_id": vid, "kinds": ["goal"], "clips": True, "reel": True, "fast": False, "stamp": True})
    wait("export", lambda: call("state")["export"]["state"] != "running")
    assert call("state")["export"]["state"] == "done", call("state")["export"]
    call("quit", {})
    assert p.wait(20) == 0
# The folder window runs as a second copy of the program
r = subprocess.run([EXE, "-c", "import tkinter,sys;tkinter.Tcl();sys.stdout.reconfigure(encoding='utf-8');print('D:/é')"], capture_output=True, timeout=60)
assert r.stdout.decode("utf-8").strip() == "D:/é", (r.stdout, r.stderr)
shutil.rmtree(TMP, ignore_errors=True)
print("PASS")
