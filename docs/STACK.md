# Tech stack

Vicutera is a web page on a small Python server, shown in its own window or in the browser. Both run directly on Windows, on the CPU, and nothing is uploaded.

## Components

| Part | Choice | Tested version | Why this one |
|---|---|---|---|
| Runtime | Python, in a local `.venv` | 3.14 (3.10+ expected to work) | The AI and video libraries are Python-first |
| Server | FastAPI + Uvicorn + Starlette | 0.168.4 / 0.58.0 / 1.11.2 | Small, and serves video with byte ranges, so seeking works |
| UI | One HTML file, plain JavaScript | none | No build step; markup, style and script are one file an agent can read |
| Fonts and icons | Sofia Sans, Sofia Sans Semi Condensed and SVG icons in `static/` | none | Self-hosted, so the page makes no outside request |
| Video cutting | FFmpeg via `imageio-ffmpeg` | 0.8.2 | The Windows package carries `ffmpeg.exe`, so there is no separate install |
| Motion analysis | OpenCV + NumPy | 5.1.0 / 2.5.5 | Background subtraction suits a fixed camera and is cheap on a CPU |
| Object detection | YOLOX-S on ONNX Runtime (CPU) | 1.32.0 | Finds people and ball without PyTorch; model is a 34 MB file |
| Sound analysis | NumPy on 16 kHz mono audio | 2.5.5 | Loudness jumps and whistle tones need no model |
| Learning | Logistic regression in NumPy | 2.5.5 | Works from about 16 answers, retrains instantly |
| Storage | SQLite (Python standard library) | built in | One local file, no database service |
| Own window | pywebview on Microsoft WebView2 | 6.2.1 | Shows the same page. WebView2 is already part of Windows, so no browser is packed |
| Setup file | PyInstaller, then Inno Setup | 6.22.3 / 6 | Packs Python and all libraries; installs for one user without an administrator |

## Why not the alternatives

| Alternative | Reason to skip it now |
|---|---|
| Docker on Windows | Reading Windows folders through a mount is slow, and there is no GPU to justify the setup |
| Electron or Tauri | Same speed for cutting and AI. Both would still need the Python part packed beside them |
| Ultralytics YOLO | Good, but AGPL-3.0 and pulls in PyTorch. YOLOX is Apache-2.0 |
| OSL-ActionSpotting | Aimed at training and evaluation on broadcast footage; heavy without a GPU |
| YAMNet or PANNs for sound | Could separate cheering from shouting. Add in phase 4 if loudness alone gives false alarms |

## Hardware

| Item | Need |
|---|---|
| Processor | Any recent 4-core laptop CPU |
| Memory | 8 GB |
| GPU | None |
| Disk | About 600 MB for the app, plus your clips |
| Internet | None with the setup file. Only for the first install with Python |

## Measured speed

On 2 cloud CPU cores, a 10-minute 720p synthetic video took 15 seconds to analyse. YOLOX-S took about 240 ms per frame, and runs only on the few seconds around each candidate. Expect 1080p or HEVC recordings to take longer.

Without goal boxes only the sound is analysed. A real 13-minute 1080p match took about 1 second on the owner's Windows PC.

## Licences

| Component | Licence |
|---|---|
| YOLOX-S model | Apache-2.0 |
| FastAPI, ONNX Runtime | MIT |
| OpenCV | Apache-2.0 |
| Sofia Sans, Sofia Sans Semi Condensed | SIL Open Font License |
| pywebview | BSD-3-Clause |
| FFmpeg build with x264 | GPL. Fine for private use; check it before distributing the app or its setup file |
