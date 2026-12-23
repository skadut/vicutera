# Video Cutter — Project Summary

Orientation for an agent or developer picking this repo up cold. Read this
before changing anything; `DOCS.md` covers setup and install, `README.md` the
short build commands.

## Purpose

A Windows desktop app that trims video by timestamp. Import a file, mark in/out
ranges on a timeline, export trimmed clips. Everything runs locally — no upload,
no server, no separate ffmpeg install for the end user.

The design constraint that explains most decisions: **ffmpeg ships inside the
installer**, and the app must find it without the user configuring anything.

## Stack

Wails v2.9.2 wraps a Go backend in the OS-native WebView2 control. The UI is
HTML/CSS/JS but the artifact is one native Go executable — no Electron, no
Chromium bundle. ffmpeg runs as a subprocess via `os/exec`.

## Layout

```
main.go                      Wails bootstrap, //go:embed all:frontend/dist
app.go                       Bound methods + event emission (the API surface)
wails.json                   Wails project config
internal/media/
  probe.go                   ffprobe JSON -> VideoInfo
  thumbs.go                  Filmstrip frames, bounded worker pool
  cut.go                     Cut engine, arg building, progress parsing
  binaries.go                ffmpeg/ffprobe discovery + embed extraction
  plat_windows.go            HideWindow / CREATE_NO_WINDOW
  plat_other.go              Non-Windows stubs (keeps the tree compiling)
  media_test.go              Pure-function tests, no ffmpeg needed
  bin/.gitkeep               Optional embed drop point (binaries gitignored)
frontend/dist/               Static files, NO build step
  index.html app.css app.js
  timecode.js                Pure functions: parse/format/clamp
  timecode.test.mjs          node --test, DOM-free
build/windows/installer/     NSIS packaging
scripts/fetch-ffmpeg.ps1     Downloads static ffmpeg into build\bin\
```

## How a cut flows

```
PickVideos -> Probe -> Thumbnails -> [user marks ranges] -> Cut (per segment)
```

1. `PickVideos()` opens a native dialog, returns paths.
2. `Probe(path)` shells `ffprobe`, returns `VideoInfo`.
3. `Thumbnails(path, n)` produces base64 JPEG data URIs for the filmstrip.
4. The user sets in/out by dragging, typing a timecode, or a duration preset,
   then queues one or more segments.
5. `Cut(req)` runs ffmpeg per segment, streaming progress back as events.

## API surface (`app.go`) — the contract between Go and JS

Changing any of this breaks the frontend. Both sides were written against it.

```go
Probe(path string) (VideoInfo, error)
Thumbnails(path string, count int) ([]string, error)   // data:image/jpeg;base64,...
Cut(req CutRequest) (string, error)                    // returns actual output path
PickVideos() ([]string, error)
PickOutputDir() (string, error)
```

```go
VideoInfo   { path, name, duration, codec, container, width, height, fps, sizeBytes }
CutRequest  { id, path, start, end, outDir, outName, precise }
```

Times are **seconds as float64**. `outName` is a basename with no extension.
`Cut` takes a struct — the frontend passes a plain object, not a JSON string.

Events, emitted from `app.go` and consumed via `window.runtime.EventsOn`:

| Event | Payload |
| --- | --- |
| `cut:progress` | `{id, percent}` — 0..100 |
| `cut:done` | `{id, output}` |
| `cut:error` | `{id, message}` |

## Cut modes

| Mode | Command shape | Tradeoff |
| --- | --- | --- |
| Fast (default) | `-ss` **before** `-i`, `-c copy` | Near-instant, no quality loss; snaps to the nearest keyframe, up to ~1 GOP off |
| Precise | `-ss` **after** `-i`, libx264 + aac | Frame-accurate; re-encodes, so slow and lossy |

`-ss` placement is the classic bug in this kind of code — before `-i` is a fast
seek, after `-i` is an accurate one. `TestBuildCutArgs` asserts the index
position of both. Do not "tidy" it.

Precise trim is currently a **full re-encode of the range**, not the
boundary-segment splice the spec describes. That ceiling is marked with a
`ponytail:` comment in `cut.go` naming the v2 upgrade path.

## ffmpeg resolution

`binaries.go` searches, in order:

1. `<exeDir>\ffmpeg.exe`
2. `<exeDir>\bin\ffmpeg.exe`
3. Embedded copy, extracted to `%TEMP%\video-cutter-bin\`
4. `PATH`

Both `ffmpeg.exe` and `ffprobe.exe` are required. On failure the error lists
every path searched — surface it to the user verbatim.

**Trap:** `scripts/fetch-ffmpeg.ps1` writes into `build\bin\`, which is a
*packaging staging dir*, not a runtime search path. `wails dev` / `wails build`
will not find ffmpeg there. Copy the pair next to the built exe, or drop them in
`internal/media/bin/` to embed. The installed app is fine — NSIS places them in
the install dir beside the exe.

Binaries are ~80MB and **never committed** (`.gitignore` blocks `*.exe`).

## Invariants — do not simplify these away

- ffmpeg is invoked with `exec.CommandContext` and an **explicit arg slice**.
  Never build a shell string; source paths are user-supplied.
- `SanitizeOutName` rejects path separators, `..`, ADS colons, reserved Windows
  device names (`CON`, `PRN`, `NUL`, `COM1-9`, `LPT1-9`), trailing dots/spaces.
- `ValidateRange` enforces `0 <= start < end <= duration`.
- Output is **never overwritten** — `uniquePath` suffixes ` (2)`, ` (3)`, up to
  9999. `Cut` returns the path actually used, so the UI can show the truth.
- `HideWindow` / `CREATE_NO_WINDOW` keeps console windows from flashing.
- Frontend must tolerate `window.go` / `window.runtime` being absent so the page
  opens in a plain browser; it degrades to a "backend unavailable" banner.

## Tests

Two runnable checks, no frameworks:

```bash
go test ./internal/media/...            # passes WITHOUT ffmpeg or a sample video
node frontend/dist/timecode.test.mjs    # 56 assertions
```

The Go tests cover name sanitization, range validation, fast-vs-precise arg
construction, progress parsing, and frame-rate parsing (`30000/1001`). The node
test covers timecode round-tripping and marker cross-clamping — it caught a real
bug during development where dragging `out` past `in` pushed the wrong marker.

## Scope

Shipped (v1): single import, fast trim default, passthrough codec/container,
multiple segments per source, precise trim as a full re-encode.

Deferred: multi-clip concatenation and true boundary-splice precise trim (v2);
crop and text overlay (v3); code signing — unsigned builds trigger SmartScreen
on first launch.

## Unverified

Neither the `wails` CLI nor NSIS is installed on the machine this was written
on, so these were never executed end to end:

- The NSIS template may regenerate or merge `project.nsi` on the first
  `wails build -nsis`. Confirm the ffmpeg `File` entries survive.
- The inline preview builds an `http://wails.localhost/<drive>/<path>` URL. If
  it 404s the player hides itself and the filmstrip still works; export is
  unaffected. Fix point is `toMediaSrc` in `frontend/dist/app.js`.
