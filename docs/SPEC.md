# Vicutera build specification

Version 0.2, 27 December 2026. Private, local football highlight cutter.

## 1. Purpose

You have many match videos of about 10 minutes each. Vicutera finds likely key moments, lets you accept or reject each with one key, and exports clips and a joined reel.

**In scope:** Windows, fixed camera (goal boxes) or moving camera (sound only), CPU only, one user, fully local.

**Out of scope for now:** live capture, tracking the goals or the ball, recognising who a player is, accounts, cloud, and automatic publishing without review.

**Principle:** the app suggests, you decide. It should show a few false alarms rather than miss a goal.

## 2. User flow

1. Start Vicutera from the Start menu. It opens in its own window or in the browser, as chosen in the setup. For development, `start.bat` opens the browser at `http://127.0.0.1:8000`.
2. Open a folder of videos.
3. If the camera stays still, mark the two goals once. The boxes apply to the whole folder, or to one video if the camera stood somewhere else. If the camera moves, skip this step.
4. Press **Find moments in all**. Videos are processed one after another.
5. Review: `Y` keeps, `N` rejects, `G` `S` `V` `M` keep it as goal, shot, save or moment.
6. Tag anything the app missed with the same keys.
7. Set a clip's length on its card above Moments, or trim it: zoom the timeline with the mouse wheel, then drag its coloured ends.
8. Optional: write a note on a moment (`T`), or draw on a frozen picture of it or mark players that it then follows (`D`). In **Edit**, reorder, hide or trim the kept clips, add music or other sounds, and separate a clip's own sound to edit it alone.
9. Export separate clips, one joined reel, the edited reel, or all of them, into a `highlights` folder beside the videos.

## 3. Architecture

