package media

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

type VideoInfo struct {
	Path      string  `json:"path"`
	Name      string  `json:"name"`
	Duration  float64 `json:"duration"` // seconds
	Codec     string  `json:"codec"`
	Container string  `json:"container"` // file extension without dot
	Width     int     `json:"width"`
	Height    int     `json:"height"`
	FPS       float64 `json:"fps"`
	SizeBytes int64   `json:"sizeBytes"`
}

type ffprobeOut struct {
	Format struct {
		Duration string `json:"duration"`
		Size     string `json:"size"`
	} `json:"format"`
	Streams []struct {
		CodecType    string `json:"codec_type"`
		CodecName    string `json:"codec_name"`
		Width        int    `json:"width"`
		Height       int    `json:"height"`
		AvgFrameRate string `json:"avg_frame_rate"`
		RFrameRate   string `json:"r_frame_rate"`
		Duration     string `json:"duration"`
	} `json:"streams"`
}

// Probe reads container/stream metadata via ffprobe.
func Probe(ctx context.Context, path string) (VideoInfo, error) {
	fi, err := statSource(path)
	if err != nil {
		return VideoInfo{}, err
	}
	probe, err := FFprobePath()
	if err != nil {
		return VideoInfo{}, err
	}

	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, probe,
		"-v", "error",
		"-print_format", "json",
		"-show_format",
		"-show_streams",
		path,
	)
	hideWindow(cmd)
	var stderr strings.Builder
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		return VideoInfo{}, fmt.Errorf("ffprobe failed: %w: %s", err, strings.TrimSpace(stderr.String()))
	}

	var p ffprobeOut
	if err := json.Unmarshal(out, &p); err != nil {
		return VideoInfo{}, fmt.Errorf("ffprobe output not JSON: %w", err)
	}

	info := VideoInfo{
		Path:      path,
		Name:      filepath.Base(path),
		Container: strings.TrimPrefix(strings.ToLower(filepath.Ext(path)), "."),
		SizeBytes: fi.Size(),
	}
	info.Duration, _ = strconv.ParseFloat(p.Format.Duration, 64)

	for _, s := range p.Streams {
		if s.CodecType != "video" {
			continue
		}
		info.Codec = s.CodecName
		info.Width = s.Width
		info.Height = s.Height
		info.FPS = parseRate(s.AvgFrameRate)
		if info.FPS == 0 {
			info.FPS = parseRate(s.RFrameRate)
		}
		if info.Duration == 0 {
			info.Duration, _ = strconv.ParseFloat(s.Duration, 64)
		}
		break
	}
	if info.Duration <= 0 {
		return info, fmt.Errorf("could not determine duration of %s", info.Name)
	}
	return info, nil
}

// parseRate turns ffprobe's "30000/1001" into 29.97.
func parseRate(s string) float64 {
	num, den, ok := strings.Cut(s, "/")
	n, err := strconv.ParseFloat(num, 64)
	if err != nil {
		return 0
	}
	if !ok {
		return n
	}
	d, err := strconv.ParseFloat(den, 64)
	if err != nil || d == 0 {
		return 0
	}
	return n / d
}

func statSource(path string) (os.FileInfo, error) {
	if strings.TrimSpace(path) == "" {
		return nil, fmt.Errorf("no source path given")
	}
	fi, err := os.Stat(path)
	if err != nil {
		return nil, fmt.Errorf("source file unreadable: %w", err)
	}
	if !fi.Mode().IsRegular() {
		return nil, fmt.Errorf("source is not a regular file: %s", path)
	}
	return fi, nil
}
