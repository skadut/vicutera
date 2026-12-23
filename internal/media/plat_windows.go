package media

import (
	"os/exec"
	"syscall"
)

const exeSuffix = ".exe"

func lookPath(name string) (string, error) { return exec.LookPath(name) }

// hideWindow keeps ffmpeg from flashing a console window.
func hideWindow(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}
