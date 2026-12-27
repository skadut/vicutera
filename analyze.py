"""Local moment detection for football video: goal boxes on a fixed camera, sound on a moving one. CPU only."""
import math
import re
import subprocess
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
MODEL = Path(__file__).parent / "models" / "yolox_s.onnx"

STEP = 0.5                 # seconds per point on the score curve
FPS, W, H = 4, 480, 270    # motion analysis resolution
MAX_SUGGESTIONS = 14       # per 10 minutes of video
MIN_GAP = 10.0             # seconds between suggestions
MIN_SCORE = 0.28
ENOUGH = 8                 # answers of each kind before suggestions are tuned on them
REPLAY_MATCH = 0.65        # measured: replays 0.83 and up, all other moments 0.48 and down
TRACK = 10                 # positions per second when following a player
FEATURES = ["goal_motion", "pitch_motion", "loudness", "whistle", "players", "ball"]
DEFAULT_WEIGHTS = np.array([0.42, 0.05, 0.28, 0.07, 0.10, 0.08])
# Without goal boxes the camera may pan, and panning drowns real movement, so sound decides.
# Measured on 8 real matches, SPEC section 5.
SOUND_WEIGHTS = np.array([0, 0, 1.0, 0.07, 0, 0])


def probe(path):
    err = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)],
                         capture_output=True, stdin=subprocess.DEVNULL).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    return {"duration": dur, "audio": bool(re.search(r"Stream #.*Audio:", err)),
            "video": bool(re.search(r"Stream #.*Video:", err))}


def _pipe(args):
    return subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", *args, "pipe:1"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def _roll_median(x, half):
    pad = np.pad(x, half, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(pad, 2 * half + 1), axis=1)


def _squash(x, full_at):
    """Robust 0..1: distance above the median, in units of typical spread."""
    med = np.median(x)
    spread = 1.4826 * np.median(np.abs(x - med)) + 1e-6
    # Floor stops a nearly silent or motionless series from amplifying noise.
    spread = max(spread, 0.15 * (np.percentile(x, 99) - med), 1e-6)
    return np.clip((x - med) / spread / full_at, 0, 1)


def _look_ahead(x, back, ahead):
    """Max of x over [i-back, i+ahead]: a cheer follows the goal, not the reverse."""
    pad = np.pad(x, (back, ahead), mode="constant")
    return np.lib.stride_tricks.sliding_window_view(pad, back + ahead + 1).max(axis=1)


