#!/usr/bin/env python3
"""Flexibility Tracker - a local desktop companion for the Mobility & Flexibility Toolkit.

Runs a small server on 127.0.0.1 and opens the UI in its own window.
Course files are read straight from the course zip (or an extracted folder).
Progress is saved to ~/.local/share/flexibility-tracker/data.json

Usage:
  python3 app.py                      start and open the window
  python3 app.py --course PATH        use a different course zip/folder
  python3 app.py --install-launcher   add an entry to the desktop app menu
  python3 app.py --no-open            start the server only
"""
import hashlib
import json
import mimetypes
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
    "flexibility-tracker",
)
STATE_FILE = os.path.join(DATA_DIR, "data.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
DEFAULT_COURSE = os.path.expanduser(
    "~/Downloads/Matt.Smith.The.Mobility.Flexibility.Toolkit.zip"
)
HOST, PORT = "127.0.0.1", 8787
IDLE_EXIT_SECONDS = 300  # stop the server this long after the window goes away
MARKER = "flexibility-tracker"
STATIC = {"/icon.svg": "image/svg+xml"}
WM_CLASS = "flexibility-tracker"  # X11 window class (set with --class)
WAYLAND_APP_ID = "chrome-127.0.0.1__-Default"  # Chrome's app_id for an --app window on this URL

last_ping = time.time()
write_lock = threading.Lock()


# ---------------------------------------------------------------- config/state
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with write_lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        if os.path.exists(path):
            shutil.copyfile(path, path + ".bak")
        os.replace(tmp, path)


# -------------------------------------------------------------------- library
def clean_title(name):
    t = name
    for _ in range(2):
        t = re.sub(r"^\d+(\.\d+)?\s*[.\-]?\s+", "", t)
    t = t.replace("_s ", "'s ").replace(" _ ", " - ").replace("  ", ": ").replace("_", " ")
    return re.sub(r" {2,}", " ", t).strip()


def sort_key(part):
    m = re.match(r"^(\d+)(?:\.(\d+))?", part)
    return (int(m.group(1)), int(m.group(2) or 0), part.lower()) if m else (0, 0, part.lower())


def drive_id(url):
    m = re.search(r"/d/([\w-]+)|[?&]id=([\w-]+)", url)
    return (m.group(1) or m.group(2)) if m else url


class Library:
    """Indexes a course zip or folder and serves its files."""

    def __init__(self, path):
        self.path = path
        self.items = {}  # id -> dict(kind, rel, size, src)
        self.modules = []
        self.error = None
        try:
            self._load()
        except Exception as e:  # unreadable course: report it in the UI
            self.error = "%s: %s" % (type(e).__name__, e)

    def _load(self):
        p = self.path
        entries = []  # (rel, size, src) ; src = ZipInfo or absolute path
        if os.path.isdir(p):
            self.zip = None
            for root, _dirs, files in os.walk(p):
                for fn in files:
                    full = os.path.join(root, fn)
                    entries.append((os.path.relpath(full, p).replace(os.sep, "/"), os.path.getsize(full), full))
        elif os.path.isfile(p) and zipfile.is_zipfile(p):
            self.zip = zipfile.ZipFile(p)
            for zi in self.zip.infolist():
                if not zi.is_dir():
                    entries.append((zi.filename, zi.file_size, zi))
        else:
            self.error = "Course not found at this path (expected the course .zip or its extracted folder)."
            return
        tops = {e[0].split("/")[0] for e in entries}
        if len(tops) == 1 and all("/" in e[0] for e in entries):
            entries = [(e[0].split("/", 1)[1], e[1], e[2]) for e in entries]

        lessons, seen_links = [], set()
        entries.sort(key=lambda e: (e[0].lower().endswith(".html"), e[0]))
        for rel, size, src in entries:
            parts = rel.split("/")
            fname = parts[-1]
            stem, ext = os.path.splitext(fname)
            ext = ext.lower()
            module = parts[0] if len(parts) > 1 else "0. Start Here"
            section = "/".join(parts[1:-1])
            item = {"rel": rel, "size": size, "src": src, "url": None}
            low = rel.lower()
            if ext == ".mp4":
                kind = "video"
            elif ext == ".pdf":
                kind = "pdf"
            elif ext in (".jpg", ".jpeg", ".png"):
                kind = "image"
            elif ext in (".txt", ".html"):
                if "coming soon" in low or "link broken" in low or size == 0:
                    kind = "soon"
                    if stem.strip().upper() == "COMING SOON" and len(parts) > 2:
                        stem, section = parts[-2], "/".join(parts[1:-2])
                else:
                    text = self._read(src).decode("utf-8", "replace")
                    m = re.search(r"https?://[^\s\"'<>]+", text)
                    if not m:
                        continue
                    key = (module, drive_id(m.group(0)))
                    if key in seen_links:
                        continue
                    seen_links.add(key)
                    kind, item["url"] = "link", m.group(0)
                    stem = re.sub(r"\.pdf$", "", stem, flags=re.I)
            else:
                continue
            item["kind"] = kind
            lid = hashlib.sha1(rel.encode()).hexdigest()[:12]
            self.items[lid] = item
            lessons.append((module, section, fname, {
                "id": lid, "title": clean_title(stem), "kind": kind,
                "url": item["url"], "size": size,
            }))

        lessons.sort(key=lambda l: (sort_key(l[0]), l[1] != "", [sort_key(s) for s in l[1].split("/")], sort_key(l[2])))
        mods = {}
        for module, section, _f, lesson in lessons:
            mod = mods.setdefault(module, {"title": clean_title(module), "sections": {}})
            sec_title = " / ".join(clean_title(s) for s in section.split("/")) if section else ""
            mod["sections"].setdefault(sec_title, []).append(lesson)
        self.modules = [
            {"title": m["title"], "sections": [{"title": t, "lessons": ls} for t, ls in m["sections"].items()]}
            for m in mods.values()
        ]

    def _read(self, src):
        if isinstance(src, zipfile.ZipInfo):
            return self.zip.read(src)
        with open(src, "rb") as f:
            return f.read()

    def open_range(self, lid):
        """Return (file object positioned at start of data, size) or (None, bytes) for compressed members."""
        item = self.items[lid]
        src = item["src"]
        if not isinstance(src, zipfile.ZipInfo):
            return open(src, "rb"), 0, item["size"]
        if src.compress_type != zipfile.ZIP_STORED:
            return None, self.zip.read(src), item["size"]
        f = open(self.path, "rb")
        f.seek(src.header_offset)
        hdr = f.read(30)
        n, m = struct.unpack("<HH", hdr[26:30])
        return f, src.header_offset + 30 + n + m, item["size"]


# --------------------------------------------------------------------- server
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    library = None

    def log_message(self, *a):
        pass

    def _ok_origin(self):
        host = self.headers.get("Host", "")
        if host not in ("%s:%d" % (HOST, PORT), "localhost:%d" % PORT):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in ("http://%s:%d" % (HOST, PORT), "http://localhost:%d" % PORT)

    def _send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global last_ping
        if not self._ok_origin():
            return self._send(403, {"error": "forbidden"})
        path = self.path.split("?")[0]
        if path == "/":
            with open(os.path.join(APP_DIR, "ui.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path in STATIC:
            with open(os.path.join(APP_DIR, path[1:]), "rb") as f:
                return self._send(200, f.read(), STATIC[path])
        if path == "/api/ping":
            last_ping = time.time()
            return self._send(200, {"app": MARKER})
        if path == "/api/library":
            lib = Handler.library
            return self._send(200, {"path": lib.path, "error": lib.error, "modules": lib.modules})
        if path == "/api/state":
            return self._send(200, load_json(STATE_FILE, {}))
        if path.startswith("/media/"):
            return self._media(path[7:])
        self._send(404, {"error": "not found"})

    def _media(self, lid):
        lib = Handler.library
        item = lib.items.get(lid)
        if not item or item["kind"] not in ("video", "pdf", "image"):
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(item["rel"])[0] or "application/octet-stream"
        f, base, size = lib.open_range(lid)
        if f is None:  # compressed zip member, already fully read
            return self._send(200, base, ctype)
        try:
            start, end, code = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                else:
                    start = max(0, size - int(m.group(2)))
                if start > end:
                    return self._send(416, b"", ctype, {"Content-Range": "bytes */%d" % size})
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            f.seek(base + start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            f.close()

    def do_PUT(self):
        if not self._ok_origin():
            return self._send(403, {"error": "forbidden"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if self.path == "/api/state" and isinstance(data, dict):
            save_json(STATE_FILE, data)
            return self._send(200, {"ok": True})
        if self.path == "/api/config" and isinstance(data.get("course"), str):
            course = os.path.expanduser(data["course"].strip())
            save_json(CONFIG_FILE, {"course": course})
            Handler.library = Library(course)
            return self._send(200, {"ok": True, "error": Handler.library.error})
        self._send(404, {"error": "not found"})


# ------------------------------------------------------------------- launcher
def open_window(url):
    for exe in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        full = shutil.which(exe)
        if full:
            # A dedicated browser profile gives the window its own process and a
            # predictable window class, so the dock shows this app's icon.
            subprocess.Popen([full, "--app=" + url + "/", "--window-size=1320,900",
                              "--user-data-dir=" + os.path.join(DATA_DIR, "window"),
                              "--class=" + WM_CLASS, "--no-first-run", "--no-default-browser-check"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return
    import webbrowser
    webbrowser.open(url)


def already_running(url):
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=1) as r:
            return json.load(r).get("app") == MARKER
    except Exception:
        return False


def install_launcher():
    d = os.path.expanduser("~/.local/share/applications")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "flexibility-tracker.desktop")
    with open(path, "w", encoding="utf-8") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Flexibility Tracker\n"
                "Comment=Mobility & Flexibility Toolkit progress tracker\n"
                'Exec=python3 "%s"\nIcon=%s\nTerminal=false\nCategories=Utility;Sports;\n'
                "StartupWMClass=%s\nStartupNotify=true\n"
                % (os.path.join(APP_DIR, "app.py"), os.path.join(APP_DIR, "icon.svg"),
                   WAYLAND_APP_ID if os.environ.get("WAYLAND_DISPLAY") else WM_CLASS))
    print("Launcher written to", path)


def main():
    args = sys.argv[1:]
    if "--install-launcher" in args:
        return install_launcher()
    url = "http://%s:%d" % (HOST, PORT)
    if "--course" in args:
        save_json(CONFIG_FILE, {"course": os.path.abspath(os.path.expanduser(args[args.index("--course") + 1]))})
    if already_running(url):
        if "--no-open" not in args:
            open_window(url)
        return
    Handler.library = Library(load_json(CONFIG_FILE, {}).get("course") or DEFAULT_COURSE)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("Flexibility Tracker running at", url)
    if "--no-open" not in args:
        open_window(url)
    try:
        while "--no-open" in args or time.time() - last_ping < IDLE_EXIT_SECONDS:
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    server.shutdown()


if __name__ == "__main__":
    main()
