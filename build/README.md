# Build assets

`wails build -nsis` may regenerate or merge parts of `build/windows/installer/project.nsi` and its generated defines. Run it once after installing Wails, then verify that the generated template preserves the extra `File` entries for `ffmpeg.exe` and `ffprobe.exe`.

Before `wails build` or `wails dev`, run `scripts/fetch-ffmpeg.ps1`. It places the tools in `build/bin/`, which is the packaging input expected by this project. The NSIS installer copies both files directly alongside the installed app executable:

`%ProgramFiles%\Video Cutter\video-cutter.exe`
`%ProgramFiles%\Video Cutter\ffmpeg.exe`
`%ProgramFiles%\Video Cutter\ffprobe.exe`

The installer targets Windows 11 x64, installs per-machine under Program Files, and registers Add/Remove Programs metadata. No separate ffmpeg installation is required.

Unsigned builds can trigger Windows SmartScreen with “Windows protected your PC” on first launch. Choose **More info** → **Run anyway**. Signing is deferred; an OV certificate (about $100–300/year) or Azure Trusted Signing removes this warning.
