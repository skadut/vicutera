# Video Cutter — Setup and Install

A Windows desktop app that trims local video files by timestamp. Trimming runs
through an ffmpeg process on your own machine; nothing is uploaded and no
separate ffmpeg install is required.

---

## 1. For end users

### Install

1. Run `Video Cutter-1.0.0-installer.exe`.
2. On first run Windows may show **Windows protected your PC** — this build is
   unsigned. Select **More info**, then **Run anyway**.
3. The installer requires administrator rights and targets Windows 11 x64.
4. Accept the install folder or change it.

Default location:

```
C:\Program Files\Video Cutter\
```

Files installed there:

```
video-cutter.exe
ffmpeg.exe
ffprobe.exe
uninstall.exe
```

`ffmpeg.exe` and `ffprobe.exe` ship with the installer. Do not move the app
executable away from them.

### First-run check

1. Launch **Video Cutter** from the Start menu.
2. Click **Import videos** and pick a file. If the filmstrip appears and the
   Probe panel fills in with duration, codec and resolution, ffmpeg and ffprobe
   are both found and working.
3. If the app instead reports that `ffmpeg.exe` or `ffprobe.exe` was not found,
   see the troubleshooting table below.

### Uninstall

**Settings → Apps → Installed apps → Video Cutter → Uninstall**, or run
`C:\Program Files\Video Cutter\uninstall.exe`. The uninstaller removes
`video-cutter.exe`, `ffmpeg.exe`, `ffprobe.exe` and the install folder.

---

## 2. Using the app

1. **Import** — `Import videos`. Pick one file or several. Each file is probed
   for duration, codec, resolution and frame rate. With more than one file
   loaded a Source list appears; click an entry to make it the active file. Only
   the active file is trimmed; the others stay in the list.
2. **Set the range.**
   - Drag the `I` and `O` markers on the timeline.
   - Or type a timecode into the **In point** / **Out point** fields
     (`hh:mm:ss.mmm`, or `mm:ss`, or plain seconds — `90` and `01:30` are both
     accepted). Press Enter or click away to commit.
   - Or park the playhead and click **Set from playhead**.
   - **Presets** `10s / 20s / 30s / 60s` set the out point that far after the
     current in point, clamped to the end of the file.
   - A newly selected clip starts at in `0`, out `10s` (or the file length if
     shorter).
3. **Queue it** — `Add range to queue`. Add as many ranges from the same source
   as you need. Each queued row has an editable output name and its own
   **Export** button. **Add range to queue** pre-fills a name from the source
   file, suffixed `_01`, `_02`, and so on per source.
4. **Pick an output folder** — `Choose`, under Export. You must set one before
   exporting.
5. **Export** — `Export queue` runs every queued range one at a time. A progress
   bar tracks each one. `Clear finished` removes completed rows, and a failed
   row's button becomes **Retry**.
6. **Precise trim** — the checkbox in the top bar. It applies to ranges you add
   *after* ticking it; each queued row keeps the mode it was added with.

Keyboard: `Space` play/pause, `I` set in, `O` set out, `←` `→` nudge the
playhead by one frame (hold `Shift` for one second). With a marker focused, the
arrow keys nudge that marker, `Home`/`End` jump to the ends of the clip, and
`PageUp`/`PageDown` move one second.

### Fast trim vs precise trim

|  | Fast trim (default) | Precise trim |
| --- | --- | --- |
| ffmpeg command | `-ss <start> -i <src> -t <dur> -c copy` | `-i <src> -ss <start> -t <dur> -c:v libx264 -c:a aac` |
| Speed | Near-instant, and the same for a 10-minute file as for a 2-hour one | Re-encodes the whole selected range; a 2-hour selection takes as long as encoding 2 hours takes |
| Start accuracy | Seeks to the keyframe at or before your in point — the clip can start up to about one GOP early | Frame-accurate |
| Quality | Bit-identical to the source | Re-encoded at CRF 18, `veryfast` preset |

The keyframe caveat is the one that surprises people. With fast trim, an in
point at 30.00s on a file with 2-second keyframes can produce a clip that starts
at 28.00s and is correspondingly longer. Video and audio stay in sync; the clip
is just not where you asked it to start. If the exact start matters, tick
**Precise trim** for that range.

Output container and codec follow the source file — an `.mkv` source produces an
`.mkv` output with the same codecs (fast trim) or H.264/AAC (precise trim). v1
does not transcode to a different format.

Output files never overwrite. If `clip.mp4` already exists in the output folder,
the result is `clip (2).mp4`, then `clip (3).mp4`, and so on. An output name
containing `\ / : * ? " < > |`, a reserved Windows device name (`CON`, `NUL`,
`LPT1`, …), a trailing dot or space, or `..`, is rejected by the backend with an
explanatory error rather than silently rewritten.

