<p align="center">
  <img src="static/logo.svg" width="96" alt="Vicutera logo: a V whose centre is a blue playhead">
</p>

<h1 align="center">Vicutera</h1>

<h3 align="center">Your matches. Your highlights. Your computer.</h3>

<p align="center">
  <b>Finds the big moments in football videos, cuts them, and puts them together with music.</b><br>
  Runs on a normal Windows laptop. No graphics card, no account, no upload.
</p>

<p align="center">
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-3b82f6?style=flat-square">
  <img alt="Python 3.12 to 3.14" src="https://img.shields.io/badge/Python-3.12%20to%203.14-3b82f6?style=flat-square">
  <img alt="Works offline" src="https://img.shields.io/badge/works-offline-1b1c1d?style=flat-square">
  <img alt="Runs on the CPU" src="https://img.shields.io/badge/runs%20on-CPU-1b1c1d?style=flat-square">
  <img alt="Version 0.1" src="https://img.shields.io/badge/version-0.1-1b1c1d?style=flat-square">
</p>

<p align="center">
  <img src="docs/images/demo.webp" alt="Animated demo: a suggestion is kept as a goal, gets a note and an arrow drawn on the frozen picture, plays in the Edit tab, and is found again by searching the Report" width="100%">
  <br>
  <sub>25 seconds with Vicutera: keep a goal, write a note, draw on it, play the reel, find it again.</sub>
</p>

<p align="center">
  <a href="#find-the-moments">Find</a> ·
  <a href="#trim-to-the-tenth-of-a-second">Trim</a> ·
  <a href="#draw-on-the-picture">Draw</a> ·
  <a href="#edit-the-reel-and-add-music">Edit and music</a> ·
  <a href="#look-back-at-every-match">Report</a> ·
  <a href="#export">Export</a> ·
  <a href="#private-by-design">Privacy</a> ·
  <a href="#how-well-it-works">Results</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/GUIDE.md">Full guide</a>
</p>

<br>

## Find the moments

Open a folder of match videos and press **Find moments in all**. Vicutera listens for cheers and whistles, suggests the moments worth a look, and jumps you from one to the next. You decide with one key.

<p align="center">
  <img src="docs/images/cut.jpg" alt="The Cut tab: two matches on the left, the ball in the net in the player with an arrow and a circle drawn on it, a list of moments with a note under it on the right, and the timeline below" width="100%">
  <br>
  <sub>The Cut tab, stopped on a goal that Vicutera found by its cheer, with its drawing and note.</sub>
</p>

<table>
<tr>
<td width="50%" valign="top">

### <img src="static/icons/goal.svg" width="26" alt=""> One key per decision
`Y` keeps and `N` rejects. `G`, `S`, `V` and `M` keep a suggestion as a **goal**, **shot**, **save** or **moment**, or tag one it missed.

</td>
<td width="50%" valign="top">

### <img src="static/icons/shot.svg" width="26" alt=""> Moving or still camera
A camera that follows play is judged by sound. If yours stays still, mark both goals once and Vicutera also watches the movement, the players and the ball there.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### <img src="static/icons/save.svg" width="26" alt=""> Learns from you
After 8 kept and 8 rejected suggestions, it starts scoring new ones by your answers. All of it happens on your computer.

</td>
<td width="50%" valign="top">

### <img src="static/icons/moment.svg" width="26" alt=""> One folder, one project
Every folder saves itself as you work. Switch to another one and come back: tags, trims, notes and edits are where you left them.

</td>
</tr>
</table>

**Write a note on any moment.** Press `T` and type what you want to remember: who started it, what went wrong, what to show the team. The note stays with the moment, shows in every list, and is never printed in the video.

<br>

## Trim to the tenth of a second

Each type gets its own clip length: 5 seconds for a goal, 8 for a shot, 3 for a save, 4 for anything else. Change those defaults, or one clip at a time.

Roll the mouse wheel to zoom from the whole match down to 2 seconds, then drag a coloured edge. The picture follows while you drag.

<p align="center">
  <img src="docs/images/trim.jpg" alt="Timeline zoomed to about 15 seconds: a goal clip with yellow handles over film frames and the sound of the cheer" width="100%">
  <br>
  <sub>One goal, zoomed in. The cheer shows in the sound as the ball goes in.</sub>
</p>

<br>

## Draw on the picture

Press `D` on any moment. The picture freezes, and you draw arrows, circles or free lines on it to show a run, a gap or a player. In the exported clip the video stops there for as long as you choose, shows your drawing, and plays on.