```
Browser UI (static/index.html)
      |  HTTP on 127.0.0.1:8000
FastAPI server (app.py) ---- SQLite (data/vicutera.db)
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
| `desktop.py` | Start of the installed program (see Desktop program) |
| `build.bat`, `installer.iss` | PyInstaller, a test of the result, then Inno Setup |
| `analyze.py` | Detection and following of players; no web or database code |
| `static/index.html` | The page: markup, style and script |
| `static/fonts/`, `static/icons/` | Sofia Sans, Semi Condensed and Extra Condensed (OFL), the four type icons, and the icons of Cut, Edit and sound |
| `static/logo.svg` | The logo, used by the app and the README |
| `README.md`, `docs/GUIDE.md` | Feature page, and the full manual with technical reference |
| `models/yolox_s.onnx` | Object detector |
| `models/replay/` | Grey pictures of REPLAY labels, at the size they have on a 960x540 frame |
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
| 10. Replays | Template match of the labels in `models/replay/` on the frame of each suggestion, at 960x540. A labelled suggestion is left out when an unlabelled one exists up to 30 s before it | Match at 0.65 |

**Weights:** goal motion 0.42, pitch motion 0.05, loudness 0.28, whistle 0.07, players at goal 0.10, ball at goal 0.08. Bonus: 0.20 x goal motion x loudness.

**Without goal boxes:** when the video has sound, the score is 1.0 x loudness + 0.07 x whistle and motion is not analysed. The other steps are unchanged. Without sound, whole-pitch motion at 60% stands in for goal motion.

| Change on 23 December 2026 | Before | After |
|---|---|---|
| Real match, 12:52, 1080p, panning camera, no boxes: goals suggested | 0 of 3 (0 suggestions) | 3 of 3 (6 suggestions) |
| Same match: analysis time | 65 s | 1 s |
| Sample match with goal boxes | 4 of 4, 4 suggestions | unchanged |

Checked on 24 December 2026 against the scoreboard in every match, with unchanged weights. All use a moving camera and no goal boxes:

| Match | Goals suggested | Suggestions (before step 10) |
|---|---|---|
| GAME 2 | 2 of 2 | 2 (4) |
| GAME 4 | 3 of 3 | 3 (6) |
| GAME 5 | 2 of 2 | 2 (4) |
| GAME 6 | 4 of 4 | 5 (8) |
| GAME 8 | 4 of 4 | 4 (8) |
| MATCH 2 | 1 of 1 | 1 (3) |
| MATCH 5 | 3 of 3 | 4 (6) |
| MATCH 8 | 2 of 2 | 2 (5) |
| **Total, 114 minutes** | **21 of 21** | **23, or 2.0 per 10 minutes (44, or 3.9)** |

**Replays:** 21 of the 44 suggestions show a REPLAY label, in two styles. On the frame of the suggestion itself, those score 0.83 to 1.00 and all others 0.48 or less. Frames 1.5 s away are not used: a replay can start that soon after its goal. The two label pictures were cut from these same recordings, so other broadcasters need their own.

**Goal boxes on real footage**, checked on 24 December 2026 with 10 clips of 4 minutes, one per match, from SoccerTrack v2 (4096x1080, fixed camera, CC BY 4.0). Both goals were marked. The set has no list of goals here, so the share of goals found is not known. Each suggestion was judged by eye from two pictures of each goal:

| Seen | Suggestions |
|---|---|
| A crowded goalmouth, a save or a corner | about 36 of 60 |
| Quiet play near a goal | about 15 |
| Only the goalkeeper, twice with a bus passing behind the goal | about 9 |

- Every clip reached its limit of 6 suggestions, so the score orders moments but does not leave many out. A still camera therefore gives more to reject than sound alone.
- 9 suggestions had one or two people in the goal area according to YOLOX. 8 were nothing, and 1 was a corner about to be taken. They are not filtered out, by decision: a penalty or a long shot shows the same picture, and a missed goal costs more than one press of `N`.
- In the night match YOLOX saw nobody in 3 of 6 suggestions, one of them real play. A count of 0 means nothing there.
- Time: 22 to 118 s for 4 minutes at 4096x1080. No threshold or weight was changed.

**Music guard:** two more matches had music over the recording and filled the list with 27 and 28 useless suggestions. When sound alone is used, the video is at least 5 minutes long and the suggestion limit is reached, the video now fails with a message to tag by hand.

**Learning:** after 8 kept and 8 rejected suggestions, a logistic regression is fitted to those answers. New scores are then 40% fixed weights and 60% learned.

## Following players

`follow` in `analyze.py` answers where up to 6 marked people are, 10 times per second (`TRACK`), for up to 20 seconds. It is used for drawings only and has no part in detection.

| Step | Method |
|---|---|
| Look | YOLOX-S on 640 px squares of the full picture, shared by marks that stand close |
| Camera | Optical flow of grass and lines between two looks, fitted with RANSAC. No fit means a cut to another picture, and everything ends there |
| Match | Place after camera movement and own speed, height, and shirt colours |
| Neighbours | Unmarked people close by are followed too, so each body has one owner and a mark does not jump to it |
| Lost | Up to 1 s hidden is bridged. After that the mark ends, and the page asks for a new click one second later (`askLost`). The path between is filled with height 0, which draws nothing |
| Everyone | With no points and 0 seconds: one picture in squares of 640 px, then of 1080 px for players close to the camera. About 1 s for 3 to 16 people in six pictures; two of 16 were on a wall behind the pitch |
| Stop | A new request ends the one before it, so closing the drawing leaves nothing running |

Checked by eye on 27 December 2026 with 4 or 5 marks over 5 s in four scenes: GAME 4 at 60 s and 112 s, GAME 6 at 85 s, MATCH 5 at 200 s. Every mark was on its player in every sampled picture, until the player left the picture, was hidden for over a second, or the recording cut to a replay. Each took 14 to 24 s. A crowded goalmouth is harder and was not part of it.

## Screen and timeline

- Always dark, in neutral charcoal. Matches on the left, player in the middle, the selected moment on a card above the list of moments on the right, timeline along the bottom. The card holds everything about one moment: length, note, Reject and Keep. Its outline has the colour of the type, and the card fills with it when the moment is kept.
- Every button is a key: it has a height, goes down when pressed and stays down while it is on. Only the face moves; the box of a key never changes size.
- Each match in the list has one mark per moment in time order, filled when kept and outlined when still to review. They come from `GET /api/report` and the counts in `GET /api/state`; for the open match, from its own moments.
- Play and Export are chalk. Each type has one colour: Goal yellow, Shot orange, Save blue, Moment purple. Green means kept, and nothing else.
- Fonts are Sofia Sans, Semi Condensed for the interface and Extra Condensed for clocks, counts and card titles, self-hosted. No build step and no outside request.
- A match named `GAME 2 KUNING VS HITAM` shows as "Kuning vs Hitam", with the two kit colours on the edge of its row and "Game 2, 4 to review".
- Panes are sized by the window, never by their content, so nothing moves when text or state changes. Keep it that way.
- The wheel zooms the timeline at the cursor, from the whole match to 2 seconds. `Shift` + wheel moves it. `+` and `-` zoom, and `Z` switches between the clip and the whole match. There is no zoom slider. A clip end held at the edge scrolls the timeline.
- Trim by dragging the coloured ends of the selected clip. The clip start and end fields can also be typed.
- Selecting a moment moves the playhead to its tag. Play then runs that clip from its start and stops at its end. Keep or Reject goes to the first moment still to review.
- `G`, `S`, `V` or `M`: on a selected suggestion still to review, with the playhead inside its clip, keeps it as that type. With the playhead exactly on a selected moment's tag, changes its type. Anywhere else, adds a kept moment at the playhead. Suggestions arrive as Moment until given a type.
- While dragging, the player loads one frame at a time and then jumps to the newest position (`scrub` in `static/index.html`). Setting a new time on every mouse move cancels the frame being loaded, and nothing shows until the mouse stops.

Measured in Chrome on 24 December 2026, 1080p at 60 fps: about 10 pictures per second with a keyframe every 2.5 s (GAME 8), and 19 to 27 with a keyframe every second (MATCH 5).

## Edit tab

- Same grid as Cut: sounds on the left, preview in the middle, the reel on the right under a card for the selected clip (text, Earlier, Later, Hide), its timeline along the bottom. It holds every kept moment of the folder. Trimming a clip here changes the moment, so Cut shows the same edges. Everything else about a moment is changed in Cut.
- Depth has one meaning: what can be pressed is raised, what holds a choice or a time is sunk, and each panel is a card on a darker base. Added sounds are grey, since each type owns a colour; a separated sound has the colour of its clip.
- The preview plays the source videos directly. Two players take turns: one shows the clip, the other waits at the start of the next. Sounds follow the picture and pause while it loads. Small drift is corrected with a playback rate of up to 4% more or less, and a sound that is 0.25 s off jumps. Only sounds near the playhead have a player. The export is exact. Measured: 30.3 s for a 30 s reel of 6 clips from 4 videos.
- A sound plays for `min(len, dur - skip, reel length - at)` seconds. `spot` in `static/index.html` and `placed_sounds` in `app.py` must keep the same rule, and the same 2 second fade.
- A separated sound is `{id, clip, shift, skip, len, vol, fade}`, and its moment is listed in `muted`. It starts at `clip's place in the reel + skip - clip.start + shift`, so with `shift` 0 it is in step with the picture after any trim or reorder. When its moment is no longer kept, the entry is stored but not played, and returns with the moment.
- A slow replay is an extra part after its clip (`slow` lists the moments): the same start and stop, half speed (`SLOW`), silent, without the drawing. `reel` in `static/index.html` and `start_export` in `app.py` must keep the same rule. It is not counted as a clip, and a separated sound is placed from the clip, not from its replay.
- **Fade to black between clips** (`fade`): 0.25 s out and 0.25 s in (`DIP`) at every place where two parts meet, for the picture and the sound of the clips. Added and separated sounds are left alone. It is a dip and not a crossfade, because an overlap would shorten the reel and move every sound after it. The page shows it while playing only, so a paused first frame stays visible.
- The timeline zooms like the one in Cut, from the whole reel to 0.5 seconds. Start and End take milliseconds. While the left end of a clip is dragged, the view moves with it, so the end stays under the cursor.
- **Text on a clip** (`text`, by moment id, up to 80 characters) shows for the first 3 seconds (`SAY`) and not in a slow replay. The page paints it as a PNG in the shape of the export and sends it along (`texts`), so preview and file look the same. Notes are never used for it.
- **Lower the music under cheers** (`duck`): the sound of the match pushes added music down (`DUCK`, FFmpeg `sidechaincompress`). The preview copies this with an analyser. Measured on 8 matches after levelling: play near -25 dB, goals at -14 to -17. Music under play stays as it is, and drops 5 to 12 dB under a cheer.
- **Undo and redo** live in the page: a copy of the edit before each change, cleared when the Edit tab is opened again. Steps are merged only while an arrow key is held. Undoing a trim gives back the automatic length. The server keeps the last 50 removed sounds in `gone`, so an undone removal finds its file.
- One thing is selected at a time: a clip or a sound. Sounds that do not overlap share a row.
- Every change saves only the part it touched.

