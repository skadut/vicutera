package media

import (
	"context"
	"encoding/base64"
	"fmt"
	"os/exec"
	"runtime"
	"strings"
	"sync"
)

const (
	minThumbs = 2
	maxThumbs = 60
)

// Thumbnails grabs `count` evenly spaced frames and returns them as
// data:image/jpeg;base64 URIs, in timeline order.
func Thumbnails(ctx context.Context, path string, count int) ([]string, error) {
	info, err := Probe(ctx, path)
	if err != nil {
		return nil, err
	}
	if count < minThumbs {
		count = minThumbs
	}
	if count > maxThumbs {
		count = maxThumbs
	}
	ffmpeg, err := FFmpegPath()
	if err != nil {
		return nil, err
	}

	// Sample at the midpoint of each slice so the first frame isn't a black
	// fade-in and the last isn't past EOF.
	out := make([]string, count)
	errs := make([]error, count)
	slice := info.Duration / float64(count)

	workers := runtime.NumCPU()
	if workers > 4 {
		workers = 4
	}
	jobs := make(chan int)
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range jobs {
				uri, err := grabFrame(ctx, ffmpeg, path, (float64(i)+0.5)*slice)
				out[i], errs[i] = uri, err
			}
		}()
	}
	for i := 0; i < count; i++ {
		jobs <- i
	}
	close(jobs)
	wg.Wait()

	for i, err := range errs {
		if err != nil {
			return nil, fmt.Errorf("thumbnail %d/%d failed: %w", i+1, count, err)
		}
	}
	return out, nil
}

func grabFrame(ctx context.Context, ffmpeg, path string, at float64) (string, error) {
	cmd := exec.CommandContext(ctx, ffmpeg,
		"-hide_banner", "-loglevel", "error", "-nostdin",
		"-ss", secs(at), // fast seek: before -i
		"-i", path,
		"-frames:v", "1",
		"-vf", "scale=160:-1",
		"-f", "image2", "-c:v", "mjpeg",
		"pipe:1",
	)
	hideWindow(cmd)
	var stderr strings.Builder
	cmd.Stderr = &stderr
	jpg, err := cmd.Output()
	if err != nil {
		return "", fmt.Errorf("%w: %s", err, strings.TrimSpace(stderr.String()))
	}
	if len(jpg) == 0 {
		return "", fmt.Errorf("ffmpeg produced no frame at %.2fs", at)
	}
	return "data:image/jpeg;base64," + base64.StdEncoding.EncodeToString(jpg), nil
}
