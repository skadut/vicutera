package media

import (
	"embed"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sync"
)

// bin/ is normally empty in git (see .gitignore) — the real ffmpeg.exe/ffprobe.exe
// are ~80MB and are dropped in by the packaging step. "all:" makes the embed
// compile even when the dir holds nothing but .gitkeep.
//
//go:embed all:bin
var embeddedBin embed.FS

var (
	resolveOnce sync.Map // name -> resolved path
	extractMu   sync.Mutex
)

// FFmpegPath resolves ffmpeg.exe, FFprobePath resolves ffprobe.exe.
func FFmpegPath() (string, error)  { return lookupTool("ffmpeg") }
func FFprobePath() (string, error) { return lookupTool("ffprobe") }

func lookupTool(name string) (string, error) {
	if v, ok := resolveOnce.Load(name); ok {
		return v.(string), nil
	}
	p, err := resolveTool(name)
	if err != nil {
		return "", err
	}
	resolveOnce.Store(name, p)
	return p, nil
}

// resolveTool searches, in order: next to the exe, ./bin next to the exe,
// the embedded copy (extracted to temp), then PATH.
func resolveTool(name string) (string, error) {
	exeName := name + exeSuffix
	var searched []string

	if exe, err := os.Executable(); err == nil {
		dir := filepath.Dir(exe)
		for _, c := range []string{filepath.Join(dir, exeName), filepath.Join(dir, "bin", exeName)} {
			searched = append(searched, c)
			if isRegularFile(c) {
				return c, nil
			}
		}
	}

	if p, err := extractEmbedded(exeName); err == nil {
		return p, nil
	} else {
		searched = append(searched, "embedded:"+exeName+" ("+err.Error()+")")
	}

	if p, err := lookPath(exeName); err == nil {
		return p, nil
	}
	searched = append(searched, "PATH")

	return "", fmt.Errorf("%s not found. Searched: %v", exeName, searched)
}

func extractEmbedded(exeName string) (string, error) {
	data, err := fs.ReadFile(embeddedBin, "bin/"+exeName)
	if err != nil {
		return "", fmt.Errorf("not bundled")
	}
	extractMu.Lock()
	defer extractMu.Unlock()
	dir := filepath.Join(os.TempDir(), "video-cutter-bin")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	dst := filepath.Join(dir, exeName)
	if fi, err := os.Stat(dst); err == nil && fi.Size() == int64(len(data)) {
		return dst, nil
	}
	if err := os.WriteFile(dst, data, 0o755); err != nil {
		return "", err
	}
	return dst, nil
}

func isRegularFile(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.Mode().IsRegular()
}