## Notes

Each moment has one note of up to 500 characters, edited on the card of the moment in Cut and shown in both lists. It saves 0.6 s after typing stops and when the field is left. A suggestion with a note is not replaced when detection runs again. Letter shortcuts do nothing while typing.

## Drawings

- One per moment: a second in the video, 1 to 10 seconds to hold (0 is allowed when it has only players), and arrows, circles and free lines as fractions of the picture. While drawing, everything else on the page is locked, so nothing can move the picture.
- It counts only while its second lies inside the clip. The clip is then longer by the hold time, in Cut, in the reel and in every export.
- Two clocks: time in the recording, and time including the freeze. `held` and `unheld` translate, with the same rule in `static/index.html` and `app.py`. A separated sound is stored on the second clock and moves along when the drawing changes (`retime_sounds`).
- The clip's sound is silent during the freeze. Added sounds play on.
- The page paints the PNG that the export lays over the video, so the preview and the file look the same.
- In an original-quality export, a clip with a drawing is still encoded in 1080p.
- **Players** are shapes `{k: 'player', c, name, p, path}`; `path` holds `[x, y, height]` per tenth of a second from the drawn picture on, with height 0 while out of sight. `link` joins them, and `follow` is the time that was asked for. The video stands still for the hold, if any, with everything drawn; then arrows and circles go and the marks move along. `moving` in `app.py` and `moves` in `static/index.html` must agree on how long.
- The page paints the moving marks as one 1920x1080 PNG per frame at 30 fps and sends them after saving. The server keeps them as `data/moving-<moment id>.mkv` and lays that over the clip. A file that no longer has a drawing is removed at the next start.
- Paths are sampled from `fps=30`, the same frames as the export. Sampling at 10 fps directly put the rings ahead of the feet in fast pans.
- Marks do not show in a slow replay.

