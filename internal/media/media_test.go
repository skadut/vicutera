package media

import (
	"math"
	"strings"
	"testing"
)

func TestSanitizeOutName(t *testing.T) {
	tests := []struct {
		in      string
		want    string
		wantErr bool
	}{
		{in: "clip", want: "clip"},
		{in: "  my clip 01 ", want: "my clip 01"},
		{in: "a.b.c", want: "a.b.c"},
		{in: "", wantErr: true},
		{in: "   ", wantErr: true},
		{in: "..", wantErr: true},
		{in: "../evil", wantErr: true},
		{in: `..\evil`, wantErr: true},
		{in: "a..b", wantErr: true},
		{in: "sub/clip", wantErr: true},
		{in: `sub\clip`, wantErr: true},
		{in: "clip:$DATA", wantErr: true}, // NTFS alternate data stream
		{in: "clip\x00x", wantErr: true},
		{in: "why?", wantErr: true},
		{in: "a*b", wantErr: true},
		{in: `q"q`, wantErr: true},
		{in: "a|b", wantErr: true},
		{in: "CON", wantErr: true},
		{in: "con", wantErr: true},
		{in: "NUL", wantErr: true},
		{in: "prn", wantErr: true},
		{in: "AUX", wantErr: true},
		{in: "COM1", wantErr: true},
		{in: "lpt9", wantErr: true},
		{in: "COM0", want: "COM0"}, // not reserved
		{in: "CONSOLE", want: "CONSOLE"},
		{in: "NUL.txt", wantErr: true}, // reserved even with an extension
		{in: "clip.", wantErr: true},
		{in: "clip ", want: "clip"}, // trailing space trimmed first
		{in: strings.Repeat("x", 151), wantErr: true},
	}
	for _, tt := range tests {
		got, err := SanitizeOutName(tt.in)
		if (err != nil) != tt.wantErr {
			t.Errorf("SanitizeOutName(%q) err = %v, wantErr %v", tt.in, err, tt.wantErr)
			continue
		}
		if !tt.wantErr && got != tt.want {
			t.Errorf("SanitizeOutName(%q) = %q, want %q", tt.in, got, tt.want)
		}
	}
}

func TestValidateRange(t *testing.T) {
	nan := math.NaN()
	tests := []struct {
		name                 string
		start, end, duration float64
		wantErr              bool
	}{
		{name: "ok", start: 0, end: 10, duration: 60},
		{name: "ok whole file", start: 0, end: 60, duration: 60},
		{name: "negative start", start: -1, end: 10, duration: 60, wantErr: true},
		{name: "end == start", start: 5, end: 5, duration: 60, wantErr: true},
		{name: "end before start", start: 10, end: 5, duration: 60, wantErr: true},
		{name: "end past duration", start: 0, end: 61, duration: 60, wantErr: true},
		{name: "end just past, within epsilon", start: 0, end: 60.0005, duration: 60},
		{name: "unknown duration allowed", start: 0, end: 10, duration: 0},
		{name: "NaN start", start: nan, end: 10, duration: 60, wantErr: true},
		{name: "NaN end", start: 0, end: nan, duration: 60, wantErr: true},
		{name: "Inf end", start: 0, end: math.Inf(1), duration: 60, wantErr: true},
	}
	for _, tt := range tests {
		err := ValidateRange(tt.start, tt.end, tt.duration)
		if (err != nil) != tt.wantErr {
			t.Errorf("%s: ValidateRange(%v,%v,%v) err = %v, wantErr %v",
				tt.name, tt.start, tt.end, tt.duration, err, tt.wantErr)
		}
	}
}

