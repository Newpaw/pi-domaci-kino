from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time

root = Path(__file__).resolve().parent
status = {"phase": "starting"}


class PlayerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/fireplace"):
            self.respond("text/html; charset=utf-8", (root / "player.html").read_bytes())
        elif self.path == "/status":
            self.respond("application/json", json.dumps(status).encode())
        else:
            self.send_error(404)

    def do_POST(self):
        global status
        if self.path != "/status" or self.headers.get("Origin") != origin:
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Invalid status length")
            payload = json.loads(self.rfile.read(length))
            status = {**payload, "updated": int(time.time())}
        except (TypeError, ValueError):
            self.send_error(400)
            return
        self.respond("text/plain", b"ok")

    def respond(self, content_type, data):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


with ThreadingHTTPServer(("127.0.0.1", 8769), PlayerHandler) as server:
    origin = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    raise SystemExit(subprocess.call([
        "/usr/bin/chromium",
        f"--user-data-dir={root / 'chromium-profile'}",
        "--ozone-platform=wayland",
        "--no-first-run",
        "--no-default-browser-check",
        "--noerrdialogs",
        "--disk-cache-size=67108864",
        "--autoplay-policy=no-user-gesture-required",
        "--start-fullscreen",
        f"--app={origin}/fireplace",
    ]))

