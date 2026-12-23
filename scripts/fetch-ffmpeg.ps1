[CmdletBinding()]
param(
    [string]$ExpectedSha256,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$destination = Join-Path $repoRoot 'build\bin'
$archive = Join-Path $env:TEMP 'video-cutter-ffmpeg-essentials.zip'
$url = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'

try {
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    $ffmpeg = Join-Path $destination 'ffmpeg.exe'
    $ffprobe = Join-Path $destination 'ffprobe.exe'
    if ((Test-Path $ffmpeg) -and (Test-Path $ffprobe) -and -not $Force) {
        Write-Host "ffmpeg.exe and ffprobe.exe already exist in $destination; nothing to do."
        exit 0
    }

    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $archive -UseBasicParsing
    $actualSha256 = (Get-FileHash -Path $archive -Algorithm SHA256).Hash
    Write-Host "Archive SHA256: $actualSha256"
    if ($ExpectedSha256 -and ($actualSha256 -ne $ExpectedSha256.ToUpperInvariant())) {
        throw "SHA256 mismatch. Expected $ExpectedSha256, got $actualSha256."
    }

    $extract = Join-Path $env:TEMP 'video-cutter-ffmpeg-extract'
    if (Test-Path $extract) { Remove-Item -Recurse -Force $extract }
    Expand-Archive -Path $archive -DestinationPath $extract -Force
    $foundFfmpeg = Get-ChildItem -Path $extract -Filter 'ffmpeg.exe' -File -Recurse | Select-Object -First 1
    $foundFfprobe = Get-ChildItem -Path $extract -Filter 'ffprobe.exe' -File -Recurse | Select-Object -First 1
    if ($null -eq $foundFfmpeg -or $null -eq $foundFfprobe) {
        throw 'The extracted archive did not contain both ffmpeg.exe and ffprobe.exe.'
    }
    Copy-Item $foundFfmpeg.FullName $ffmpeg -Force
    Copy-Item $foundFfprobe.FullName $ffprobe -Force
    Write-Host "Installed ffmpeg.exe and ffprobe.exe in $destination"
}
catch {
    Write-Error "FFmpeg fetch failed: $($_.Exception.Message)"
    exit 1
}
finally {
    if (Test-Path $archive) { Remove-Item $archive -Force }
}