## Desktop program

- `desktop.py` runs the same server and page. The window is pywebview on WebView2; `--browser`, or a PC without WebView2, uses the browser.
- It listens on port 47816, so it can run beside `start.bat` and its browser storage stays its own. The port is taken before slow imports. A second start finds it taken, calls `POST /api/show` and ends.
- Data is in `%LOCALAPPDATA%\Vicutera`, with `log.txt`. `VICUTERA_DATA` overrides it.
- The X calls `leave()` in the page: it saves what is being typed, asks when an export or a search runs, then quits.
- `app.py` opens file windows as `python -c ...`. In the installed program `sys.executable` is Vicutera itself, so `desktop.py` runs `-c` too.
- Setup installs for one user, without an administrator, and removes the old `_internal` folder before an update. `AppMutex` makes it wait until Vicutera is closed. Removing the program leaves the data.
- `tests/test_desktop.py` drives the built program in both modes: second start, detection with the model, export, exit.

## Report tab

Kept moments of the folder, and suggestions with a note or a drawing. Counts per match hold kept moments only. Each match has a strip with its kept moments at their time; all strips share one scale, the longest match. Search needs every typed word to be in the note, file name, type or time. The print version is the same page with print styles: dark on white, no controls. Notes are never put on a video; an export adds text only when asked: the time in the recording, or what was typed as text on a clip.

## Export window

Choices on the left, their result on the right: a real frame of the first clip in the chosen shape, a strip of the clips in order, their number, their total length and the files. While an export runs, finished clips are filled, the others outlined, and the picture is that of the clip being cut. The counts come from `GET /api/report`, asked for after pending changes are saved. A type with nothing kept is dimmed. Export is off, with the reason shown, when nothing would come out. The result of the last export shows until a choice changes or the window is opened again. In Edit only the right side is shown.

## Clip length

The first of these that is set: edges trimmed by hand, the moment's own length, the auto length of its type.

| Rule | Value |
|---|---|
| Default auto lengths | Goal 5, Shot 8, Save 3, Moment 4 seconds |
| Auto length range | 1 to 20 s, whole seconds, one set per folder, set with **Auto lengths** beside **Zoom to clip** |
| Own length range | 0.5 to 20 s, decimals allowed, set on the card of the selected moment; **Reset** returns to the auto length |
| Shortest clip | 0.5 s |
| Placement | 60% before the tag, 40% after, shifted to stay inside the video |

Changing an auto length moves every clip of that type at once, in every match of the folder, kept ones included, except moments with an own length or a hand trim.

