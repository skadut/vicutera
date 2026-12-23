package main

import (
	"context"
	"fmt"

	"github.com/wailsapp/wails/v2/pkg/runtime"

	"video-cutter/internal/media"
)

type App struct {
	ctx context.Context
}

func NewApp() *App { return &App{} }

func (a *App) startup(ctx context.Context) { a.ctx = ctx }

// VideoInfo and CutRequest are re-exported so the Wails TS bindings are
// generated in this package.
type VideoInfo = media.VideoInfo
type CutRequest = media.CutRequest

func (a *App) Probe(path string) (VideoInfo, error) {
	return media.Probe(a.ctx, path)
}

func (a *App) Thumbnails(path string, count int) ([]string, error) {
	return media.Thumbnails(a.ctx, path, count)
}

// Cut trims the range and returns the absolute output path. It also emits
// cut:progress / cut:done / cut:error so the UI can follow along.
func (a *App) Cut(req CutRequest) (string, error) {
	out, err := media.Cut(a.ctx, req, func(pct float64) {
		runtime.EventsEmit(a.ctx, "cut:progress", map[string]any{"id": req.ID, "percent": pct})
	})
	if err != nil {
		runtime.EventsEmit(a.ctx, "cut:error", map[string]any{"id": req.ID, "message": err.Error()})
		return "", err
	}
	runtime.EventsEmit(a.ctx, "cut:done", map[string]any{"id": req.ID, "output": out})
	return out, nil
}

func (a *App) PickVideos() ([]string, error) {
	paths, err := runtime.OpenMultipleFilesDialog(a.ctx, runtime.OpenDialogOptions{
		Title: "Select video",
		Filters: []runtime.FileFilter{
			{DisplayName: "Videos", Pattern: "*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.wmv;*.flv;*.mpg;*.mpeg;*.ts"},
			{DisplayName: "All files", Pattern: "*.*"},
		},
	})
	if err != nil {
		return nil, fmt.Errorf("file picker failed: %w", err)
	}
	return paths, nil
}

func (a *App) PickOutputDir() (string, error) {
	dir, err := runtime.OpenDirectoryDialog(a.ctx, runtime.OpenDialogOptions{Title: "Select output folder"})
	if err != nil {
		return "", fmt.Errorf("folder picker failed: %w", err)
	}
	return dir, nil
}
