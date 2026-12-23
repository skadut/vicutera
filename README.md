# Video Cutter

Video Cutter is a Windows desktop app that trims local video files by timestamp using a bundled ffmpeg process. It does not upload media or require a separate ffmpeg installation.

## Prerequisites

- Windows 11 x64
- Go 1.21+
- Wails CLI: `go install github.com/wailsapp/wails/v2/cmd/wails@latest`
- NSIS for installer builds

Fetch the small static ffmpeg build before development or packaging:

```powershell
.\scripts\fetch-ffmpeg.ps1
```

This puts `ffmpeg.exe` and `ffprobe.exe` in `build\bin\`.

## Commands

```powershell
wails dev
wails build
wails build -nsis
```

The installer places both ffmpeg binaries beside the app executable in `%ProgramFiles%\Video Cutter\`.

Unsigned builds may show Windows SmartScreen’s “Windows protected your PC” warning on first launch. Select **More info** → **Run anyway**. Signing is deferred; an OV certificate (about $100–300/year) or Azure Trusted Signing removes the warning.
