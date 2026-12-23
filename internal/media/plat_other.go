//go:build !windows

package media

import (
	"os/exec"
	"strings"
)

const exeSuffix = ""

// Accept the ".exe" spelling used by the Windows paths so dev builds on
// non-Windows hosts still resolve the tool.
func lookPath(name string) (string, error) {
	return exec.LookPath(strings.TrimSuffix(name, ".exe"))
}

func hideWindow(*exec.Cmd) {}