<p align="center">
  <img src="docs/images/drawing.webp" alt="Animated highlight: play stops as the ball goes in, a red circle and a yellow arrow appear for three seconds, then play goes on" width="100%">
  <br>
  <sub>A finished highlight, straight from the export, with the time in the recording in the corner.</sub>
</p>

<br>

## Edit the reel and add music

The **Edit** tab takes every highlight you kept and plays them as one video.

<p align="center">
  <img src="docs/images/edit.jpg" alt="The Edit tab: a song and two separated clip sounds with volume sliders on the left, the reel in the middle, five clips in order on the right, and clips above sounds on the timeline" width="100%">
  <br>
  <sub>Five highlights from two matches, with a song under all of them. Both Coklat vs Kuning goals have their sound separated.</sub>
</p>

<table>
<tr>
<td width="50%" valign="top">

### <img src="static/icons/edit.svg" width="26" alt=""> Put clips in order
Drag them, or hide one without losing it. Your tags in Cut stay as they are.

</td>
<td width="50%" valign="top">

### <img src="static/icons/music.svg" width="26" alt=""> Add your own sound
A song, a cheer, your commentary. Drag it into place, trim its ends, set its volume, fade it out. It snaps to the start of a clip.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### <img src="static/icons/sound.svg" width="26" alt=""> Separate a clip's sound
Take the sound out of a clip and edit it by itself: move it, trim it, change its volume, or remove it. Join it again whenever you like.

</td>
<td width="50%" valign="top">

### <img src="static/icons/cut.svg" width="26" alt=""> Zoom in to the millisecond
Roll the mouse wheel until half a second fills the timeline, then drag an edge, or type an exact time such as `1:05.250`.

</td>
</tr>
</table>

Press `Space` to hear the whole reel with every sound before you export it.

<br>

## Look back at every match

The **Report** tab puts every kept moment of the folder on one page: goals, shots and saves counted per match, with your notes and drawings.

<p align="center">
  <img src="docs/images/report.jpg" alt="The Report tab: a table of goals, shots, saves and moments per match on the left, and a list of moments with pictures and notes on the right" width="100%">
  <br>
  <sub>Search by note, match or type. Click a moment to open it.</sub>
</p>

Press **Print** to put it on paper or save it as a PDF for the team.

<br>

## Export

| You get | How |
|---|---|
| **Separate clips** | One file per moment, named by match, time and type |
| **A joined reel** | All kept moments in match order |
| **An edited reel** | Your order, your music, one 1080p MP4 |

Clips and the joined reel come in **1080p** with exact cuts, or in **original quality**, copied without re-encoding. Original quality takes a fraction of the time, but a clip can start a few seconds early.

Tick **Time in the recording** to show a small clock such as `12:34` in the corner. It is off unless you ask for it.

Files go into a `highlights` folder next to your videos. The videos themselves are never changed.

<br>

## Private by design

- Everything runs on `127.0.0.1`. Other devices on your network cannot open it.
- Nothing is uploaded, and there is no tracking.
- The internet is needed once, to install.

<br>

## How well it works

Measured on 8 real matches (114 minutes, moving camera, found by sound alone):

| | |
|---|---|
| Goals suggested | 21 of 21 |
| Suggestions in total | 44, so about half are replays or near misses you reject |
| Time to check a 17-minute match | About 1 second, by sound |
| Edited reel of 42 seconds, 8 clips and 2 sounds | 12 seconds to export |

Times are from a laptop with an Intel Core Ultra 7 265U.

**What it does not do:** it is not a camera, does not follow the ball or name players, and does not count passes or possession. The numbers in the report are the moments you kept. It only knows football. Recordings with music already over them hide the cheers, so those need tagging by hand.

<br>

## Quick start

You need Windows 10 or 11, 8 GB of memory and about 600 MB of disk space.

1. Install Python 3.12, 3.13 or 3.14 from [python.org](https://www.python.org/downloads/).
2. Download this repository and unzip it to a normal folder.
3. Double-click `start.bat`. The first start installs what it needs, then your browser opens.
4. Choose a folder of match videos and press **Find moments in all**.

Press **Exit** at the top of the page when you are done.

<br>

## More

| Document | What is in it |
|---|---|
| [Guide](docs/GUIDE.md) | Every feature, all shortcuts, settings, troubleshooting, and how detection works |
| [Tech stack](docs/STACK.md) | What it is built with, and why |
| [Specification](docs/SPEC.md) | Rules, API and acceptance tests, for developers and coding agents |

Built with Python, FastAPI, FFmpeg, OpenCV, YOLOX and one HTML page without a framework. Licences of the bundled parts are listed at the end of the [guide](docs/GUIDE.md#licences).