---

## 3. For developers

### Prerequisites

| Requirement | Notes |
| --- | --- |
| Windows 11 x64 | The product is Windows-only; `internal/media/plat_windows.go` hides the ffmpeg console window via `CREATE_NO_WINDOW`, and the installer hard-fails on non-x64. |
| Go 1.21+ | `go.mod` declares `go 1.21`. |
| Wails CLI v2 | `go install github.com/wailsapp/wails/v2/cmd/wails@latest`. Not installed and not on `PATH` on this machine; `$(go env GOPATH)\bin` must be on `PATH`, and a new shell is needed afterwards. |
| WebView2 runtime | Present on Windows 11 by default. |
| NSIS | Only for `wails build -nsis`. Not installed on this machine (`makensis` is absent). |
| Node.js | **Not** needed to build the app. Only needed to run the optional frontend self-check. |

The Wails Go module is pinned to `v2.9.2` in `go.mod`.

The frontend has no build step and no bundler. `wails.json` lists
`npm install` / `npm run build` as the frontend hooks, but `frontend/package.json`
defines both as no-ops that only print a message. The real UI is four static
files in `frontend/dist` (`index.html`, `app.css`, `app.js`, `timecode.js`),
embedded into the Go binary by `//go:embed all:frontend/dist` in `main.go`.

### Clone and fetch ffmpeg

```powershell
git clone <repo-url> D:\_Dev\_Gitlab\video-cutter
cd D:\_Dev\_Gitlab\video-cutter
```

Two ways to supply ffmpeg. Pick one.

**A — beside the binary** (what the installer does). The app looks in its own
folder first, so for a dev build this means dropping the two exes next to the
built exe.