## 6. Data model

| Table | Fields |
|---|---|
| `video` | id, path (unique), folder, name, status, error, duration, curve, zones, reviewed, loud, size |
| `moment` | id, video_id, t, start, stop, len, kind, source, status, score, feats, note, draw, png |
| `setting` | k, v (open folder, `lengths:<folder>`, goal boxes per folder, `edit:<folder>`). The older shared `lengths` is only a starting point |

- `video.status`: new, queued, working, ready, failed
- `moment.kind`: goal, shot, save, moment
- `video.loud`: loudness of the whole video in LUFS, or empty until it is needed. Detection clears it.
- `video.size`: bytes. When a folder is opened, a file with a new name and a known size is the renamed video and keeps its moments; a known name with another size is a replaced file and has to be checked again. A missing video keeps its row while it has kept, rejected, noted or drawn moments.
- A renamed or moved folder keeps its project: when a folder that was never opened holds at least half of the videos of a project whose folder is gone, by size, its rows and settings move along (`move_project`), with music kept inside the folder.
- `moment.len`: own length, or empty. `start` and `stop` hold hand-trimmed edges only.
- `moment.source`: auto, manual
- `moment.status`: new, kept, rejected
- Goal boxes are fractions of the frame (x, y, w, h from 0 to 1), so they do not depend on resolution.

Running detection again replaces unreviewed suggestions without a note or drawing only. Your decisions, tags and notes stay.

An older database is upgraded at first start: the `len`, `note`, `draw`, `png`, `loud` and `size` columns are added, `skill` moments become `moment`, and clips that were never trimmed take the new auto lengths.

## 7. API

| Method and path | Purpose |
|---|---|
| `GET /api/state` | Videos, progress, export status, `lengths` |
| `POST /api/browse` | Open the Windows folder picker |
| `GET /api/folders` | Folders opened so far, with counts |
| `POST /api/folder` | Load a folder |
| `POST /api/quit` | Stop the program with exit code 0, so `start.bat` closes its window |
| `GET /api/video/{id}` | Moments (with `len`, `note` and `draw`; `start` and `stop` null unless trimmed by hand), score curve, goal boxes |
| `GET /api/video/{id}/file` | Stream the video with byte ranges |
| `GET /api/video/{id}/thumb?t=seconds` | One small JPEG frame at `t` seconds; `big=1` for a larger one |
| `GET /api/report` | Kept moments of the folder, and suggestions with a note or a drawing |
| `GET /api/video/{id}/wave` | The soundtrack as one PNG, scaled to its loudest point; 404 when silent |
| `POST /api/video/{id}/preview` | Make a playable copy when the browser cannot play the original |
| `POST /api/video/{id}/zones` | Save goal boxes; scope is `video` or `folder` |
| `POST /api/analyze` | Queue videos by id |
| `POST /api/video/{id}/follow` | Follow people from `{t, seconds, points}`; 0 seconds only finds them, and with no points everyone. One at a time, the newest wins |
| `POST /api/moment/{id}/moving` | Raw PNG pictures of the marks that move, 30 per second |
| `POST /api/video/{id}/moment` | Add a manual tag |
| `PATCH /api/moment/{id}` | Change `kind`, `status`, `note`, `draw` (null removes it), `len` (number, or null to reset), or `start` and `stop` together |
| `DELETE /api/moment/{id}` | Remove a manual tag |
| `POST /api/lengths` | Auto lengths `{goal, shot, save, moment}` of the open folder |
| `GET /api/edit` | The edited reel: clips in order, match volume, sounds with `missing` |
| `POST /api/edit` | Save any of `order`, `hidden`, `muted`, `slow`, `text`, `fade`, `duck`, `game`, `audio`. A sound left out of `audio` is removed, and returns when its id is sent again; paths are ignored |
| `POST /api/edit/audio` | Add a sound through the Windows file dialog, or from `path`; `clip` separates the sound of that moment |
| `GET /api/edit/audio/{id}/file`, `.../wave` | Stream a sound, or its waveform as one PNG; `t` and `dt` pick a part of it |
| `GET /static/...` | Fonts, icons and logo |
| `POST /api/export` | Start an export; `fast` is `true` for original quality (stream copy) or `false` for 1080p MP4. `edit: true` exports the edited reel, with `texts` as PNGs by moment id and `timeline: true` for the XML file; `stamp: true` shows the time in the recording, and `vertical: true` makes 1080x1920; both need 1080p, so they switch `fast` off |
| `POST /api/export/stop` | Stop after the clip in work. Finished separate clips stay, an unfinished reel is not written |
| `POST /api/export/open` | Show the folder of the last export in File Explorer. The page cannot choose the folder |

