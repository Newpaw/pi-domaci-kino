from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time
import tomllib
from urllib.parse import urlsplit

from wayland_windows import WaylandWindows

ROOT = Path(__file__).resolve().parent
PORT = 8773
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
def jellyfin_url():
    config = Path.home() / ".config/pi-tv/config.toml"
    if not config.is_file():
        return "http://127.0.0.1:8096/web/"
    with config.open("rb") as file:
        url = tomllib.load(file)["jellyfin_url"]
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("jellyfin_url must be an HTTP(S) URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use a Jellyfin URL without credentials, query, or fragment")
    return url


def chromium_app_id(url):
    parsed = urlsplit(url)
    path = (parsed.path or "/").replace("/", "_")
    return f"chrome-{parsed.hostname}_{path}-Default"


URLS = {
    "oneplay": "https://www.oneplay.cz/",
    "jellyfin": jellyfin_url(),
    "netflix": "https://www.netflix.com/browse",
    "spotify": "https://open.spotify.com/",
    "youtube": "https://www.youtube.com/",
}
TARGETS = {"home", "fireplace", "idle", "close", "close-fireplace", *URLS}
APP_IDS = {target: chromium_app_id(url) for target, url in URLS.items()}
APP_IDS["home"] = chromium_app_id(ORIGIN)
FIREPLACE_APP_ID = chromium_app_id("http://127.0.0.1:8769/fireplace")


def identifies(target, info):
    app_id = info.get("app_id", "")
    if target == "fireplace":
        title = info.get("title", "").split(" - Chromium", 1)[0]
        return app_id == FIREPLACE_APP_ID or (app_id == "chromium" and title == "Krb")
    return app_id in (APP_IDS[target], f"pi-tv-{target}")


def user_service(action, name):
    return subprocess.run(
        ["/usr/bin/systemctl", "--user", action, name],
        check=True, capture_output=True, timeout=12,
    )


class TV:
    def __init__(self):
        self.lock = threading.RLock()
        self.wayland = WaylandWindows()
        self.windows = {}
        self.current = None
        self.retired_fireplace_windows = set()
        for target in ("home", *URLS, "fireplace"):
            handle = self.find(target)
            if handle is not None:
                self.windows[target] = handle

    def find(self, target):
        return next((
            handle for handle, info in self.wayland.windows.items()
            if identifies(target, info) and handle not in self.retired_fireplace_windows
        ), None)

    def refresh(self):
        self.wayland.sync()
        self.retired_fireplace_windows.intersection_update(self.wayland.windows)
        for target in list(self.windows):
            if self.windows[target] not in self.wayland.windows:
                del self.windows[target]

    def state(self):
        with self.lock:
            self.refresh()
            window = self.wayland.windows.get(self.windows.get(self.current), {})
            return {"target": self.current, "states": window.get("states", []), "window": window.get("app_id")}

    def open(self, target):
        with self.lock:
            self.refresh()
            if target == "close-fireplace":
                if self.current != "fireplace":
                    return
                target = "close"
            if target == "close":
                handle = self.windows.get(self.current)
                window = self.wayland.windows.get(handle, {})
                another_window_active = any(
                    "active" in other.get("states", [])
                    for other_handle, other in self.wayland.windows.items()
                    if other_handle != handle
                )
                if not window or ("active" not in window.get("states", []) and another_window_active):
                    return
                if self.current == "home":
                    self.current = None
                    self.wayland.close_windows([handle])
                    self.refresh()
                    return
                target = "home"
            if target == "idle":
                home = self.wayland.windows.get(self.windows.get("home"), {})
                if self.current != "home" or "active" not in home.get("states", []):
                    return
                target = "fireplace"
            window = self.windows.get(target)
            if window is None:
                window = self.launch(target)
                self.windows[target] = window
            self.wayland.activate_fullscreen(window)
            self.current = target
            self.wayland.close_windows([
                other_window for other, other_window in self.windows.items()
                if other != target and other != "fireplace"
            ])
            if target != "fireplace":
                self.windows.pop("fireplace", None)
                closing = {
                    handle for handle, info in self.wayland.windows.items()
                    if identifies("fireplace", info)
                }
                self.retired_fireplace_windows.update(closing)
                if closing:
                    self.wayland.close_windows(closing)
                user_service("stop", "pi-fireplace.service")
            self.refresh()
            if window in self.wayland.windows and "active" not in self.wayland.windows[window].get("states", []):
                self.wayland.activate_fullscreen(window)
            print(json.dumps(self.state()), flush=True)

    def launch(self, target):
        existing = self.find(target)
        if existing is not None:
            return existing
        if target == "fireplace":
            user_service("start", "pi-fireplace.service")
        else:
            url = ORIGIN if target == "home" else URLS[target]
            launch = [
                "/usr/bin/systemd-run", "--user", "--scope", "--quiet",
                "/usr/bin/chromium", "--ozone-platform=wayland",
                "--no-first-run", f"--class=pi-tv-{target}", f"--app={url}",
            ]
            if target == "home":
                launch.extend([f"--user-data-dir={ROOT / 'home-profile'}", "--disable-features=Translate"])
            else:
                launch.append("--profile-directory=Default")
            subprocess.Popen(launch, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            self.refresh()
            handle = self.find(target)
            if handle is not None:
                return handle
            time.sleep(.15)
        raise TimeoutError(f"Chromium window for {target} did not open")

    def return_when_closed(self):
        while True:
            time.sleep(2)
            with self.lock:
                try:
                    self.refresh()
                    if self.current not in (None, "home") and self.current not in self.windows:
                        self.open("home")
                except (RuntimeError, OSError, subprocess.SubprocessError) as error:
                    print(f"Return to home: {error}", flush=True)


class Handler(BaseHTTPRequestHandler):
    def authorized_host(self):
        if self.headers.get("Host") == HOST:
            return True
        self.send_error(403)
        return False

    def do_GET(self):
        if not self.authorized_host():
            return
        if self.path == "/":
            self.reply(200,"text/html; charset=utf-8",(ROOT / "home.html").read_bytes())
        elif self.path == "/status":
            self.reply(200,"application/json",json.dumps(tv.state()).encode())
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.authorized_host():
            return
        if self.headers.get("Origin") != ORIGIN:
            self.send_error(403)
            return
        target = self.path.removeprefix("/open/")
        if target not in TARGETS or self.path != f"/open/{target}":
            self.send_error(404)
            return
        try:
            tv.open(target)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            print(f"Cannot open {target}: {error}", flush=True)
            self.send_error(503)
            return
        self.reply(200,"text/plain",b"OK")

    def reply(self,status,content_type,body):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self,*_):
        pass


if __name__ == "__main__":
    tv = TV()
    threading.Thread(target=tv.return_when_closed, daemon=True).start()
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server:
        server.serve_forever()
