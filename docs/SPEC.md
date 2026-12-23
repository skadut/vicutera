# GoalCut build specification

Version 0.1, 23 December 2026. Private, local football highlight cutter.

## 1. Purpose

You have many match videos of about 10 minutes each. GoalCut finds likely key moments, lets you accept or reject each with one key, and exports clips and a joined reel.

**In scope:** Windows, fixed camera (goal boxes) or moving camera (sound only), CPU only, one user, fully local.

**Out of scope for now:** live capture, tracking the goals or the ball with a moving camera, player identification, accounts, cloud, and automatic publishing without review.

**Principle:** the app suggests, you decide. It should show a few false alarms rather than miss a goal.

## 2. User flow

1. Double-click `start.bat`. The browser opens at `http://127.0.0.1:8000`.
2. Open a folder of videos.
3. Mark the two goals once. The boxes apply to the whole folder, or to one video if the camera moved.
4. Press **Find moments in all**. Videos are processed one after another.
5. Review: `Y` keeps, `N` rejects, `G` `S` `V` `K` keep it as goal, shot, save or skill.
6. Tag anything the app missed with the same keys.
7. Export separate clips, one joined reel, or both, into a `highlights` folder beside the videos.

## 3. Architecture

```
Browser UI (static/index.html)
      |  HTTP on 127.0.0.1:8000
FastAPI server (app.py) ---- SQLite (data/goalcut.db)
      |                \
analysis worker         export thread
(analyze.py, one        (FFmpeg cut, then join)
 video at a time)
      |
FFmpeg decode -> sound + motion -> candidates -> YOLOX check -> score
```

## 4. Repository

| Path | Role |
|---|---|
| `start.bat` | First-run install, then launch |
| `app.py` | API, job queue, storage, export |
| `analyze.py` | Detection only; no web or database code |
| `static/index.html` | Whole UI |
| `models/yolox_s.onnx` | Object detector |
| `tests/` | Sample match with known events, and its test |
| `data/` | Database and playback previews, created at run time |

## 5. Detection pipeline

All series use one point per 0.5 seconds.

| Step | Method | Key values |
|---|---|---|
| 1. Sound | Decode to 16 kHz mono; loudness above a rolling 60 s median | 12 dB above median = 1.0 |
| 2. Whistle | Share of energy in the 5 strongest bins between 2.0 and 4.6 kHz | Tone if above 45% |
| 3. Motion | 480x270 grey at 4 fps; background and frame differences, averaged per goal box and whole pitch | Thresholds 22 and 14 |
| 4. Camera bump guard | Skip a frame when over 35% of it changes | 0.35 |
| 5. Normalise | Distance above the video's own median, scaled by its typical spread | Clipped to 0..1 |
| 6. Look ahead | A cheer up to 5 s, or a whistle up to 6 s, after the action counts for it | 5 s, 6 s |
| 7. Candidates | Highest scores, at least 10 s apart | At most 14 per 10 minutes |
| 8. Object check | YOLOX-S on a full-resolution crop around the busier goal, 1 fps for 7 s | Person 0.35, ball 0.15 |
| 9. Final score | Weighted sum, plus a bonus when goal motion and cheer coincide | Show at 0.28 or above |

**Weights:** goal motion 0.42, pitch motion 0.05, loudness 0.28, whistle 0.07, players at goal 0.10, ball at goal 0.08. Bonus: 0.20 x goal motion x loudness.

**Without goal boxes:** when the video has sound, the score is 1.0 x loudness + 0.07 x whistle and motion is not analysed. The other steps are unchanged. Without sound, whole-pitch motion at 60% stands in for goal motion.

| Change on 23 December 2026 | Before | After |
|---|---|---|
| Real match, 12:52, 1080p, panning camera, no boxes: goals suggested | 0 of 3 (0 suggestions) | 3 of 3 (6 suggestions) |
| Same match: analysis time | 65 s | 1 s |
| Sample match with goal boxes | 4 of 4, 4 suggestions | unchanged |