**B — embedded in the binary.** Drop both exes into `internal/media/bin/`
*before* `wails build`; they are compiled into the executable and extracted to
`%TEMP%\video-cutter-bin\` on first use. This makes the binary roughly 80MB
larger.

Either way, fetch them with the script:

```powershell
.\scripts\fetch-ffmpeg.ps1
```

Parameters:

| Parameter | Effect |
| --- | --- |
| *(none)* | Downloads `https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip`, extracts the first `ffmpeg.exe` and `ffprobe.exe` it finds, and copies them into `build\bin\`. Exits early if both files are already there. |
| `-Force` | Re-downloads and overwrites even when both files already exist. |
| `-ExpectedSha256 <hex>` | Verifies the downloaded archive's SHA-256 before extracting; a mismatch throws. Omit it and the script prints the hash but does not check it. |

Both `ffmpeg.exe` and `ffprobe.exe` land in `build\bin\`. Note that `build\bin\`
is **not** on the runtime search path — it is the input the NSIS installer and
the packaging wiring read from, not a place the app itself looks. To have a
`wails build` output resolve ffmpeg without embedding, place the two exes beside
the produced `video-cutter.exe` (or in a `bin\` subfolder next to it).

Binaries are gitignored (`*.exe`, `build/bin/`, `internal/media/bin/*.exe`) and
must never be committed — about 80MB together.

### Runtime ffmpeg discovery

`internal/media/binaries.go` resolves `ffmpeg.exe` and `ffprobe.exe`
independently, in this order, caching the first hit per tool name:

1. `<exeDir>\ffmpeg.exe` — the app executable's own directory.
2. `<exeDir>\bin\ffmpeg.exe`.
3. The embedded copy, extracted to `%TEMP%\video-cutter-bin\`. The extract is
   skipped when a file of the same name and byte size is already present. A
   build compiled with nothing in `internal/media/bin/` fails this step with
   `not bundled` and falls through to PATH.
4. `PATH`, via `exec.LookPath`.

If none hit, the error names every location tried, for example:

```
ffmpeg.exe not found. Searched: [C:\app\ffmpeg.exe C:\app\bin\ffmpeg.exe embedded:ffmpeg.exe (not bundled) PATH]
```

`ffprobe.exe` fails the same way with its own name. Both are required: ffprobe
runs on import for duration/codec/resolution, ffmpeg for thumbnails and for the
cut itself.

### Run in development

```powershell
wails dev
```

Hot-reloads the Go backend and serves `frontend/dist`. `frontend:dev:serverUrl`
is `auto` in `wails.json` and the frontend `dev` script is a no-op, so there is
no JS dev server to attach to — edit `frontend/dist/app.js` and reload the
webview.

`window.go.main.App` does not exist when the UI is opened in a normal browser
instead of the Wails webview. The app detects this and shows "Backend
unavailable - running outside the app.": import, thumbnails, preview and export
are disabled, while the timeline and trim math still work.

### Build

```powershell
wails build
```

Produces `build\bin\video-cutter.exe`. A bare `wails build` does **not** run the
NSIS step, so this binary has no bundled ffmpeg unless you embedded it (option B
above) or placed the exes beside it.

```powershell
wails build -nsis
```

Produces the installer in the repo root:

```
Video Cutter-1.0.0-installer.exe
```

The name and version come from `PRODUCT_NAME` / `PRODUCT_VERSION` in
`build/windows/installer/project.nsi`, falling back to `Video Cutter` and `1.0.0`
when `defines.nsh` is absent. `wails build -nsis` needs `makensis` on `PATH`.

Artifact locations:

| Artifact | Path |
| --- | --- |
| App binary | `build\bin\video-cutter.exe` |
| ffmpeg staging dir | `build\bin\` (holds `ffmpeg.exe` and `ffprobe.exe` after the fetch script) |
| NSIS installer | `Video Cutter-1.0.0-installer.exe` in the repo root |
| Embedded-asset source | `internal/media/bin\` (gitignored, `all:`-embedded) |

The installer writes per-machine to `%ProgramFiles%\Video Cutter\`
(`$PROGRAMFILES64\${PRODUCT_NAME}`), requires admin
(`RequestExecutionLevel admin`), and aborts on non-x64 with "Video Cutter
requires Windows 11 x64."

### Verify the installer template after the first `wails build -nsis`

`wails build -nsis` may regenerate or merge `build/windows/installer/project.nsi`
and its generated `defines.nsh`. After the first run, confirm that:

- The two extra-file lines survived in the Install section (`FFMPEG_DIR` is
  `..\..\bin`, i.e. `build\bin\`):

```nsis
File "${FFMPEG_DIR}\ffmpeg.exe"
File "${FFMPEG_DIR}\ffprobe.exe"
```

- The Uninstall section still deletes `ffmpeg.exe` and `ffprobe.exe`.
- The produced installer is named `Video Cutter-1.0.0-installer.exe` and the app
  executable inside it is `video-cutter.exe` (`PRODUCT_EXE`), matching
  `outputfilename` in `wails.json`.

> **Unverified.** No `wails build -nsis` has been run against this repo — neither
> NSIS nor the Wails CLI is installed on the machine where this document was
> written — so whether the generated template preserves those `File` entries is
> unconfirmed. Check them the first time you package.

---

## 4. Running the checks

Go tests. They need no ffmpeg — they cover cut-argument construction, output-name
sanitisation, range validation and progress parsing:

```powershell
go build ./...
go test ./internal/media/...
```

Expected: `ok  	video-cutter/internal/media`.

Frontend self-check. Needs Node.js. Covers timecode formatting and parsing,
clamping, marker-crossing rules, percent conversion and presets:

```powershell
node frontend/dist/timecode.test.mjs
```

Expected: `56 passed, 0 failed`, exit code 0.

---

## 5. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Error `ffmpeg.exe not found. Searched: [...]` (or the same for `ffprobe.exe`) listing the exe directory, a `bin` subfolder, `embedded:...` and `PATH` | The binary is in none of the four discovery locations. The message lists exactly what was checked. | Put `ffmpeg.exe` and `ffprobe.exe` in the folder holding `video-cutter.exe`, or in a `bin\` subfolder of it, or on `PATH`. Both files are needed. |
| Error mentions `embedded:ffmpeg.exe (not bundled)` | That build was compiled with an empty `internal/media/bin\`. | Run `.\scripts\fetch-ffmpeg.ps1`, copy both exes into `internal/media/bin\`, then rebuild. |
| Preview area blank, or shows "Inline preview could not load this file. The filmstrip and trim controls below still work — export is unaffected." | The inline `<video>` element could not load the file. | Known unverified path — see the note below. Trim using the filmstrip and timecode fields instead; export does not depend on the preview. |
| Filmstrip shows "Thumbnails unavailable for this file" | ffmpeg failed to grab frames from that file (unsupported codec, damaged file). | Confirm the file plays elsewhere. Probing and cutting use the same ffmpeg, so a file that fails here will likely fail to cut too. |
| Windows shows "Windows protected your PC" on first launch | The build is unsigned. | **More info → Run anyway.** The permanent fix is code signing — see deferred items. |
| Installer completes but the app cannot find ffmpeg | The NSIS `File` entries for ffmpeg were dropped when the template was regenerated, so nothing was installed beside the app. | Confirm `ffmpeg.exe` and `ffprobe.exe` are in `%ProgramFiles%\Video Cutter\`, restore the `File` lines in `project.nsi`, re-run `wails build -nsis`. |
| `wails: command not found` | The Wails CLI is not installed, or `$(go env GOPATH)\bin` is not on `PATH`. | `go install github.com/wailsapp/wails/v2/cmd/wails@latest`, add `%USERPROFILE%\go\bin` to `PATH`, open a new shell. |
| `makensis` not found during `wails build -nsis` | NSIS is not installed. | Install NSIS and ensure `makensis.exe` is on `PATH`. |
| Importing several files warns "Could not probe <name>" | That one file failed ffprobe. | The other files still import. Retry with a file ffprobe can read. |
| Cut output starts before the in point and is slightly longer | Fast trim seeks to the keyframe at or before the in point and copies from there. This is inherent to stream-copy trimming, not a bug. | Tick **Precise trim** for that range — re-encodes, frame-accurate, slower. |
| Export refuses to start: "Choose an output folder before exporting." | No output folder selected. | Click **Choose** under Export. |
| Output row turns red with a message such as `ffmpeg failed: ...` | ffmpeg exited non-zero; the truncated output file is deleted and ffmpeg's own stderr is shown in the row. | Read the stderr text — hover the row for the full message. Common causes: unsupported source codec, disk full, output folder removed mid-run. The button becomes **Retry**. |
| "Backend unavailable - running outside the app." | The UI is open in a normal browser rather than the Wails webview, so `window.go.main.App` does not exist. | Launch via `wails dev` or the built executable, not by opening `index.html` directly. |

> **Unverified — inline preview.** `toMediaSrc` in `frontend/dist/app.js`
> builds `http://wails.localhost/<drive>/<path>` on the assumption that the Wails
> asset server maps that URL onto the real file. This has not been confirmed
> against a real build. If it is wrong, the `<video>` element fires `error`,
> hides itself and shows the note above; the filmstrip, trim controls and export
> are unaffected either way. The fix point is `toMediaSrc`, around line 144 of
> `frontend/dist/app.js`.

---

## 6. Known limits and deferred work

- **Precise trim re-encodes the whole selected range.** The spec describes a
  boundary splice (re-encode the two GOPs bracketing in and out, stream-copy the
  middle) for v2; v1 uses `libx264`/`aac` across the entire range, which is
  simpler and exact but re-encodes everything. A one-hour precise cut encodes
  for an hour. `internal/media/cut.go` carries a `ponytail:` comment naming the
  upgrade path.
- **Fast trim snaps to keyframes**, off by up to roughly one GOP.
- **One source per range.** Several files can be imported and switched between,
  but each queued range belongs to a single source file. There is no
  concatenation of multiple clips into one output.
- **No filters.** No crop, scale or text overlay. Roadmap v3.
- **Passthrough only.** Fast trim does not transcode to a different container or
  codec; the output matches the source extension and codecs.
- **Code signing is deferred, not forgotten.** Unsigned builds trigger
  SmartScreen. The spec prices an OV certificate (roughly $100–300/year from
  Sectigo/DigiCert) against Microsoft Azure Trusted Signing, which is cheaper
  for individual developers.
- **Windows 11 x64 only.** The Go build tags (`plat_windows.go` / `plat_other.go`)
  let the media package compile on other hosts, but the installer hard-fails on
  non-x64 and the shipped product targets Windows 11.
- **Everything depends on ffmpeg resolving.** Preview, thumbnails, probing and
  export all fail together if neither binary is found. There is no fallback.

---

## 7. Where the code is

| Path | Role |
| --- | --- |
| `main.go` | Wails app setup, window options, embeds `frontend/dist` |
| `app.go` | Bindings exposed to the frontend: `Probe`, `Thumbnails`, `Cut`, `PickVideos`, `PickOutputDir`; emits `cut:progress` / `cut:done` / `cut:error` |
| `internal/media/binaries.go` | ffmpeg/ffprobe discovery and embedded extraction |
| `internal/media/probe.go` | ffprobe metadata read |
| `internal/media/cut.go` | Cut argument construction, progress parsing, range validation, output-name sanitisation, unique-path logic |
| `internal/media/thumbs.go` | Filmstrip frame extraction (base64 JPEG data URIs, up to 4 parallel workers) |
| `internal/media/media_test.go` | Unit tests, no ffmpeg needed |
| `frontend/dist/` | The entire UI — static HTML/CSS/JS, no build step |
| `frontend/dist/timecode.js` | Timecode parse/format, clamping, presets |
| `frontend/dist/timecode.test.mjs` | Frontend self-check |
| `scripts/fetch-ffmpeg.ps1` | Downloads and stages ffmpeg into `build\bin\` |
| `build/windows/installer/project.nsi` | NSIS installer: install dir, registry metadata, extra ffmpeg files, uninstaller |
| `video-cutter-app-spec.md` | Original spec and roadmap |

See `README.md` and `build/README.md` for the short versions.
