# GoalCut

GoalCut finds key moments in football videos, lets you confirm each one with a single key, and exports clips or one joined reel. It runs on your Windows PC with no GPU, no Docker and no upload.

**Status:** version 0.1. `start.bat` and both tests run on Windows 11. On 8 real matches (114 minutes, moving camera, found by sound) it suggested all 21 goals among 44 suggestions. Recordings with music over them do not work; see [section 14](#14-known-limits-and-next-steps).

## Contents

1. [Install](#1-install)
2. [Use](#2-use)
3. [Shortcuts](#3-shortcuts)
4. [Settings](#4-settings)
5. [Troubleshooting](#5-troubleshooting)
6. [Tech stack](#6-tech-stack)
7. [Architecture](#7-architecture)
8. [How detection works](#8-how-detection-works)
9. [Data storage](#9-data-storage)
10. [API](#10-api)
11. [Export format](#11-export-format)
12. [Security and privacy](#12-security-and-privacy)
13. [Development](#13-development)
14. [Known limits and next steps](#14-known-limits-and-next-steps)

---

# User guide

## 1. Install

**You need:** Windows 10 or 11, 8 GB of memory, about 600 MB of disk space, and internet for the first start only.

1. Install Python 3.12, 3.13 or 3.14 from [python.org](https://www.python.org/downloads/).
2. Unzip GoalCut to a normal folder, for example `D:\Apps\goalcut`. Do not run it from inside the zip.
3. Double-click `start.bat`. The first start creates a `.venv` folder and installs the libraries.
4. Your browser opens at `http://127.0.0.1:8000`. GoalCut uses 127.0.0.1 because it avoids a short connection delay. `http://localhost:8000` also works.

Keep the black window open while you work. Close it to stop GoalCut.

**Manual start**, if you prefer a terminal:

```bat
cd D:\Apps\goalcut
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Add `--no-browser` to the last line to stop the browser from opening by itself. `start.bat` passes its arguments on, so `start.bat --no-browser` works too.

**Remove it:** delete the GoalCut folder. Your videos and `highlights` folders are not touched.

## 2. Use

1. **Open a folder.** Press the folder button at the top, then **Browse**, or paste a path and press **Open folder**. GoalCut reads videos directly in that folder, not in subfolders.
2. **Mark the goals, if the camera stays still.** If it pans or zooms, skip this step: GoalCut then looks for loud moments instead. Open one video, press **Mark goals** and drag a box around each goal. Press **Save for whole folder**, or **Save for this video** if the camera stood somewhere else that day.
3. **Find moments.** Press **Find moments in all**. Videos are processed one at a time, and you can review finished ones meanwhile.
4. **Review.** Press `Y` to keep or `N` to reject. To keep and label in one step, press `G`, `S`, `V` or `K`. Each moment in the list on the right is a picture from the match. The timeline shows the clips, the picture and the sound; the blue line over the sound is how likely a moment is.
5. **Add what it missed.** Press the same keys at any point in the video. The clip covers 8 seconds before to 4 seconds after.
6. **Adjust the clip.** With a moment selected, drag the two white ends on the timeline (press `Z` to zoom in first), or type a start or end time (`65`, `1:05` or `1:05.5`). Press `[` or `]` to set the start or end to the current time. A clip is at least 1 second long.
7. **Export.** Choose separate clips, one reel, or both. Separate clips can be cut at the exact time or copied at original quality (see section 11). Files go to a `highlights` folder beside your videos.

**Drawing good goal boxes:** include the goal, the goal area and a little space in front. A box over half the pitch reacts to ordinary play and gives more false alarms.

**Supported files:** MP4, MOV, MKV, AVI, M4V, MTS, M2TS, TS, WebM, WMV and 3GP. If your browser cannot play one, GoalCut makes a small preview copy. Detection and export still use the original.

## 3. Shortcuts

| Key | Action |
|---|---|
| `Space` | Play or pause |
| `J` / `L` | Slower / faster, from 0.5x to 4x |
| `Left` / `Right` | Jump 5 seconds, or 1 second with `Shift` |
| `Up` / `Down` | Previous / next moment |
| `Y` / `N` | Keep / reject, then go to the next suggestion |
| `G` / `S` / `V` / `K` | Goal / shot / save / skill |
| `[` / `]` | Set the clip start / end to the current time |
| `Z` | Zoom the timeline to the clip, or back to the whole match |
| `Left` / `Right` with a handle focused | Move that clip handle 0.1 s, or 1 s with `Shift` |
| `Delete` | Remove a moment you tagged yourself |

## 4. Settings

In the app, open **Shortcuts** to change the seconds before and after a tag. The change applies to new moments only.

The other settings are constants in the code. Restart GoalCut after changing one.

| Setting | File | Default | Effect |
|---|---|---|---|
| `MIN_SCORE` | `analyze.py` | 0.28 | Lower shows more suggestions; higher shows fewer |
| `MAX_SUGGESTIONS` | `analyze.py` | 14 | Limit per 10 minutes of video |
| `MIN_GAP` | `analyze.py` | 10.0 | Minimum seconds between suggestions |
| `DEFAULT_WEIGHTS` | `analyze.py` | see section 8 | How much each signal counts |
| `PORT` | `app.py` | 8000 | Local web port |

The app is always dark, so the match picture stands out.

## 5. Troubleshooting

| Problem | What to do |
|---|---|
| "Python was not found" | Install Python from python.org, then run `start.bat` again |
| Installation fails | Check the internet connection, delete `.venv`, run `start.bat` again |
| It stopped working after moving the folder | Delete `.venv` and run `start.bat` again; it stores fixed paths |
| Port 8000 is in use | Close the other program, or change `PORT` in `app.py` |
| New videos do not appear | Press the folder button, then **Open folder** again |
| "The sound looks like music" | The recording has music over it, so cheers cannot be heard. Tag by hand with `G`, `S`, `V` and `K` |
| Goals are missed | Redraw the goal boxes closer to the goal, then lower `MIN_SCORE` to 0.22 and run **Find moments** again |
| Too many false alarms | Make the boxes smaller, reject with `N`, or raise `MIN_SCORE` |
| Camera was nudged during the match | Redraw the boxes and use **Save for this video** |
| Camera pans or zooms all the time | Do not mark goals. If you already did, press **Mark goals**, **Clear**, then save |
| You want a clean start | Close GoalCut and delete the `data` folder. This erases all tags and answers, not your videos |

---

# Technical specification

## 6. Tech stack

| Part | Choice | Version tested |
|---|---|---|
| Runtime | Python in a local `.venv` | 3.14 |
| Server | FastAPI, Uvicorn, Starlette | 0.168.4, 0.58.0, 1.11.2 |
| UI | One HTML file, plain JavaScript, no build step | none |
| Video decode and cutting | FFmpeg from `imageio-ffmpeg` | 0.8.2 |
| Motion analysis | OpenCV, NumPy | 5.1.0, 2.5.5 |
| Object detection | YOLOX-S on ONNX Runtime, CPU | 1.32.0 |
| Storage | SQLite | built into Python |

`requirements.txt` sets minimum versions, so a new install may pick newer ones. The reasons behind each choice are in [docs/STACK.md](docs/STACK.md).

## 7. Architecture

```mermaid
flowchart TD
    UI["Browser UI<br>static/index.html"] -->|"HTTP on 127.0.0.1:8000"| API["FastAPI server<br>app.py"]
    API --> DB[("SQLite<br>data/goalcut.db")]
    API --> Q["Analysis worker<br>one video at a time"]
    API --> X["Export thread"]
    Q --> A["Detection<br>analyze.py"]
    A --> F["FFmpeg"]
    A --> M["YOLOX-S model"]
    X --> F
```

| Path | Role |
|---|---|
| `start.bat` | First-run install and launch |
| `app.py` | API, job queue, storage, export |
| `analyze.py` | Detection only; no web or database code |
| `static/index.html` | The whole UI |
| `models/yolox_s.onnx` | Object detection model |
| `tests/` | Sample match with known events, and its test |
| `docs/` | Stack reasoning and the agent build specification |
| `data/` | Database and previews, created at run time |

## 8. How detection works

**With goal boxes (camera stays still):**

A fixed camera means the goals never move in the frame, so motion inside a goal box is a strong and cheap signal. The slower AI model runs only on the few seconds that already look promising.

1. **Sound.** Audio is reduced to 16 kHz mono. Each half second is compared with the 60 seconds around it, so 12 dB above normal counts as full loudness. A separate check looks for a whistle: a narrow tone between 2.0 and 4.6 kHz.
2. **Motion.** Video is reduced to 480x270 grey at 4 frames per second. Changes against the background and the previous frame are measured in each goal box and over the whole pitch. Frames where over 35% of the picture changes are treated as a camera bump and skipped.
3. **Normalising.** Each motion signal is scaled from 0 to 1 against that video's own typical level.
4. **Timing.** A cheer up to 5 seconds later, or a whistle up to 6 seconds later, counts toward the action before it.
5. **Candidates.** The highest scores are picked, at least 10 seconds apart.
6. **AI check.** YOLOX-S looks at a full-resolution crop around the busier goal, one frame per second for 7 seconds, and counts people and looks for the ball.
7. **Final score.** Candidates scoring 0.28 or above become suggestions.

| Signal | Weight |
|---|---|
| Motion at goal | 0.42 |
| Loudness | 0.28 |
| Players at goal | 0.10 |
| Ball at goal | 0.08 |
| Whistle | 0.07 |
| Motion over the pitch | 0.05 |

A bonus of 0.20 x goal motion x loudness is added when both happen together, and the total is capped at 1.

**Without goal boxes**, sound decides: the score is loudness plus 0.07 x whistle, and the picture is not analysed. A panning camera moves the whole frame, which hides real movement. This takes about a second per match, but it cannot find a quiet chance, and a replay with a cheer in it is suggested again. If the video has no sound either, whole-pitch motion is used at 60%, and results are weak.

**Learning from you.** After at least 8 kept and 8 rejected suggestions, a small logistic regression is fitted to your answers. New scores then use 40% fixed weights and 60% learned weights. Moments you tag by hand are not used for learning.

**Speed.** A 10-minute 720p synthetic video took 15 seconds on 2 cloud CPU cores. YOLOX-S took about 240 ms per frame. Expect longer for 1080p or HEVC.

## 9. Data storage

Everything is in `data/goalcut.db`.

| Table | Fields |
|---|---|
| `video` | id, path, folder, name, status, error, duration, curve, zones, reviewed |
| `moment` | id, video_id, t, start, stop, kind, source, status, score, feats |
| `setting` | k, v |

| Field | Values |
|---|---|
| `video.status` | new, queued, working, ready, failed |
| `moment.kind` | goal, shot, save, skill, moment (unsorted) |
| `moment.source` | auto, manual |
| `moment.status` | new, kept, rejected |

- Times are in seconds. Goal boxes are stored as fractions of the frame, so they work at any resolution.
- Running detection again replaces only suggestions you have not reviewed.
- If GoalCut closes during detection, that video returns to "Not checked yet".
- If a video file is gone when you open its folder again, its entry and moments are removed.

## 10. API

Every request except `GET` needs the header `X-GoalCut: 1` and, where it has a body, JSON.

| Method and path | Body | Purpose |
|---|---|---|
| `GET /api/state` | | Videos, progress and export status |
| `POST /api/browse` | `{}` | Open the folder picker |
| `POST /api/folder` | `{folder}` | Load a folder |
| `GET /api/video/{id}` | | Moments, score curve and goal boxes |
| `GET /api/video/{id}/file` | | Stream the video; add `?preview=1` for the preview copy |
| `GET /api/video/{id}/thumb?t=seconds` | | One small JPEG frame at `t` seconds |
| `GET /api/video/{id}/wave` | | The soundtrack as one PNG; 404 when the video is silent |
| `POST /api/video/{id}/preview` | | Create the preview copy |
| `POST /api/video/{id}/zones` | `{zones: [{x,y,w,h}], scope}` | Save up to two goal boxes; scope is `video` or `folder` |
| `POST /api/video/{id}/moment` | `{t, kind}` | Add a manual tag |
| `POST /api/video/{id}/reviewed` | `{value}` | Mark a video as reviewed; the UI does not use this yet |
| `PATCH /api/moment/{id}` | `{start, stop, kind, status}`, any of them | Edit a moment |
| `DELETE /api/moment/{id}` | | Delete a manual tag |
| `POST /api/analyze` | `{ids}` | Queue videos for detection |
| `POST /api/pad` | `{before, after}` | Clip padding, 1 to 60 seconds |
| `POST /api/export` | `{video_id, kinds, clips, reel, fast}` | Start an export; leave out `video_id` for the whole folder. `fast`: `true` for original quality, `false` for 1080p MP4 |

Example from PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/analyze -Method Post `
  -Headers @{ "X-GoalCut" = "1" } -ContentType "application/json" -Body '{"ids":[1,2]}'
```

## 11. Export format

| Item | Value |
|---|---|
| Video | H.264, 1920x1080, 30 fps, CRF 20 |
| Audio | AAC, 48 kHz stereo, 160 kbit/s |
| Clip name | `match_a_01m05s_goal.mp4`, or the source's extension in original quality mode |
| Reel name | `reel_001.mp4`, numbered so older reels are kept |

- Separate clips have two modes. **1080p MP4, cut at the exact time** is the default and re-encodes, which makes cuts frame-accurate and lets clips from different cameras join into one reel. **Original quality, much faster** copies the stream: there is no quality loss, and the source's format and file extension are kept. It can start a few seconds early, because it begins at the keyframe before the start.
- The joined reel is always re-encoded.
- Re-encoded output pads other picture shapes, not stretches them. Silent videos get a silent audio track.
- Exporting the same moment again replaces its clip. If two clips in one export would get the same name, the second gets ` (2)`.
- Source videos are never changed.

## 12. Security and privacy

- The server listens on `127.0.0.1` only, so other devices cannot reach it.
- Requests with a foreign `Host` or `Origin` are refused. This blocks DNS rebinding and other websites open in your browser.
- API requests that the browser labels as coming from another site (`Sec-Fetch-Site`) are refused. This also covers images and video embedded by other sites.
- Writes also need the `X-GoalCut` header.
- Videos are requested by id, never by file path.
- There is no telemetry. GoalCut makes no outbound request after installation.
- There is no login, and the database is not encrypted. Anyone using your Windows account can open both.

## 13. Development

Run the detection test:

```bat
.venv\Scripts\python.exe tests\test_detection.py
```

It analyses the two-minute sample match and passes when all 4 known events are found with no more than 7 suggestions.

Run the app test. It starts the real server in a temporary folder and covers acceptance tests 2 to 6 in [docs/SPEC.md](docs/SPEC.md) section 11. It uses the `GOALCUT_DATA` environment variable to move the data folder there.

```bat
.venv\Scripts\python.exe tests\test_app.py
```

| To change | Start in |
|---|---|
| A detection signal or weight | `final_score` and `analyze` in `analyze.py` |
| A new moment type | `KINDS` in `app.py`, plus `KINDS`, the tag button and the key in `static/index.html` |
| Clip quality or size | `cut` in `app.py` |
| Screen layout or keys | `static/index.html` |

**Using a coding agent:** open this folder and tell it to follow `CLAUDE.md` or `AGENTS.md`. Both point to [docs/SPEC.md](docs/SPEC.md), which holds the phases, acceptance tests and working rules.

> Read docs/SPEC.md. Run the acceptance tests in section 11 on this Windows PC, fix what fails, and stop for my approval at the phase 2 gate.

## 14. Known limits and next steps

- A loud near miss can score as high as a goal, so you choose the label.
- The ball is tiny in a wide shot and is often not detected. Motion and sound do most of the work.
- Corners and goal kicks can look like chances.
- Goals nobody cheers are missed when the camera moves, because only sound is used there. So are chances that are not goals.
- Music over a recording hides the cheers. GoalCut says so and leaves that video for tagging by hand.
- About half of the suggestions are not goals. Most are replays.
- With one goal in view, the other half needs tagging by hand.

**Next:** review a full folder and see whether it takes under 2 minutes per 10-minute video. Per-match results are in [docs/SPEC.md](docs/SPEC.md) section 5.

## Licences

YOLOX-S and OpenCV are Apache-2.0. FastAPI and ONNX Runtime are MIT. The bundled FFmpeg build includes x264 and is GPL: fine for private use, but review it before giving the app to others.
