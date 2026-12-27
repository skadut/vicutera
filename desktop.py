"""Vicutera as an installed program: the same page in its own window, or in the browser with --browser. build.bat turns this into an installer."""
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import winreg
from functools import partialmethod
from pathlib import Path

if sys.argv[1:2] == ["-c"]:     # app.py opens its file windows as `python -c ...`; in the installed program that is this file
    exec(sys.argv[2])
    sys.exit()

PORT = 47816        # not the 8000 of start.bat, so both can run
URL = f"http://127.0.0.1:{PORT}"
BROWSER = "--browser" in sys.argv
WEBVIEW = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

def fail(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Vicutera", 0x10)
    os._exit(1)

def has_webview():
    """The window is drawn by WebView2, which Windows 11 has and Windows 10 nearly always. Without it the browser is used."""
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"), (winreg.HKEY_CURRENT_USER, "Software\\")):
        try:
            with winreg.OpenKey(root, key + WEBVIEW) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False

# The port is taken before anything slow happens. A second start finds it taken and brings the first one to the front.
sock = socket.socket()
try:
    sock.bind(("127.0.0.1", PORT))
except OSError:
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    try:
        urllib.request.urlopen(urllib.request.Request(URL + "/api/show", b"", {"X-Vicutera": "1"}), timeout=60).close()
    except OSError:
        fail(f"Vicutera could not start, because another program uses port {PORT}.")
    sys.exit()
sock.listen(128)
ctypes.windll.kernel32.CreateMutexW(None, False, "Vicutera")     # AppMutex in installer.iss: an update asks to close Vicutera first

data = Path(os.environ.setdefault("VICUTERA_DATA", str(Path(os.environ["LOCALAPPDATA"]) / "Vicutera")))
data.mkdir(parents=True, exist_ok=True)
sys.stdout = sys.stderr = open(data / "log.txt", "w", encoding="utf-8", buffering=1)     # there is no console
# FFmpeg is a console program: without this, every call would flash a black window.
subprocess.Popen.__init__ = partialmethod(subprocess.Popen.__init__, creationflags=subprocess.CREATE_NO_WINDOW)

window = None

def show():
    if window:
        window.restore()
        window.show()
        ctypes.windll.user32.SetForegroundWindow(window.native.Handle.ToInt32())
    elif not os.environ.get("VICUTERA_QUIET"):      # set by tests/test_desktop.py
        os.startfile(URL)

def serve():
    try:
        import uvicorn
        import app
        app.PORT = PORT
        app.app.post("/api/show")(lambda: show())
        app.reset_interrupted()
        threading.Thread(target=app.worker, daemon=True).start()
        uvicorn.Server(uvicorn.Config(app.app, log_level="warning")).run(sockets=[sock])
    except BaseException as e:
        import traceback
        traceback.print_exc()
        fail(f"Vicutera could not start: {e}\n\nDetails are in {data / 'log.txt'}")

def closing():
    """The X does what Exit does. The page first saves what is being typed, and asks when an export or a search is running."""
    def ask():
        try:
            window.evaluate_js("leave()")
        except Exception:       # the page never loaded, so there is nothing to save
            os._exit(0)
    threading.Thread(target=ask, daemon=True).start()
    return False

threading.Thread(target=serve, daemon=True).start()
if BROWSER or not has_webview():
    show()
    while True:
        time.sleep(3600)        # Exit in the page ends the program
import webview  # noqa: E402
window = webview.create_window("Vicutera", URL, width=1440, height=900, min_size=(900, 640), maximized=True,
                               background_color="#101112", text_select=True, zoomable=True)
window.events.closing += closing
webview.start()