func TestBuildCutArgs(t *testing.T) {
	const src, out = `C:\in.mp4`, `C:\out.mp4`

	fast := BuildCutArgs(src, out, 12.5, 30, false)
	ss, i := indexOf(fast, "-ss"), indexOf(fast, "-i")
	if ss < 0 || i < 0 {
		t.Fatalf("fast args missing -ss/-i: %v", fast)
	}
	if ss > i {
		t.Errorf("fast trim must put -ss BEFORE -i (fast seek), got %v", fast)
	}
	if indexOf(fast, "-c") < 0 || fast[indexOf(fast, "-c")+1] != "copy" {
		t.Errorf("fast trim must use -c copy, got %v", fast)
	}
	if indexOf(fast, "-avoid_negative_ts") < 0 {
		t.Errorf("fast trim missing -avoid_negative_ts: %v", fast)
	}
	if indexOf(fast, "libx264") >= 0 {
		t.Errorf("fast trim must not re-encode: %v", fast)
	}
	if fast[ss+1] != "12.500" {
		t.Errorf("-ss value = %q, want 12.500", fast[ss+1])
	}
	if fast[indexOf(fast, "-t")+1] != "30.000" {
		t.Errorf("-t value = %q, want 30.000", fast[indexOf(fast, "-t")+1])
	}
	if fast[len(fast)-1] != out {
		t.Errorf("output must be the last arg, got %v", fast)
	}

	precise := BuildCutArgs(src, out, 12.5, 30, true)
	ss, i = indexOf(precise, "-ss"), indexOf(precise, "-i")
	if ss < i {
		t.Errorf("precise trim must put -ss AFTER -i (accurate seek), got %v", precise)
	}
	if indexOf(precise, "libx264") < 0 || indexOf(precise, "aac") < 0 {
		t.Errorf("precise trim must re-encode with libx264/aac, got %v", precise)
	}
	if c := indexOf(precise, "-c"); c >= 0 && precise[c+1] == "copy" {
		t.Errorf("precise trim must not use -c copy: %v", precise)
	}
	// Source path is passed as its own arg slice element — never shell-quoted.
	if precise[i+1] != src {
		t.Errorf("-i arg = %q, want %q", precise[i+1], src)
	}
}

func indexOf(args []string, want string) int {
	for i, a := range args {
		if a == want {
			return i
		}
	}
	return -1
}

func TestParseProgress(t *testing.T) {
	tests := []struct {
		line   string
		dur    float64
		want   float64
		wantOK bool
	}{
		{line: "out_time_us=1234567", dur: 10, want: 12.34567, wantOK: true},
		{line: "out_time_us=0", dur: 10, want: 0, wantOK: true},
		{line: "out_time_us=5000000", dur: 10, want: 50, wantOK: true},
		{line: "out_time_ms=5000000", dur: 10, want: 50, wantOK: true}, // also microseconds
		{line: "  out_time_us=2500000  ", dur: 5, want: 50, wantOK: true},
		{line: "out_time_us=99000000", dur: 10, want: 100, wantOK: true}, // clamped
		{line: "progress=end", dur: 10, want: 100, wantOK: true},
		{line: "progress=continue", dur: 10, wantOK: false},
		{line: "out_time=00:00:05.000000", dur: 10, wantOK: false},
		{line: "out_time_us=N/A", dur: 10, wantOK: false},
		{line: "out_time_us=-1250000", dur: 10, wantOK: false}, // ffmpeg emits this before the first frame
		{line: "bitrate=1234kbits/s", dur: 10, wantOK: false},
		{line: "", dur: 10, wantOK: false},
		{line: "out_time_us=1000000", dur: 0, wantOK: false}, // unknown duration
	}
	for _, tt := range tests {
		got, ok := ParseProgress(tt.line, tt.dur)
		if ok != tt.wantOK {
			t.Errorf("ParseProgress(%q, %v) ok = %v, want %v", tt.line, tt.dur, ok, tt.wantOK)
			continue
		}
		if ok && math.Abs(got-tt.want) > 1e-6 {
			t.Errorf("ParseProgress(%q, %v) = %v, want %v", tt.line, tt.dur, got, tt.want)
		}
	}
}

func TestParseRate(t *testing.T) {
	tests := []struct {
		in   string
		want float64
	}{
		{"30/1", 30},
		{"30000/1001", 30000.0 / 1001.0},
		{"25", 25},
		{"0/0", 0},
		{"N/A", 0},
		{"", 0},
	}
	for _, tt := range tests {
		if got := parseRate(tt.in); math.Abs(got-tt.want) > 1e-9 {
			t.Errorf("parseRate(%q) = %v, want %v", tt.in, got, tt.want)
		}
	}
}
