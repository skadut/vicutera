"""Run: python tests/test_detection.py. Uses the illustrated sample match with known events."""
import sys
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
print(f"PASS in {time.time() - t0:.1f}s for {r['duration']:.0f}s of video")