## 8. Export

- Two quality modes cover separate clips and the joined reel. **1080p MP4, cut at the exact time** (default) re-encodes to H.264 and AAC at 1080p, 30 fps, CRF 20. Cuts are frame-accurate and clips from different cameras can be joined. **Original, much faster** stream-copies: no quality loss, the source's format and file extension are kept, and it can start a few seconds early because it begins at the keyframe before the start.
- An original-quality reel is joined by stream copy only when every part has the same `join_key` (stream parameters and decoder setup). Otherwise it is re-encoded and the message says so.
- The edited reel (`edit_NNN.mp4`) always uses exact cuts, then mixes the sounds and copies the picture.
- **Timeline file** (`timeline_xml`): Final Cut Pro 7 XML (xmeml 4) beside the reel, `edit_NNN.xml`. Clips and sounds point to the original files with their gain, at most +12 dB; a freeze and a slow replay are cut from the finished reel. Left out: text, fades, lowering of music. Not made for vertical. FilmCraft's importer read it without a warning, and 20 picture and 36 sound items matched the reel within one frame. Not opened in Premiere or Resolve.
- **Even loudness:** each match gets one gain that brings it to -20 LUFS (EBU R128, whole video), at most +20 dB, with a limiter at 0.97. One value per match keeps the difference between a cheer and a pass. The Edit preview uses the same gain through Web Audio. Original quality is not changed. Measured on 8 matches: five at -19.3 to -20.2 LUFS, three at -32.2 to -32.6, so a mixed reel used to jump by about 12 dB. Measuring takes about 1 s per match.
- **Vertical, 9:16** puts the whole 16:9 picture over a blurred, darkened copy of itself. Nothing is cropped, because a fixed crop would cut off the ball or the goal. Its files have `_vertical` in their name, so they never replace wide ones.
- In re-encoded output, other aspect ratios are padded, not stretched. Silent videos get a silent audio track.
- Each clip is cut to the start and end shown on the timeline (see Clip length).
- Source videos are never modified. Reels are numbered, not overwritten. A clip with the same video, time and type is replaced. If two clips in one export would get the same name, the second gets `" (2)"`. Files are written under a temporary name first, so a full disk or a sudden stop leaves no broken file.
- A clip that cannot be cut or saved is left out and named in the message; the others are made. The edited reel is refused before cutting when a video or sound is missing, because its sounds are placed by time.

## 9. Security and privacy

- The server binds to `127.0.0.1` only.
- The `Host` header must be `localhost` or `127.0.0.1`, which blocks DNS rebinding.
- Requests from another site's `Origin`, or labelled as cross-site by `Sec-Fetch-Site`, are refused. This also covers images and video embedded by other sites. Every write needs an `X-Vicutera` header.
- The browser asks for videos and added sounds by id, never by file path.
- There is no telemetry and no outbound request after installation.

Any later phase must keep all five.

## 10. Phases and gates

| Phase | Work | Gate before moving on | State |
|---|---|---|---|
| 1. Tag and cut | Queue, player, tagging, export | Tag and export work on 3 of your own videos on Windows | Built, Windows check pending |
| 2. Suggestions | Sound, motion, YOLOX, review keys | On 5 real videos: at least 90% of goals suggested, at most 14 suggestions per 10 minutes | Measured: 21 of 21 goals in 8 matches, 2.0 suggestions per 10 minutes. Waiting for the owner's approval |
| 3. Tune | Adjust thresholds from your misses and rejections | Review takes under 2 minutes per 10-minute video | Not started |
| 4. Extend | Only what phase 3 shows is needed: a sound model, a goal and ball model trained on your pitch, Intel OpenVINO acceleration, score overlay | One measured improvement per addition | Not started |

## 11. Acceptance tests

