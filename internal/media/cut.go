package media

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

type CutRequest struct {
	ID      string  `json:"id"`    // caller-supplied, echoed in progress events
	Path    string  `json:"path"`  // source video
	Start   float64 `json:"start"` // seconds
	End     float64 `json:"end"`   // seconds
	OutDir  string  `json:"outDir"`
	OutName string  `json:"outName"` // basename WITHOUT extension; extension matches source container
	Precise bool    `json:"precise"` // false = fast trim (-c copy); v1 default
}

// Cut trims req.Path into OutDir and returns the absolute output path.
// onProgress is called with 0..100 as ffmpeg reports; it may be nil.
func Cut(ctx context.Context, req CutRequest, onProgress func(float64)) (string, error) {
	info, err := Probe(ctx, req.Path)
	if err != nil {
		return "", err
	}
	if err := ValidateRange(req.Start, req.End, info.Duration); err != nil {
		return "", err
	}
	name, err := SanitizeOutName(req.OutName)
	if err != nil {
		return "", err
	}
	if strings.TrimSpace(req.OutDir) == "" {
		return "", fmt.Errorf("no output folder selected")
	}
	outDir, err := filepath.Abs(req.OutDir)
	if err != nil {
		return "", err
	}
	if fi, err := os.Stat(outDir); err != nil || !fi.IsDir() {
		return "", fmt.Errorf("output folder does not exist: %s", outDir)
	}

	ext := info.Container
	if ext == "" {
		ext = "mp4"
	}
	out := uniquePath(filepath.Join(outDir, name+"."+ext))

	ffmpeg, err := FFmpegPath()
	if err != nil {
		return "", err
	}

	dur := req.End - req.Start
	cmd := exec.CommandContext(ctx, ffmpeg, BuildCutArgs(req.Path, out, req.Start, dur, req.Precise)...)
	hideWindow(cmd)

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return "", err
	}
	var stderr strings.Builder
	cmd.Stderr = &stderr

	if err := cmd.Start(); err != nil {
		return "", fmt.Errorf("could not start ffmpeg: %w", err)
	}
	readProgress(stdout, dur, onProgress)
	if err := cmd.Wait(); err != nil {
		os.Remove(out) // don't leave a truncated file behind
		msg := strings.TrimSpace(stderr.String())
		if msg == "" {
			msg = err.Error()
		}
		return "", fmt.Errorf("ffmpeg failed: %s", msg)
	}
	if onProgress != nil {
		onProgress(100)
	}
	return out, nil
}

// BuildCutArgs assembles the ffmpeg arg slice. The -ss placement is the whole
// point: BEFORE -i for fast (input/keyframe seek), AFTER -i for precise
// (decode-accurate seek).
//
// ponytail: "precise" here is a full re-encode of the range, not the
// re-encode-the-boundary-GOPs-and-copy-the-middle splice the spec describes for
// v2. Ceiling: a 2-hour precise cut re-encodes 2 hours. Upgrade path: split at
// the keyframes bracketing start/end, re-encode only those two segments, and
// concat-demux them with the copied middle.
func BuildCutArgs(src, out string, start, dur float64, precise bool) []string {
	args := []string{"-hide_banner", "-loglevel", "error", "-nostdin", "-nostats"}
	if precise {
		args = append(args, "-i", src, "-ss", secs(start), "-t", secs(dur),
			"-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac")
	} else {
		args = append(args, "-ss", secs(start), "-i", src, "-t", secs(dur),
			"-c", "copy", "-avoid_negative_ts", "make_zero")
	}
	return append(args, "-progress", "pipe:1", out)
}

func secs(v float64) string { return strconv.FormatFloat(v, 'f', 3, 64) }

var progressLine = regexp.MustCompile(`^out_time_(us|ms)=(-?\d+)$`)

// ParseProgress reads one `-progress pipe:1` line and returns percent complete.
// ffmpeg reports both out_time_us and out_time_ms in MICROseconds (out_time_ms
// is a long-standing misnomer), so both are treated the same.
func ParseProgress(line string, dur float64) (float64, bool) {
	line = strings.TrimSpace(line)
	if line == "progress=end" {
		return 100, true
	}
	m := progressLine.FindStringSubmatch(line)
	if m == nil || dur <= 0 {
		return 0, false
	}
	us, err := strconv.ParseFloat(m[2], 64)
	if err != nil || us < 0 {
		return 0, false
	}
	pct := us / 1e6 / dur * 100
	if pct > 100 {
		pct = 100
	}
	return pct, true
}

func readProgress(r io.Reader, dur float64, onProgress func(float64)) {
	sc := bufio.NewScanner(r)
	for sc.Scan() {
		if pct, ok := ParseProgress(sc.Text(), dur); ok && onProgress != nil {
			onProgress(pct)
		}
	}
	io.Copy(io.Discard, r)
}

// ValidateRange enforces 0 <= start < end <= duration.
func ValidateRange(start, end, duration float64) error {
	switch {
	case isNaNOrInf(start) || isNaNOrInf(end):
		return fmt.Errorf("cut range is not a number")
	case start < 0:
		return fmt.Errorf("start must be >= 0")
	case end <= start:
		return fmt.Errorf("end (%.3fs) must be after start (%.3fs)", end, start)
	case duration > 0 && end > duration+0.001:
		return fmt.Errorf("end (%.3fs) is past the end of the video (%.3fs)", end, duration)
	}
	return nil
}

func isNaNOrInf(f float64) bool { return f != f || f > 1e300 || f < -1e300 }

var (
	unsafeChars  = regexp.MustCompile(`[<>:"/\|?*\x00-\x1f]`)
	reservedName = regexp.MustCompile(`^(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$`)
)

// SanitizeOutName reduces caller input to a safe Windows basename (no
// extension). Rejects rather than silently rewrites, so the UI can say why.
func SanitizeOutName(name string) (string, error) {
	n := strings.TrimSpace(name)
	if n == "" {
		return "", fmt.Errorf("output name is empty")
	}
	if strings.ContainsAny(n, `/\`) {
		return "", fmt.Errorf("output name must not contain a path separator")
	}
	if n == "." || n == ".." || strings.Contains(n, "..") {
		return "", fmt.Errorf("output name must not contain %q", "..")
	}
	if unsafeChars.MatchString(n) {
		return "", fmt.Errorf(`output name must not contain < > : " | ? * or control characters`)
	}
	if reservedName.MatchString(strings.TrimSuffix(n, filepath.Ext(n))) || reservedName.MatchString(n) {
		return "", fmt.Errorf("%q is a reserved Windows device name", n)
	}
	if strings.HasSuffix(n, ".") || strings.HasSuffix(n, " ") {
		return "", fmt.Errorf("output name must not end with a dot or space")
	}
	if len(n) > 150 {
		return "", fmt.Errorf("output name is too long (max 150 characters)")
	}
	return n, nil
}

// uniquePath never overwrites: "clip.mp4" taken -> "clip (2).mp4", (3), ...
func uniquePath(p string) string {
	if _, err := os.Stat(p); os.IsNotExist(err) {
		return p
	}
	ext := filepath.Ext(p)
	base := strings.TrimSuffix(p, ext)
	for i := 2; i < 10000; i++ {
		c := fmt.Sprintf("%s (%d)%s", base, i, ext)
		if _, err := os.Stat(c); os.IsNotExist(err) {
			return c
		}
	}
	return p
}
