"""Run: python tests/test_detection.py. Uses the illustrated sample match with known events."""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
import analyze as az  # noqa: E402

ZONES = [{"x": .02, "y": .30, "w": .15, "h": .27}, {"x": .83, "y": .30, "w": .15, "h": .27}]
EVENTS = [21, 47, 70, 103]  # goal, shot, goal, shot

t0 = time.time()
r = az.analyze(HERE / "sample-match.mp4", ZONES)
hit = lambda t: next((m for m in r["moments"] if abs(m["t"] - t) <= 4), None)
for m in r["moments"]:
    print(f"{m['t']:6.1f}s  {float(m['score']):.2f}  {m['feats']}")
assert all(hit(t) for t in EVENTS), "a known event was missed"
assert len(r["moments"]) <= 7, "too many suggestions"
# No goal boxes: sound alone must still find the two goals, which are the moments with a cheer
r2 = az.analyze(HERE / "sample-match.mp4", [])
print("by sound:", [(m["t"], float(m["score"])) for m in r2["moments"]])
assert all(any(abs(m["t"] - t) <= 6 for m in r2["moments"]) for t in (21, 70)), "a goal was missed by sound"
assert len(r2["moments"]) <= 7, "too many suggestions by sound"
# A replay is left out when the moment it repeats is suggested too. The label is laid over the sample from second 30 to 40
with tempfile.TemporaryDirectory() as tmp:
    for label in sorted((HERE.parent / "models" / "replay").glob("*.png")):
        film = Path(tmp) / f"{label.stem}.mp4"
        subprocess.run([az.FFMPEG, "-loglevel", "error", "-t", "45", "-i", str(HERE / "sample-match.mp4"), "-i", str(label), "-filter_complex",
                        "[0:v]scale=960:540[v];[v][1:v]overlay=50:470:enable='between(t,30,40)'", "-an", "-crf", "28", str(film)], check=True)
        times = lambda *t: [m["t"] for m in az.drop_replays(film, [{"t": x} for x in t])]
        assert times(20, 25, 35, 42) == [20, 25, 42] and times(35, 42) == [35, 42], (label.name, times(20, 25, 35, 42))
# Following a player: found by a click, kept for 3 seconds of running, and nobody where nobody is
there, nobody = az.follow(HERE / "sample-match.mp4", 20, 3, [(0.27, 0.53), (0.5, 0.02)])
assert len(there) >= 25 and not nobody and abs(there[0][0] - 0.27) < 0.01 and abs(there[-1][1] - 0.469) < 0.03, (len(there), there[-1:], nobody)
everyone = az.follow(HERE / "sample-match.mp4", 20, 0, [])
assert any(abs(p[0][0] - 0.27) < 0.02 and abs(p[0][1] - there[0][1]) < 0.02 for p in everyone), everyone      # without a click: all who are there
assert len(az.follow(HERE / "sample-match.mp4", 20, 3, [(0.27, 0.53)], lambda f: f > 0.5)[0]) < 20       # a search that is no longer needed ends
print(f"PASS in {time.time() - t0:.1f}s for {r['duration']:.0f}s of video")