def audio_series(path, n):
    sr, hop = 16000, int(16000 * STEP)
    loud, whistle = np.full(n, -80.0), np.zeros(n)
    p = _pipe(["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le"])
    win = np.hanning(1024)
    freqs = np.fft.rfftfreq(1024, 1 / sr)
    band = (freqs > 2000) & (freqs < 4600)
    for i in range(n):
        buf = p.stdout.read(hop * 2)
        if len(buf) < 4096:
            break
        s = np.frombuffer(buf[:len(buf) // 2 * 2], np.int16).astype(np.float32) / 32768
        loud[i] = 10 * math.log10(float(np.mean(s * s)) + 1e-8)
        k = len(s) // 1024
        spec = np.abs(np.fft.rfft(s[:k * 1024].reshape(k, 1024) * win, axis=1)) ** 2
        b = spec[:, band]
        # A whistle is a narrow tone: few bins hold most energy of the whole spectrum.
        peak = np.sort(b, axis=1)[:, -5:].sum(axis=1) / (spec[:, 6:].sum(axis=1) + 1e-6)
        whistle[i] = float(np.mean(peak > 0.45)) if loud[i] > -55 else 0.0
    p.stdout.close()
    p.kill()
    p.wait()
    half = int(30 / STEP)
    rise = np.maximum(loud - _roll_median(loud, half), 0)
    return np.clip(rise / 12.0, 0, 1), np.clip(whistle * 2, 0, 1)


def motion_series(path, n, zones, progress):
    per = int(FPS * STEP)
    boxes = [(int(z["x"] * W), int(z["y"] * H), max(4, int(z["w"] * W)), max(4, int(z["h"] * H))) for z in zones]
    out = np.zeros((n * per, 1 + max(1, len(boxes))))
    p = _pipe(["-i", str(path), "-an", "-vf", f"fps={FPS},scale={W}:{H}:flags=area", "-pix_fmt", "gray",
               "-f", "rawvideo"])
    bg = prev = None
    frames = 0
    for i in range(n * per):
        buf = p.stdout.read(W * H)
        if len(buf) < W * H:
            break
        frames += 1
        f = cv2.GaussianBlur(np.frombuffer(buf, np.uint8).reshape(H, W), (3, 3), 0)
        if bg is None:
            bg, prev = f.astype(np.float32), f
            continue
        fg = cv2.absdiff(f, cv2.convertScaleAbs(bg)) > 22
        moving = cv2.absdiff(f, prev) > 14
        cv2.accumulateWeighted(f, bg, 0.02)
        prev = f
        act = 0.5 * fg + 0.5 * moving
        whole = act.mean()
        if whole > 0.35:       # camera bumped or light jumped: not play
            bg = f.astype(np.float32)
            continue
        out[i, 0] = whole
        for j, (x, y, w, h) in enumerate(boxes):
            out[i, 1 + j] = act[y:y + h, x:x + w].mean()
        if i % 40 == 0:
            progress(i / (n * per))
    p.stdout.close()
    p.kill()
    p.wait()
    if frames == 0:
        raise RuntimeError("This video could not be decoded")
    return out.reshape(n, per, -1).mean(axis=1)


class Detector:
    """YOLOX-S (Apache-2.0), COCO classes. 0 = person, 32 = sports ball."""

    def __init__(self):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.log_severity_level = 3
        self.s = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
        self.name = self.s.get_inputs()[0].name
        g, st = [], []
        for s in (8, 16, 32):
            k = 640 // s
            yy, xx = np.meshgrid(np.arange(k), np.arange(k), indexing="ij")
            g.append(np.stack([xx, yy], 2).reshape(-1, 2))
            st.append(np.full((k * k, 1), s))
        self.grid, self.stride = np.concatenate(g), np.concatenate(st)

    def boxes(self, img):
        """People and balls as {class: [(x, y, w, h, score)]}, in pixels of `img`."""
        r = min(640 / img.shape[0], 640 / img.shape[1])
        small = cv2.resize(img, (max(1, int(img.shape[1] * r)), max(1, int(img.shape[0] * r))))
        pad = np.full((640, 640, 3), 114, np.uint8)
        pad[:small.shape[0], :small.shape[1]] = small
        o = self.s.run(None, {self.name: pad.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
        xy = (o[:, :2] + self.grid) * self.stride
        wh = np.exp(o[:, 2:4]) * self.stride
        found = {}
        for cls, thr in ((0, 0.35), (32, 0.15)):
            sc = o[:, 4] * o[:, 5 + cls]
            k = sc > thr
            boxes = np.concatenate([xy[k] - wh[k] / 2, wh[k]], 1)
            keep = cv2.dnn.NMSBoxes(boxes.tolist(), sc[k].tolist(), thr, 0.5) if k.any() else []
            found[cls] = [(*(boxes[i] / r).tolist(), float(sc[k][i])) for i in np.array(keep).flatten()]
        return found

    def __call__(self, img):
        found = self.boxes(img)
        return len(found[0]), max((b[4] for b in found[32]), default=0.0)


def _camera(old, new):
    """How the picture moved between two small grey frames, as a 2x3 matrix. Most corners belong to the ground and the fence.
    None when they show different things: a cut to another picture."""
    p = cv2.goodFeaturesToTrack(old, 300, 0.01, 8)
    if p is None or len(p) < 20:
        return np.eye(2, 3)
    q, ok, _ = cv2.calcOpticalFlowPyrLK(old, new, p, None, winSize=(31, 31), maxLevel=4)
    ok = ok.ravel() == 1
    if ok.sum() < 8:
        return None
    m, used = cv2.estimateAffinePartial2D(p[ok], q[ok], ransacReprojThreshold=2)
    return None if m is None or used.sum() < 0.25 * len(p) or not 0.8 < np.hypot(m[0, 0], m[0, 1]) < 1.25 else m


def _shirt(img, x, y, w, h):
    """Colours of the upper body, to tell two teams apart."""
    a = img[max(0, int(y + h * 0.15)):int(y + h * 0.55), max(0, int(x + w * 0.2)):int(x + w * 0.8)]
    if a.size < 30:
        return None
    hsv = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)
    return cv2.normalize(cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]), None, 1, 0, cv2.NORM_L1)


def follow(path, t, seconds, points, stop=lambda frac: False):
    """Follows the players at `points` from second `t`. For each: [x, y of the feet, body height] every 1/TRACK s, as fractions of
    the picture. The list ends early when the player is lost or the recording cuts to another picture, and is empty when nobody is there.
    Without points: everyone in the picture. `stop` hears how far it is, and ends the search by answering True."""
    cap = cv2.VideoCapture(str(path))
    W, H = (int(cap.get(k)) for k in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if not W or not H:
        raise RuntimeError("This video could not be decoded")
    k = min(1, 1920 / W)
    W, H = int(W * k) // 2 * 2, int(H * k) // 2 * 2
    p = _pipe(["-ss", f"{t:.3f}", "-t", f"{seconds + 0.2:.3f}", "-i", str(path), "-an", "-vf", f"fps=30,framestep={30 // TRACK},scale={W}:{H}", "-pix_fmt", "bgr24", "-f", "rawvideo"])
    det, n, small, z = Detector(), int(seconds * TRACK) + 1, None, 640 / W

    def people(img, spots):
        """Everyone near `spots` [(x, y, size of the square to look at)]. One look covers all spots that lie well inside it."""
        seen, looks = [], []
        for x, y, side in spots:
            if any(a + s * 0.2 < x < a + s * 0.8 and b + s * 0.2 < y < b + s * 0.8 and s < side * 1.5 for a, b, s in looks):
                continue
            side = int(min(side, W, H))
            x, y = int(np.clip(x - side / 2, 0, W - side)), int(np.clip(y - side / 2, 0, H - side))
            looks.append((x, y, side))
            for a, b, w, h, _ in det.boxes(img[y:y + side, x:x + side])[0]:
                cut = (a < 2 and x > 0) or (b < 2 and y > 0) or (a + w > side - 2 and x + side < W) or (b + h > side - 2 and y + side < H)
                if not cut and all(np.hypot(a + x - c[0], b + y - c[1]) > 0.2 * h for c in seen):
                    seen.append((a + x, b + y, w, h))
        return seen

    # The people around the chosen ones are followed too: when a player is hidden, the body in front already has an owner.
    men = []
    for i in range(n):
        raw = p.stdout.read(W * H * 3)
        if len(raw) < W * H * 3:
            break
        img = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
        grey = cv2.cvtColor(cv2.resize(img, (640, H * 640 // W), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        cam = _camera(small, grey) if i else None
        small, pairs = grey, []
        if i == 0 and not points:       # squares that overlap by more than a body, then larger ones for players close to the camera
            spots = []
            for side in (640, 1080):
                xs, ys = ([(size - side) * j / max(1, m - 1) + side / 2 for j in range(m)] if (m := math.ceil((size - side * 0.2) / (side * 0.8))) > 1 else [size / 2] for size in (W, H))
                spots += [(x, y, side) for y in ys for x in xs]
            men = [{"mine": True, "path": [[x + w / 2, y + h, h]], "lost": 0} for x, y, w, h in people(img, spots)]
            break
        if i == 0:
            for x, y in points:         # the click may be on the body or at the feet
                x, y, best = x * W, y * H, None
                for side in (640, 320):
                    near = [(np.hypot(max(b[0] - x, 0, x - b[0] - b[2]), max(b[1] - y, 0, y - b[1] - b[3])) / b[3], abs(b[0] + b[2] / 2 - x), b)
                            for b in people(img, [(x, y, side)])]
                    if near and min(near)[0] < 0.35:
                        best = min(near)[2]
                        break
                men.append({"mine": True, "path": [], "lost": 0, "v": np.zeros(2), "box": best})
            for m in men:
                if m["box"]:
                    x, y, w, h = m["box"]
                    m.update(at=np.array([x + w / 2, y + h]), h=h, coat=_shirt(img, *m["box"]))
                    m["path"].append([*m["at"], h])
            continue
        men = [m for m in men if m["mine"] or m["lost"] <= 5]
        live = [m for m in men if m["path"] and m["lost"] <= TRACK]
        if cam is None or not any(m["mine"] for m in live):
            break
        for m in live:
            m["cam"] = (cam[:, :2] @ (m["at"] * z) + cam[:, 2]) / z     # where that spot on the ground is now
        boxes = people(img, [(*(m["cam"] + m["v"] - [0, m["h"] / 2]), float(np.clip(m["h"] * 7, 256, 640 if m["h"] < 200 else 1080))) for m in live if m["mine"]])
        coats = [_shirt(img, *b) for b in boxes]
        for j, m in enumerate(live):
            for q, (x, y, w, h) in enumerate(boxes):
                d = np.hypot(*(np.array([x + w / 2, y + h]) - m["cam"] - m["v"])) / m["h"]
                far = cv2.compareHist(m["coat"], coats[q], cv2.HISTCMP_BHATTACHARYYA) if coats[q] is not None and m["coat"] is not None else 0.5
                cost = d + 1.2 * far + abs(np.log(h / m["h"]))
                if d < 0.6 + 0.06 * m["lost"] and cost < 1.4:
                    pairs.append((cost, j, q))
        taken, owned = set(), set()
        for _, j, q in sorted(pairs):         # the surest match first; one body is one player
            if j in taken or q in owned:
                continue
            taken.add(j)
            owned.add(q)
            m, (x, y, w, h) = live[j], boxes[q]
            feet = np.array([x + w / 2, y + h])
            m["v"] = 0.7 * m["v"] + 0.3 * (feet - m["cam"]) / (m["lost"] + 1)
            m["h"] = 0.8 * m["h"] + 0.2 * h
            if coats[q] is not None:
                m["coat"] = coats[q] if m["coat"] is None else 0.9 * m["coat"] + 0.1 * coats[q]
            m["at"], m["lost"] = feet, 0
        for j, m in enumerate(live):
            if j not in taken:
                m["lost"] += 1
                m["at"] = m["cam"] + m["v"]
            m["path"].append([*m["at"], m["h"]])
        men += [{"mine": False, "path": [0], "lost": 0, "v": np.zeros(2), "at": np.array([x + w / 2, y + h]), "h": h, "coat": coats[q]}
                for q, (x, y, w, h) in enumerate(boxes) if q not in owned]
        if stop((i + 1) / n):
            break
    p.stdout.close()
    p.kill()
    p.wait()
    out = []
    for m in men:
        if not m["mine"]:
            continue
        a = np.array(m["path"][:len(m["path"]) - m["lost"]]).reshape(-1, 3)       # not the guesses after it was last seen
        if len(a) > 4:          # a box shakes by a pixel or two
            pad = np.pad(a, ((2, 2), (0, 0)), mode="edge")
            a = sum(c * pad[s:len(a) + s] for s, c in enumerate((0.1, 0.24, 0.32, 0.24, 0.1)))
        out.append([[round(x / W, 5), round(y / H, 5), round(h / H, 5)] for x, y, h in a.tolist()])
    return out


def goal_area_frames(path, t, zone):
    """Full-resolution crop around one goal, one frame per second around t."""
    mx, my = zone["w"] * 0.25, zone["h"] * 0.25
    x, y = max(0, zone["x"] - mx), max(0, zone["y"] - my)
    w, h = min(1 - x, zone["w"] + 2 * mx), min(1 - y, zone["h"] + 2 * my)
    vf = (f"crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f},fps=1,"
          "scale=640:640:force_original_aspect_ratio=decrease,pad=640:640:0:0:color=gray")
    p = _pipe(["-ss", f"{max(0, t - 3):.2f}", "-t", "7", "-i", str(path), "-an", "-vf", vf,
               "-pix_fmt", "bgr24", "-f", "rawvideo"])
    raw = p.communicate()[0]
    k = len(raw) // (640 * 640 * 3)
    return np.frombuffer(raw[:k * 640 * 640 * 3], np.uint8).reshape(k, 640, 640, 3)


def is_replay(path, t):
    """True when the frame at `t` shows one of the REPLAY labels in models/replay."""
    # ponytail: finds only labels it has a picture of, at the size they have on a 960x540 frame. For another
    # broadcaster, add a grey PNG cut from such a frame.
    raw = _pipe(["-ss", f"{t:.2f}", "-i", str(path), "-an", "-frames:v", "1", "-vf", "scale=960:540",
                 "-pix_fmt", "gray", "-f", "rawvideo"]).communicate()[0]
    if len(raw) < 960 * 540:
        return False
    frame = np.frombuffer(raw[:960 * 540], np.uint8).reshape(540, 960)
    labels = [cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_GRAYSCALE) for f in (MODEL.parent / "replay").glob("*.png")]
    return any(cv2.matchTemplate(frame, x, cv2.TM_CCOEFF_NORMED).max() >= REPLAY_MATCH for x in labels)


def drop_replays(path, found):
    """Leaves out a replay when the moment it repeats, up to 30 s earlier, is suggested too."""
    again = {m["t"] for m in found if is_replay(path, m["t"])}
    live = [m["t"] for m in found if m["t"] not in again]
    return [m for m in found if m["t"] not in again or not any(0 < m["t"] - t <= 30 for t in live)]


def fit_weights(rows):
    """Small ridge logistic regression on your Y/N answers. None until there is enough."""
    if not rows:
        return None
    X = np.array([r[0] for r in rows], float)
    y = np.array([r[1] for r in rows], float)
    if y.sum() < ENOUGH or (1 - y).sum() < ENOUGH:
        return None
    X1 = np.c_[X, np.ones(len(X))]
    sw = np.where(y == 1, 0.5 / y.sum(), 0.5 / (1 - y).sum())
    w = np.zeros(X1.shape[1])
    for _ in range(1500):
        g = X1.T @ (sw * (1 / (1 + np.exp(-X1 @ w)) - y)) + 0.01 * np.r_[w[:-1], 0]
        w -= 1.0 * g
    return w


def final_score(feats, learned=None, weights=DEFAULT_WEIGHTS):
    f = np.array(feats, float)
    base = float(f @ weights)
    base += 0.2 * f[0] * f[2]          # goalmouth action AND a cheer is worth more
    base = min(base, 1.0)
    if learned is None:
        return base
    return 0.4 * base + 0.6 * float(1 / (1 + np.exp(-(np.r_[f, 1.0] @ learned))))


def analyze(path, zones, learned=None, progress=lambda stage, frac: None):
    info = probe(path)
    if not info["video"] or not info["duration"]:
        raise RuntimeError("No readable video stream")
    if info["duration"] < 2:
        raise RuntimeError("Too short to search. Tag it by hand.")
    # A half-copied file still claims its full length. Near the end is close enough: sound may run a little longer than the picture.
    if not _pipe(["-ss", f"{info['duration'] * 0.9:.2f}", "-i", str(path), "-an", "-frames:v", "1", "-vf", "scale=16:16",
                  "-f", "rawvideo"]).communicate()[0]:
        raise RuntimeError("This file is not complete. Copy it again.")
    n = max(1, int(math.ceil(info["duration"] / STEP)))
    progress("Listening", 0)
    loud, whistle = audio_series(path, n) if info["audio"] else (np.zeros(n), np.zeros(n))
    by_sound = info["audio"] and not zones
    weights = SOUND_WEIGHTS if by_sound else DEFAULT_WEIGHTS
    pitch = goal = np.zeros(n)
    which = np.zeros(n, int)
    if not by_sound:
        raw = motion_series(path, n, zones, lambda f: progress("Watching", f))
        smooth = np.ones(3) / 3
        m = np.stack([_squash(np.convolve(raw[:, j], smooth, "same"), 6) for j in range(raw.shape[1])], 1)
        pitch = m[:, 0]
        if zones:
            goal, which = m[:, 1:].max(axis=1), m[:, 1:].argmax(axis=1)
        else:
            goal = pitch * 0.6
    a = _look_ahead(loud, 1, int(5 / STEP))
    w = _look_ahead(whistle, 1, int(6 / STEP))
    curve = np.array([final_score([goal[i], pitch[i], a[i], w[i], 0, 0], weights=weights) for i in range(n)])

    limit = max(4, round(MAX_SUGGESTIONS * info["duration"] / 600))
    # The look-ahead makes plateaus; prefer the busiest instant inside one.
    rank, order = curve + 0.02 * goal + 0.01 * loud, []
    for i in np.argsort(-rank):
        if curve[i] < MIN_SCORE * 0.75 or len(order) >= limit:
            break
        if all(abs(i - j) * STEP >= MIN_GAP for j in order):
            order.append(int(i))

    det = Detector() if zones and order and MODEL.exists() else None
    found = []
    for c, i in enumerate(order):
        progress("Checking goals", c / len(order))
        t, players, ball = i * STEP, 0.0, 0.0
        if det:
            res = [det(f) for f in goal_area_frames(path, t, zones[int(which[i])])]
            if res:
                players = min(max(r[0] for r in res) / 8, 1.0)
                ball = min(max(r[1] for r in res) / 0.5, 1.0)
        feats = [float(goal[i]), float(pitch[i]), float(a[i]), float(w[i]), players, ball]
        s = final_score(feats, learned, weights)
        if s >= MIN_SCORE:
            found.append({"t": t, "score": round(s, 3), "feats": [round(v, 3) for v in feats]})
    # Real matches stay far below the limit. Loud peaks all the way through mean music, not a crowd.
    if by_sound and info["duration"] >= 300 and len(found) >= limit:
        raise RuntimeError("The sound looks like music, so goals cannot be heard.")
    return {"duration": info["duration"], "curve": [round(float(v), 3) for v in curve],
            "moments": sorted(drop_replays(path, found), key=lambda d: d["t"])}