Checked on 24 December 2026 against the scoreboard in every match, with unchanged weights. All use a moving camera and no goal boxes:

| Match | Goals suggested | Suggestions |
|---|---|---|
| GAME 2 | 2 of 2 | 4 |
| GAME 4 | 3 of 3 | 6 |
| GAME 5 | 2 of 2 | 4 |
| GAME 6 | 4 of 4 | 8 |
| GAME 8 | 4 of 4 | 8 |
| MATCH 2 | 1 of 1 | 3 |
| MATCH 5 | 3 of 3 | 6 |
| MATCH 8 | 2 of 2 | 5 |
| **Total, 114 minutes** | **21 of 21** | **44 (3.9 per 10 minutes)** |

Most of the other suggestions are replays. Goal boxes have not been checked on real footage, because no fixed-camera match was available.

**Music guard:** two more matches had music over the recording and filled the list with 27 and 28 useless suggestions. When sound alone is used, the video is at least 5 minutes long and the suggestion limit is reached, the video now fails with a message to tag by hand.

**Learning:** after 8 kept and 8 rejected suggestions, a logistic regression is fitted to those answers. New scores are then 40% fixed weights and 60% learned.

## 6. Data model

| Table | Fields |
|---|---|
| `video` | id, path (unique), folder, name, status, error, duration, curve, zones, reviewed |
| `moment` | id, video_id, t, start, stop, kind, source, status, score, feats |
| `setting` | k, v (open folder, clip padding, goal boxes per folder) |

- `video.status`: new, queued, working, ready, failed
- `moment.kind`: goal, shot, save, skill, moment
- `moment.source`: auto, manual
- `moment.status`: new, kept, rejected
- Goal boxes are fractions of the frame (x, y, w, h from 0 to 1), so they do not depend on resolution.

Running detection again replaces unreviewed suggestions only. Your decisions and tags stay.

## 7. API

| Method and path | Purpose |
|---|---|
| `GET /api/state` | Videos, progress, export status |
| `POST /api/browse` | Open the Windows folder picker |
| `POST /api/folder` | Load a folder |
| `GET /api/video/{id}` | Moments, score curve, goal boxes |
| `GET /api/video/{id}/file` | Stream the video with byte ranges |
| `GET /api/video/{id}/thumb?t=seconds` | One small JPEG frame at `t` seconds |
| `GET /api/video/{id}/wave` | The soundtrack as one PNG, scaled to its loudest point; 404 when silent |
| `POST /api/video/{id}/preview` | Make a playable copy when the browser cannot play the original |
| `POST /api/video/{id}/zones` | Save goal boxes; scope is `video` or `folder` |
| `POST /api/analyze` | Queue videos by id |
| `POST /api/video/{id}/moment` | Add a manual tag |
| `PATCH /api/moment/{id}` | Change start, stop, kind or status |
| `DELETE /api/moment/{id}` | Remove a manual tag |
| `POST /api/pad` | Seconds before and after a tag |
| `POST /api/export` | Start an export; `fast` is `true` for original quality (stream copy) or `false` for 1080p MP4 |

## 8. Export

- Separate clips have two modes. **1080p MP4, cut at the exact time** (default) re-encodes to H.264 and AAC at 1080p, 30 fps, CRF 20. Cuts are frame-accurate and clips from different cameras can be joined. **Original quality, much faster** stream-copies: no quality loss, the source's format and file extension are kept, and it can start a few seconds early because it begins at the keyframe before the start.
- The joined reel is always re-encoded.
- In re-encoded output, other aspect ratios are padded, not stretched. Silent videos get a silent audio track.
- Defaults are 8 seconds before the moment and 4 after.
- Source videos are never modified. Reels are numbered, not overwritten. A clip with the same video, time and type is replaced. If two clips in one export would get the same name, the second gets `" (2)"`.

## 9. Security and privacy

