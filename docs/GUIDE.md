# Vicutera guide

The full manual and technical reference. For a short tour with pictures, see the [README](../README.md).

Vicutera finds key moments in football videos, lets you confirm each one with a single key, and exports clips or one joined reel. It runs on your Windows PC with no GPU, no Docker and no upload.

**Status:** version 0.2. The setup file, `start.bat` and the tests run on Windows 11. On 8 real matches (114 minutes, moving camera, found by sound) it suggested all 21 goals among 23 suggestions. Recordings with music over them do not work; see [section 14](#14-known-limits-and-next-steps).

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

**You need:** Windows 10 or 11, 8 GB of memory and about 600 MB of disk space.

**With the setup file.** Download `Vicutera-Setup.exe` from the [latest release](https://github.com/skadut/vicutera/releases/latest) and run it. Installing needs no internet, no Python and no administrator. Setup asks how Vicutera should open:

| Choice | What you get |
|---|---|
| In its own window (recommended) | A normal program with its own window and taskbar icon. The X closes it and saves what you were typing |
| In the web browser | The same page in a browser tab. Press **Exit** at the top to close Vicutera; closing the tab alone leaves it running |

- Run the setup file again to change your choice or to update. If Vicutera is open, Setup asks you to close it first. Your tags and edits stay. The version you have is shown beside the name at the top.
- Setup is not signed, so Windows may show "Windows protected your PC". Press **More info**, then **Run anyway**.
- The window needs Microsoft WebView2, which is part of Windows 11 and nearly every Windows 10. Without it, Vicutera opens in the browser.
- Starting Vicutera a second time brings the open one to the front.
- **Your tags and edits** are in `%LOCALAPPDATA%\Vicutera`. To bring them over from a version that you ran with `start.bat`, close both, then copy everything in its `data` folder to there.
- **Remove it** in Windows Settings, under Installed apps. Tags and edits stay in the folder above until you delete it.

**With Python,** for development or when you have no setup file. This needs the internet for the first start:

1. Install Python 3.12, 3.13 or 3.14 from [python.org](https://www.python.org/downloads/).
2. Unzip Vicutera to a normal folder, for example `D:\Apps\vicutera`. Do not run it from inside the zip.
3. Double-click `start.bat`. The first start creates a `.venv` folder and installs the libraries.
4. Your browser opens at `http://127.0.0.1:8000`. Vicutera uses 127.0.0.1 because it avoids a short connection delay. `http://localhost:8000` also works.

Keep the black window open while you work. To stop Vicutera, press **Exit** at the top of the page; the black window closes by itself. Closing the black window does the same.

**Manual start**, if you prefer a terminal:

```bat
cd D:\Apps\vicutera
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Add `--no-browser` to the last line to stop the browser from opening by itself. `start.bat` passes its arguments on, so `start.bat --no-browser` works too.

**Remove this version:** delete the Vicutera folder. Your videos and `highlights` folders are not touched.

## 2. Use

1. **Open a folder.** Press the folder button at the top, then **Browse**, or paste a path and press **Open folder**. Vicutera reads videos directly in that folder, not in subfolders. Each folder is a project and saves itself as you work: tags, notes, decisions, clip lengths and goal boxes. To switch, press the folder button and pick a project from the list. What Vicutera learned from your answers is shared by all projects. If you rename a video in the folder, press **Open folder** again and its moments go along. If you rename or move the folder itself, open it at its new place and everything goes along, as long as at least half of its videos are still in it.
2. **Mark the goals, if the camera stays still.** If it pans or zooms, skip this step: Vicutera then looks for loud moments instead. Open one video, press **Mark goals** and drag a box around each goal. Press **Save for whole folder**, or **Save for this video** if the camera stood somewhere else that day.
3. **Find moments.** Press **Find moments in all**. Videos are processed one at a time, and you can review finished ones meanwhile.
4. **Review.** Selecting a moment moves the playhead to its tag, and `Play` runs that clip from start to end. The card above **Moments** shows the selected one, with its length, note and decision; its edge has the colour of the type, and the whole card fills with it once you keep the moment. Press `Y` or **Keep** to keep it, `N` or **Reject** to reject it; Vicutera then goes to the first moment still to review. Suggestions arrive as **Moment**. To keep one and give it a type in one step, press `G`, `S`, `V` or `M` while the playhead is inside its clip. Rejected moments are hidden unless you tick **Rejected**. The timeline shows the clips, the picture and the sound; the line over the sound is how likely a moment is. Beside each match in the list, every moment has a small mark in the colour of its type: filled when kept, outlined when still to review.
5. **Add what it missed.** Press `G` (goal), `S` (shot), `V` (save) or `M` (moment) anywhere else in the video to add a kept moment there. With the playhead exactly on a selected moment's tag, the same keys change its type instead.
6. **Adjust the clip.** A clip takes its length from its type (see section 4), with 60% before the tag and 40% after. To change one moment, use the `-` / number / `+` control on its card, above **Moments**; **Reset** returns it to the type's length. To move one edge, roll the mouse wheel on the timeline to zoom in at the cursor, then drag a coloured end of the selected clip (hold it at the edge and the timeline keeps moving; the big picture follows while you drag), or type a start or end time (`65`, `1:05` or `1:05.5`). Press `[` or `]` to set the start or end to the current time. A clip is at least 0.5 seconds long.
7. **Write notes, if you want to remember something.** Select a moment and press `T`, or click the note field on its card, and type up to 500 characters. It saves itself; `Esc` or `Ctrl` + `Enter` takes you back to the video. The list shows the note in place of the clip's times, and the Reel list in Edit shows it too. A suggestion with a note stays when you run **Find moments** again. Notes are not written into exported videos.
8. **Draw, if you want to show something.** Put the playhead on the picture you want, inside the clip of the selected moment, and press `D` or **Draw** over the timeline. Choose **Arrow**, **Circle** or **Pen** and a colour, and drag on the picture. **Hold** sets how long the video stands still there, 1 to 10 seconds. `Ctrl` + `Z` takes back the last shape. Press **Save**.
   - The clip gets longer by that time. Its own sound is silent while it stands still; music you added in Edit plays on.
   - Each moment has one drawing. Press **Draw** again to change it, or **Clear** and **Save** to remove it.
   - **Mark players who keep moving:** choose **Player**. After about a second, everyone in the picture has a thin ring. Click up to 6 players; you can also click someone without a ring. Each gets a bright ring at the feet. Type a name of up to 24 characters if you want one over the head. Click a marked player to change the name. `Ctrl` + `Z` takes back the last mark, and **Clear** all of them. **Lines** joins them in the order you clicked and fills the shape between three or more. **Follow** sets for how long the marks move along, 1 to 20 seconds, but no longer than the clip. **Hold** starts at none here, so the video plays on; raise it to stand still first.
   - After **Save**, Vicutera follows the players through the video. Four or five players for 5 seconds take 15 to 25 seconds, and longer times take longer.
   - **When a player is lost,** Vicutera stops and shows the picture one second later. Click the player there and the mark goes on; in between it is not shown. Use `-` and `+` to pick another picture first. **Skip** leaves that mark as it is and goes to the next lost one, and **Save** finishes with what there is. Players are lost when they leave the picture, stay hidden for over a second, or the recording cuts to another camera.
   - Look at the result with `Play` before you export. If a ring jumped to another player, draw again with a shorter **Follow**, or start at a picture where the players stand apart. When you open a saved drawing and raise **Follow**, the marks go on from where they ended.
   - A small pencil marks moments with a drawing. A pale pencil means the clip was trimmed so that the drawn picture is no longer in it; it is then not exported.
9. **Edit the reel, if you want music or another order.** Press **Edit** at the top. Every kept moment of the folder is there, in match order.
   - **Order:** drag a clip in the **Reel** list, or select it and press **Earlier** or **Later** on its card above the list. **Hide** leaves a clip out without rejecting it.
   - **Sound:** press **Add music or sound** and choose an MP3, M4A, AAC, WAV, OGG, OPUS or FLAC file. It starts at the playhead. Drag it on the timeline to move it, or drag its ends to trim it; it snaps to the start of a clip. Each sound has its own volume and can fade out over its last 2 seconds. **Match sound** sets the volume of the videos themselves, down to silent.
   - **A clip's own sound:** select the clip and press **Separate sound**. The clip goes silent and its sound becomes a block of its own, in the colour of the clip. Move it, trim it, change its volume or fade it out like any other sound. If you do not move it, it stays exactly in step with the picture, and it follows the clip when you change the order. **Join sound** puts it back. **Remove** on a separated sound leaves the clip silent.
   - **Slow replay:** select a clip and press **Slow replay**. The clip plays once more right after itself, at half speed and without its own sound; added music plays on. A drawing shows the first time only. Trim the clip to shorten both. Press the button again to remove the replay.
   - **Exact times:** the mouse wheel zooms this timeline at the cursor too, until half a second fills it. `Z` zooms to the selected clip or sound and back. Drag an end of the selected clip or sound, or type **Start** and **End** with up to three decimals, such as `1:05.250`. For a clip these are times in its video; for a sound, times in the reel.
   - **Text on this clip:** select a clip and type up to 80 characters on its card. The text shows in the picture for the first 3 seconds of the clip, in the preview and in the export. It is separate from the note, which is never put in a video. A slow replay does not repeat it.
   - **Lower the music under cheers:** tick this under the sounds. Added music goes down while the match is loud and comes back in a few seconds. Separated sounds are not lowered.
   - **Undo and redo:** the two arrows beside the clock, or `Ctrl` + `Z` and `Ctrl` + `Y`. They cover every change made in Edit since you opened the tab: order, hidden clips, trims, text, sounds and volumes. Leaving the tab clears the list.
   - **Fade:** tick **Fade to black between clips** under the Reel list. The picture and the clip's own sound go down and come back within half a second at every cut. The reel keeps its length, and added music plays on.
   - **Loudness:** matches recorded at different volumes are brought to the same level by themselves, in this preview and in every 1080p export. Within a match nothing changes, so a cheer stays louder than a pass. The first time you open Edit this takes about a second per match.
   - **Preview:** `Space` plays the whole reel with all sounds.
   - Trimming a clip here also changes it in Cut, since both show the same moment. Order, hidden clips and sounds belong to the edit only. The edit saves itself with the project. Clips kept later are added at the end.
   - Keep sound files where they are: Vicutera remembers their place and does not copy them. A moved file shows "File not found".
10. **Look back.** The **Report** tab lists every kept moment of the folder, and suggestions with a note or a drawing. The left side counts what you kept, for all matches and for each one, with a strip that shows when each moment happened; press a match to see only that one. Search looks in notes, match names, types and times. Press a moment to open it in Cut. **Print** makes a paper version, or a PDF if you choose that as the printer.
11. **Export.** The right side of the window shows what you will get: the picture, the clips in order, how many, how long, and which files. During an export, the clips fill in as they are finished. In **Cut**: choose the matches and the types of moment, then separate clips, one reel, or both, at 1080p with exact cuts or in original quality (see section 11). In **Edit**: one finished video with your order and sounds. Tick **Timeline file for Premiere or Resolve** to get an XML file with the same number beside it (see section 11). Tick **Show the time in the recording** to show the time of the video, such as 12:34, in the bottom left corner. Under **Shape**, choose **Vertical, 9:16** for phones: the whole picture stays visible in the middle, over a blurred copy of itself. Both need 1080p. A clip with a drawing is always made in 1080p. Files go to a `highlights` folder beside your videos. **Stop export** ends a running export after the clip in work; separate clips that were finished stay. **Show in folder** opens the result in File Explorer.

**Drawing good goal boxes:** include the goal, the goal area and a little space in front. A box over half the pitch reacts to ordinary play and gives more false alarms.

**Supported files:** MP4, MOV, MKV, AVI, M4V, MTS, M2TS, TS, WebM, WMV and 3GP. If your browser cannot play one, Vicutera makes a small preview copy. Detection and export still use the original.

## 3. Shortcuts

| Key | Action |
|---|---|
| `Space` | Play or pause |
| `J` / `L` | Slower / faster, from 0.5x to 4x |
| `Left` / `Right` | Jump 5 seconds, or 1 second with `Shift` |
| `Up` / `Down` | Previous / next moment. In Edit, previous / next clip |
| `Y` / `N` | Keep / reject, then go to the first moment still to review |
| `G` / `S` / `V` / `M` | Goal / shot / save / moment |
| `[` / `]` | Set the clip start / end to the current time |
| `D` | Freeze the picture and draw on it or mark players, for the selected moment |
| `T` | Write a note on the selected moment. `Esc` or `Ctrl` + `Enter` to finish |
| `Z` | Zoom the timeline to the clip, or back to the whole match. In Edit, to the selected clip or sound, or back to the whole reel |
| Mouse wheel on the timeline | Zoom at the cursor, down to 2 seconds on screen, or half a second in Edit. With `Shift`: move left or right |
| `+` / `-` | Zoom the timeline in / out at the playhead |
| `Left` / `Right` with a handle or an added sound focused | Move it 0.1 s, or 1 s with `Shift` |
| `Ctrl` + `Z` / `Ctrl` + `Y` | In Edit, undo / redo. `Ctrl` + `Shift` + `Z` also redoes |
| `Delete` | Remove a moment you tagged yourself. In Edit, remove the selected sound |

## 4. Settings

Press **Auto lengths**, beside **Zoom to clip**, to set how long each type's clip is.

| Type | Key | Colour | Default |
|---|---|---|---|
| Goal | `G` | yellow | 5 s |
| Shot | `S` | orange | 8 s |
| Save | `V` | blue | 3 s |
| Moment | `M` | purple | 4 s |

Auto lengths are whole seconds from 1 to 20. They belong to the open project; a project you never changed them in uses the values you set before they became separate, or the defaults. A change applies at once to every clip of that type, in every match of the project, kept ones included. Moments with their own length or a hand-trimmed edge stay as they are. A single moment's own length can be 0.5 to 20 seconds, decimals allowed. A clip near the start or end of the video is shifted to stay inside it.

The other settings are constants in the code. Restart Vicutera after changing one.

| Setting | File | Default | Effect |
|---|---|---|---|
| `MIN_SCORE` | `analyze.py` | 0.28 | Lower shows more suggestions; higher shows fewer |
| `MAX_SUGGESTIONS` | `analyze.py` | 14 | Limit per 10 minutes of video |
| `MIN_GAP` | `analyze.py` | 10.0 | Minimum seconds between suggestions |
| `DEFAULT_WEIGHTS` | `analyze.py` | see section 8 | How much each signal counts |
| `REPLAY_MATCH` | `analyze.py` | 0.65 | How closely a REPLAY label must match its picture |
| `PORT` | `app.py` | 8000 | Local web port of `start.bat`. The installed program uses 47816, set in `desktop.py` |

The app is always dark, in neutral charcoal, so it does not tint the footage. Everything you can press is a raised key that goes down when you press it. Play and Export are chalk white, each type has one colour, and green means kept. A file named like `GAME 2 KUNING VS HITAM` is listed as "Kuning vs Hitam" with a two-colour kit chip and a status such as "Game 2, 4 to review".

## 5. Troubleshooting

| Problem | What to do |
|---|---|
| "Python was not found" | Install Python from python.org, then run `start.bat` again |
| Installation fails | Check the internet connection, delete `.venv`, run `start.bat` again |
| It stopped working after moving the folder | Delete `.venv` and run `start.bat` again; it stores fixed paths |
| Port 8000 is in use | Vicutera may already be running: look for its black window. Otherwise close the other program, or change `PORT` in `app.py` |
| The installed program does not start | Look in `%LOCALAPPDATA%\Vicutera\log.txt`. If it says another program uses port 47816, close that program |
| My tags are gone after installing | The installed program has its own data folder. See section 1 for copying the old one |
| "This page and the running app are different versions", or "Blocked" | Close every Vicutera window, start it once, then reload the page |
| The picture changes slowly while you drag | Normal for recordings with few keyframes. Expect about 10 pictures per second, and up to 27 on easier files |
| "... was not found" when you export an edit | A video or music file was moved. Put it back, or hide its clip or remove its sound in **Edit** |
| "File not found" under a match | The video is no longer in the folder. Its moments are kept: put the file back and press **Open folder** |
| "... not saved" after an export | The other clips are finished. A video is missing or damaged, or an older clip is open in a player: close it and export again |
| "This file is not complete. Copy it again." | The video was only partly copied from the camera or card |
| New videos do not appear | Press the folder button, then **Open folder** again |
| "The sound looks like music, so goals cannot be heard." | The recording has music over it. Tag by hand with `G`, `S`, `V` and `M` |
| Replays are still suggested | Vicutera does not know the label of your recordings. See "Replays" in section 8. For videos checked before replays were skipped, run **Find moments** again |
| Goals are missed | Redraw the goal boxes closer to the goal, then lower `MIN_SCORE` to 0.22 and run **Find moments** again |
| Too many false alarms | Make the boxes smaller, reject with `N`, or raise `MIN_SCORE`. With marked goals, quiet play is often suggested too; see section 14 |
| Camera was nudged during the match | Redraw the boxes and use **Save for this video** |
| Camera pans or zooms all the time | Do not mark goals. If you already did, press **Mark goals**, **Clear**, then save |
| You want a clean start | Close Vicutera and delete the `data` folder, or `%LOCALAPPDATA%\Vicutera` for the installed program. This erases all tags and answers, not your videos |

---

# Technical specification

## 6. Tech stack

| Part | Choice | Version tested |
|---|---|---|
| Runtime | Python in a local `.venv` | 3.14 |
| Server | FastAPI, Uvicorn, Starlette | 0.168.4, 0.58.0, 1.11.2 |
| UI | One HTML file, plain JavaScript, self-hosted fonts and icons, no build step | none |
| Video decode and cutting | FFmpeg from `imageio-ffmpeg` | 0.8.2 |
| Motion analysis | OpenCV, NumPy | 5.1.0, 2.5.5 |
| Object detection | YOLOX-S on ONNX Runtime, CPU | 1.32.0 |
| Storage | SQLite | built into Python |
| Own window | pywebview, on Microsoft WebView2 | 6.2.1 |
| Setup file | PyInstaller, Inno Setup | 6.22.3, 6 |

`requirements.txt` sets minimum versions, so a new install may pick newer ones. The reasons behind each choice are in [docs/STACK.md](STACK.md).

## 7. Architecture

```mermaid
flowchart TD
    UI["Browser UI<br>static/index.html"] -->|"HTTP on 127.0.0.1:8000"| API["FastAPI server<br>app.py"]
    API --> DB[("SQLite<br>data/vicutera.db")]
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
| `desktop.py` | Start of the installed program: the same app in its own window or in the browser |
| `build.bat`, `installer.iss` | Make the setup file |
| `analyze.py` | Detection and following of players; no web or database code |
| `static/index.html` | The page: markup, style and script |
| `static/fonts/`, `static/icons/` | Sofia Sans fonts, the four type icons and the icons of Cut, Edit and sound |
| `static/logo.svg` | The logo, used by the app and this file |
| `models/yolox_s.onnx` | Object detection model |
| `models/replay/` | Pictures of the REPLAY labels that recordings show |
| `tests/` | Sample match with known events, and its test |
| `docs/` | This guide, stack reasoning and the agent build specification |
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

**Without goal boxes**, sound decides: the score is loudness plus 0.07 x whistle, and the picture is not analysed. A panning camera moves the whole frame, which hides real movement. This takes about a second per match, but it cannot find a quiet chance. If the video has no sound either, whole-pitch motion is used at 60%, and results are weak.

**Replays.** Vicutera looks at the frame of each suggestion for a REPLAY label. A labelled suggestion is left out when a suggestion without the label exists up to 30 seconds before it; otherwise it stays, since the goal itself may have been missed. It finds only the labels in `models/replay/`, which come from two broadcasters. To add yours: take a frame that shows the label, scale it to 960x540, cut out the word closely, and save it there as a PNG.

**Learning from you.** After at least 8 kept and 8 rejected suggestions, a small logistic regression is fitted to your answers. New scores then use 40% fixed weights and 60% learned weights. Moments you tag by hand are not used for learning.

**Speed.** A 10-minute 720p synthetic video took 15 seconds on 2 cloud CPU cores. YOLOX-S took about 240 ms per frame. Expect longer for 1080p or HEVC.

**Following players.** This runs only when you mark players in a drawing. Ten times per second, YOLOX-S looks for people around the marked ones, and the movement of the grass between two looks tells how the camera turned. A person is matched to a mark by place, speed, size and shirt colours. The players nearby are followed too, so that a mark does not move to a neighbour. A mark ends when its player is out of sight for a second, and all marks end where the recording cuts to another picture.

## 9. Data storage

Everything is in `data/vicutera.db`; the installed program keeps that folder at `%LOCALAPPDATA%\Vicutera`. The app was called GoalCut before; an old `data/goalcut.db` is renamed at the first start, with all tags kept.

| Table | Fields |
|---|---|
| `video` | id, path, folder, name, status, error, duration, curve, zones, reviewed, loud |
| `moment` | id, video_id, t, start, stop, len, kind, source, status, score, feats, note, draw, png |
| `setting` | k, v |

| Field | Values |
|---|---|
| `video.status` | new, queued, working, ready, failed |
| `moment.kind` | goal, shot, save, moment |
| `moment.source` | auto, manual |
| `moment.status` | new, kept, rejected |

- `draw` holds a drawing as JSON: its second in the video, the seconds to hold, and the shapes as fractions of the picture. `png` is the same drawing at 1920x1080, painted by the page and laid over the video by the export.
- A drawing with players also holds their name, ring colour and path: place of the feet and height, 10 times per second. A height of 0 means out of sight. `data/moving-<moment id>.mkv` holds the painted marks as a transparent video at 1920x1080, which the export lays over the clip.
- `loud` is the loudness of the whole video in LUFS, measured when it is first needed and again after detection runs.
- `len` is a moment's own length, or empty. `start` and `stop` hold only edges trimmed by hand. Auto lengths are the setting `lengths:<folder>`. The older shared `lengths` is read when a folder has none.
- The reel of the Edit tab is the setting `edit:<folder>`: clip order, hidden clips, clips whose sound is taken out (`muted`), clips with a slow replay (`slow`), text on clips (`text`), fading between clips (`fade`), lowering the music (`duck`), match volume, the last 50 sounds you removed, for undo (`gone`), and per sound its path, start, trim, volume and fade. A separated sound holds the id of its moment and its shift against the picture instead of a path and a start.
- `data/sound-<id>.m4a` is a copy of one video's sound for the Edit preview, made when you first separate a sound of that video. The export reads the original.
- An older database is upgraded at the first start: `note`, `draw`, `png`, `loud` and `size` are added, `skill` moments become `moment`, and clips you never trimmed take the new auto lengths.
- Times are in seconds. Goal boxes are stored as fractions of the frame, so they work at any resolution.
- Running detection again replaces only suggestions you have not reviewed or written a note or a drawing on.
- If Vicutera closes during detection, that video returns to "Not checked yet".
- Vicutera knows a video by its name and size. If the name changes, its moments go along. If the size changes, it returns to "Not checked yet" and its preview is made again; its moments stay.
- If a video file is gone when you open its folder again, its moments wait until it is back. A video without any work of yours leaves the list.

## 10. API

Every request except `GET` needs the header `X-Vicutera: 1` and, where it has a body, JSON.

| Method and path | Body | Purpose |
|---|---|---|
| `GET /api/state` | | Videos, progress, export status and `lengths` |
| `POST /api/browse` | `{}` | Open the folder picker |
| `GET /api/folders` | | Folders opened so far, with counts |
| `POST /api/folder` | `{folder}` | Load a folder |
| `POST /api/quit` | `{}` | Stop the program |
| `GET /api/video/{id}` | | Moments (with `len`, `note` and `draw`; `start` and `stop` are null unless trimmed by hand), score curve and goal boxes |
| `GET /api/video/{id}/file` | | Stream the video; add `?preview=1` for the preview copy |
| `GET /api/video/{id}/thumb?t=seconds` | | One small JPEG frame at `t` seconds; `big=1` for a larger one |
| `GET /api/report` | | Kept moments of the open folder, and suggestions with a note or a drawing |
| `GET /api/video/{id}/wave` | | The soundtrack as one PNG; 404 when the video is silent |
| `POST /api/video/{id}/preview` | | Create the preview copy |
| `POST /api/video/{id}/zones` | `{zones: [{x,y,w,h}], scope}` | Save up to two goal boxes; scope is `video` or `folder` |
| `POST /api/video/{id}/moment` | `{t, kind}` | Add a manual tag |
| `POST /api/video/{id}/reviewed` | `{value}` | Mark a video as reviewed; the UI does not use this yet |
| `POST /api/video/{id}/follow` | `{t, seconds, points}` | Follow the people nearest to up to 6 points from `t`, for 0 to 20 seconds; answers `{paths}`. 0 seconds only finds who stands there, and with no points everyone in the picture. A new request ends the one before it. Progress is `following` in `/api/state` |
| `POST /api/moment/{id}/moving` | PNG pictures, one after another, 30 per second | Store the painted marks that move |
| `PATCH /api/moment/{id}` | `kind`, `status`, `note` (up to 500 characters), `draw` (`{t, hold, shapes, png}`, or null to remove it), `len` (a number, or null to reset), or `start` and `stop` together | Edit a moment |
| `DELETE /api/moment/{id}` | | Delete a manual tag |
| `POST /api/analyze` | `{ids}` | Queue videos for detection |
| `POST /api/lengths` | `{goal, shot, save, moment}` | Auto length per type for the open folder, 1 to 20 whole seconds |
| `GET /static/...` | | Fonts, icons and logo |
| `GET /api/edit` | | The edited reel of the open folder: clips in order, match volume, sounds |
| `POST /api/edit` | any of `order`, `hidden`, `muted`, `slow`, `text`, `fade`, `duck`, `game`, `audio` | Save that part. A sound left out of `audio` is removed, and comes back when its id is sent again |
| `POST /api/edit/audio` | `{}`, `{path}` or `{clip}` | Add a sound; `{}` opens a Windows file dialog, and `clip` separates the sound of that moment |
| `GET /api/edit/audio/{id}/file`, `.../wave` | | Stream a sound, or its waveform as one PNG; `wave?t=&dt=` draws only `dt` seconds from `t` |
| `POST /api/export` | `{video_id, kinds, clips, reel, fast, stamp, vertical}`, or `{edit: true, stamp, vertical, texts, timeline}` for the edited reel; `texts` holds the painted text per clip as PNG | Start an export; leave out `video_id` for the whole folder. `fast`: `true` for original quality, `false` for 1080p MP4 |
| `POST /api/export/stop` | `{}` | Stop the running export after the clip in work |
| `POST /api/export/open` | `{}` | Show the folder of the last export in File Explorer |

Example from PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/analyze -Method Post `
  -Headers @{ "X-Vicutera" = "1" } -ContentType "application/json" -Body '{"ids":[1,2]}'
```

## 11. Export format

| Item | Value |
|---|---|
| Video | H.264, 1920x1080, or 1080x1920 when vertical, 30 fps, CRF 20 |
| Audio | AAC, 48 kHz stereo, 160 kbit/s |
| Clip name | `match_a_01m05s_goal.mp4`, or the source's extension in original quality mode |
| Reel name | `reel_001.mp4`, or `edit_001.mp4` from the Edit tab, numbered so older ones are kept. Vertical files have `_vertical` in their name |

- Two quality modes cover the clips and the joined reel. **1080p MP4, cut at the exact time** is the default and re-encodes, which makes cuts frame-accurate. **Original, much faster** copies the stream: no quality loss, and clips keep the source's format and file extension. A clip can start a few seconds early, because it begins at the keyframe before the start.
- An original-quality reel is joined without re-encoding when all its videos have the same format, which is usual for one camera. Otherwise the reel is made in 1080p, and the message says so.
- An edited reel always uses exact 1080p cuts, so sounds land where you put them. Sounds are mixed at the volumes you set, with a limiter against clipping, at 192 kbit/s.
- The timeline file (`edit_001.xml`, next to `edit_001.mp4`) is Final Cut Pro 7 XML, which Premiere and Resolve can import. Clips and sounds in it point to your original files, so keep them where they are. A frozen drawing and a slow replay are taken from the finished reel. The file does not hold text on clips, fades or the lowering of music; the finished reel does. It is not made for vertical reels.
- In 1080p every match is brought to -20 LUFS as a whole, which puts its cheers near -14, with a limiter against clipping. A recording is raised by 20 dB at most. Original quality leaves the sound as it was recorded.
- Re-encoded output pads other picture shapes, not stretches them. Silent videos get a silent audio track.
- Exporting the same moment again replaces its clip. If two clips in one export would get the same name, the second gets ` (2)`.
- Source videos are never changed.

## 12. Security and privacy

- The server listens on `127.0.0.1` only, so other devices cannot reach it.
- Requests with a foreign `Host` or `Origin` are refused. This blocks DNS rebinding and other websites open in your browser.
- API requests that the browser labels as coming from another site (`Sec-Fetch-Site`) are refused. This also covers images and video embedded by other sites.
- Writes also need the `X-Vicutera` header.
- Videos are requested by id, never by file path.
- There is no telemetry. Vicutera makes no outbound request after installation.
- There is no login, and the database is not encrypted. Anyone using your Windows account can open both.

## 13. Development

Run the detection test:

```bat
.venv\Scripts\python.exe tests\test_detection.py
```

It analyses the two-minute sample match and passes when all 4 known events are found with no more than 7 suggestions. It also lays each REPLAY label over the sample and checks that only the repeated moment is left out.

Run the app test. It starts the real server in a temporary folder and covers acceptance tests 2 to 6 and 8 to 31 in [docs/SPEC.md](SPEC.md) section 11. It uses the `VICUTERA_DATA` environment variable to move the data folder there.

```bat
.venv\Scripts\python.exe tests\test_app.py
```

Make the setup file. This needs Python and [Inno Setup 6](https://jrsoftware.org/isinfo.php), which `winget install JRSoftware.InnoSetup --scope user` installs:

```bat
build.bat
```

It builds in `build\`, runs `tests\test_desktop.py` on the finished program and writes `dist\Vicutera-Setup.exe`. Close Vicutera first, because the test uses its port. For a new version, raise `AppVersion` in `installer.iss` and the number beside the name at the top of `static/index.html`; the app test checks that they match.

| To change | Start in |
|---|---|
| A detection signal or weight | `final_score` and `analyze` in `analyze.py` |
| A new moment type | `KINDS` and its default length in `app.py`, plus `KINDS`, the tag button, key and colour in `static/index.html`, and an icon in `static/icons/` |
| Clip quality or size | `cut` in `app.py` |
| Screen layout or keys | `static/index.html` |

**Using a coding agent:** open this folder and tell it to read [docs/SPEC.md](SPEC.md) first. It holds the phases, acceptance tests and working rules.

> Read docs/SPEC.md. Run the acceptance tests in section 11 on this Windows PC, fix what fails, and stop for my approval at the phase 2 gate.

## 14. Known limits and next steps

- A loud near miss can score as high as a goal, so you choose the label.
- The ball is tiny in a wide shot and is often not detected. Motion and sound do most of the work.
- Corners and goal kicks can look like chances.
- With marked goals, a goalkeeper walking or a car behind the goal can be enough for a suggestion. Vicutera keeps these, because a penalty or a long shot also shows only the goalkeeper.
- The timeline file was checked with another program's importer, not in Premiere or Resolve themselves.
- Goals nobody cheers are missed when the camera moves, because only sound is used there. So are chances that are not goals.
- Music over a recording hides the cheers. Vicutera says so and leaves that video for tagging by hand.
- Replays with a label Vicutera has no picture of are still suggested.
- A slow replay shows each frame of the recording twice as long; no new frames are made. Recordings with 50 or 60 frames per second look smoothest.
- With one goal in view, the other half needs tagging by hand.
- Only football moments are looked for. Other sports have not been tested.
- Text in Edit has one style and one place. Fading to black is the only transition.
- Marked players can go wrong in a crowd, above all between players in the same shirt. A mark that jumped to someone else cannot be corrected halfway, only one that was lost; use a shorter **Follow** or draw again.
- The thin rings can also appear on people beside the pitch or on a poster. They are only suggestions and are never in the video.
- Marks that move are not repeated in a slow replay. In the timeline file they are a picture track taken from the finished reel.
- Reordering by dragging needs a mouse. On a touch screen, use **Earlier** and **Later**.

**Next:** review a full folder and see whether it takes under 2 minutes per 10-minute video. Per-match results are in [docs/SPEC.md](SPEC.md) section 5.

## Licences

YOLOX-S and OpenCV are Apache-2.0. FastAPI and ONNX Runtime are MIT. pywebview is BSD-3-Clause. The bundled FFmpeg build includes x264 and is GPL: fine for private use, but review it before giving the app or its setup file to others. The Sofia Sans fonts are under the SIL Open Font License.