1. `python tests/test_detection.py` passes: 4 of 4 known events found, with no more than 7 suggestions. It also checks that sound alone finds both goals, and that a labelled replay is left out only when the moment it repeats is there.
2. A folder with spaces, brackets and non-English letters in file names loads, analyses and exports.
3. An HEVC or AVI file plays after preview conversion.
4. Clips from two videos with different resolutions join into one reel with working sound.
5. Stopping during analysis and restarting loses no reviewed moment.
6. A request with a foreign `Host` or `Origin` is refused.
7. With the internet disconnected after installation, everything still works, with fonts and icons shown.
8. Each clip follows the Clip length rules, and the exported start and end match the timeline.
9. An older database opens with its tags and decisions kept, and `skill` moments shown as Moment.
10. A folder is a project: opening another one and coming back keeps every tag. **Exit** stops the program; a request without the `X-Vicutera` header cannot.
11. An edited reel follows its order, leaves out hidden clips, lasts as long as its clips together, and has each sound only where it was placed. A separated sound that was not moved matches the picture as it did before.
12. An original-quality reel of one format is not re-encoded; one of mixed formats falls back to 1080p.
13. A note is kept with its moment, also when detection runs again.
14. A drawing makes its clip longer by the hold time, shows only during it, and picture and sound are in step after it, also with a separated sound.
15. The time stamp shows only when asked for.
16. The report lists every kept moment, and suggestions with a note.
17. A slow replay adds its clip once more at half speed and silent, and what follows moves along.
18. Vertical files are 1080x1920, show the whole picture and do not replace wide ones.
19. Auto lengths changed in one folder leave the others alone.
20. A quiet match is as loud as a loud one in the reel, also when its sound is separated.
21. Fading between clips goes to black at the cut and keeps the length of the reel.
22. A stopped export leaves no reel behind, and the next export runs as usual.
23. Moments outlive a missing file and a renamed one, also when two files trade names. Sources are never changed.
24. One missing or locked file costs one clip, not the export.
25. A half-copied file is reported, and an export from it ends with an error.
26. Text shows on its clip for 3 seconds, wide and vertical, and not in the slow replay.
27. A removed sound comes back with its file when the removal is undone.
28. Music gets quieter under a loud match and stays as it is under a quiet one.
29. The timeline file lists every clip and sound at the place it has in the reel.
30. A renamed folder opens as the same project, with its edit, lengths and music.
31. Marks on players move over the clip for the followed time, after the hold, in clip, reel and timeline file, and are gone when the drawing is removed.

Tests 2 to 6 and 8 to 31 are automated in `tests\test_app.py`, which starts the real server in a temporary folder. `VICUTERA_DATA` moves the data folder there. Run it with `.venv\Scripts\python.exe tests\test_app.py`.

## 12. Risks

| Risk | Effect | Response |
|---|---|---|
| No fixed-camera match with a known list of goals | How many goals are found with goal boxes is only known on the sample match | Check the first own fixed-camera match by hand |
| Music over the recording | Goals cannot be heard | The app says so; tag by hand |
| A loud near miss scores as high as a goal | The score cannot tell a goal from a shot | You label the type with one key; a goal-line model is a phase 4 option |
| Ball is tiny in a wide shot | Ball detection often fails | Low weight; motion and sound lead |
| Quiet pitch or strong wind | Sound signal is weak or false | Motion still works; learning lowers the weight |
| Camera nudged mid-match | Goal boxes drift | Redraw for that video |
| Corners and goal kicks look busy | False alarms | Reject with `N`; learning adapts |
| Only one goal in view | Half the signal is missing | Mark one box; tag the rest by hand |

## 13. Open decisions

1. **Shell:** decided on 27 December 2026: one setup file, and the person installing chooses an own window or the browser. Python and the page stay; a rewrite in another language would not make cutting or detection faster. The app was called GoalCut until 24 December 2026. The earlier Go and Wails video cutter in this repository was replaced by Vicutera, and its lossless cut, trim handles, filmstrip and typed times were carried over.
2. **Frontend:** keep one plain HTML file, or move to React, TypeScript, Vite and Zustand once the UI grows?
3. **Export:** decided: separate clips have two modes. The default re-encodes for accurate cuts. "Original quality, much faster" stream-copies and cuts at keyframes. The joined reel is always re-encoded.

4. **Design:** decided: the design handoff of 24 December 2026 is adopted, with three deliberate differences. The name stays Vicutera with its logo, the wheel zoom is kept, and the clip start and end fields stay editable. On 27 December 2026 the look was made over after the Pencil design "UI baru, timeline tetap": keys with depth, a card for the selected moment, strips in Report and Export. The timeline, the data and the API stayed as they were.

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