- The server binds to `127.0.0.1` only.
- The `Host` header must be `localhost` or `127.0.0.1`, which blocks DNS rebinding.
- Requests from another site's `Origin`, or labelled as cross-site by `Sec-Fetch-Site`, are refused. This also covers images and video embedded by other sites. Every write needs an `X-GoalCut` header.
- The browser asks for videos by id, never by file path.
- There is no telemetry and no outbound request after installation.

Any later phase must keep all five.

## 10. Phases and gates

| Phase | Work | Gate before moving on | State |
|---|---|---|---|
| 1. Tag and cut | Queue, player, tagging, export | Tag and export work on 3 of your own videos on Windows | Built, Windows check pending |
| 2. Suggestions | Sound, motion, YOLOX, review keys | On 5 real videos: at least 90% of goals suggested, at most 14 suggestions per 10 minutes | Measured: 21 of 21 goals in 8 matches, 3.9 suggestions per 10 minutes. Waiting for the owner's approval |
| 3. Tune | Adjust thresholds from your misses and rejections | Review takes under 2 minutes per 10-minute video | Not started |
| 4. Extend | Only what phase 3 shows is needed: a sound model, a goal and ball model trained on your pitch, Intel OpenVINO acceleration, slow-motion replays, score overlay | One measured improvement per addition | Not started |

## 11. Acceptance tests

1. `python tests/test_detection.py` passes: 4 of 4 known events found, with no more than 7 suggestions. It also checks that sound alone finds both goals.
2. A folder with spaces, brackets and non-English letters in file names loads, analyses and exports.
3. An HEVC or AVI file plays after preview conversion.
4. Clips from two videos with different resolutions join into one reel with working sound.
5. Stopping during analysis and restarting loses no reviewed moment.
6. A request with a foreign `Host` or `Origin` is refused.
7. With the internet disconnected after installation, everything still works.

Tests 2 to 6 are automated in `tests\test_app.py`, which starts the real server in a temporary folder. `GOALCUT_DATA` moves the data folder there. Run it with `.venv\Scripts\python.exe tests\test_app.py`.

## 12. Risks

| Risk | Effect | Response |
|---|---|---|
| Real matches tested so far all have a moving camera | Accuracy with goal boxes is only known on the sample match | Check the first fixed-camera match by hand |
| Music over the recording | Goals cannot be heard | The app says so; tag by hand |
| A loud near miss scores as high as a goal | The score cannot tell a goal from a shot | You label the type with one key; a goal-line model is a phase 4 option |
| Ball is tiny in a wide shot | Ball detection often fails | Low weight; motion and sound lead |
| Quiet pitch or strong wind | Sound signal is weak or false | Motion still works; learning lowers the weight |
| Camera nudged mid-match | Goal boxes drift | Redraw for that video |
| Corners and goal kicks look busy | False alarms | Reject with `N`; learning adapts |
| Only one goal in view | Half the signal is missing | Mark one box; tag the rest by hand |

## 13. Open decisions

1. **Shell:** decided: stay in the browser. The earlier Go and Wails video cutter in this repository was replaced by GoalCut, and its lossless cut, trim handles, filmstrip and typed times were carried over.
2. **Frontend:** keep one plain HTML file, or move to React, TypeScript, Vite and Zustand once the UI grows?
3. **Export:** decided: separate clips have two modes. The default re-encodes for accurate cuts. "Original quality, much faster" stream-copies and cuts at keyframes. The joined reel is always re-encoded.

Decision 2 is unchanged. Recommendation: leave it as it is until the phase 2 gate passes.

## 14. Instructions for the coding agent

1. Read this file, `docs/STACK.md`, `app.py` and `analyze.py` before changing anything.
2. The repository already implements phases 1 and 2. Extend it; do not rewrite it.
3. Start with section 11 on Windows and fix what fails.
4. Work one phase at a time and stop at each gate for the owner's approval.
5. Keep `analyze.py` free of web and database code.
6. Do not add cloud services, telemetry, Docker, PyTorch or a GPU requirement without approval.
7. Record any changed threshold or weight in section 5, with the measured result before and after.
8. Never modify or delete source videos.
