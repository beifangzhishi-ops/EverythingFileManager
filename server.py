"""Everything file manager, loopback backend behind Tailscale Serve."""
import argparse
import csv
import ctypes
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit, quote
from archive_jobs import ArchiveJobs, ArchiveError
from file_details import preview_kind, extra_metadata, text_preview, pdf_page, scan_directory, IMAGES, MEDIA

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "mounts.local.json"
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")) if CONFIG_PATH.exists() else {}
MAX_UPLOAD = 20 * 1024 * 1024 * 1024
MAX_RESULTS = 200
SORT_KEYS = {"name": "name", "modified": "date-modified", "type": "extension"}
SEARCH_SLOT = threading.BoundedSemaphore(1)
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", re.I)

@contextmanager
def project_temp():
    # On Python 3.13 Windows, tempfile's mode 0700 may prevent access
    # by a restricted execution token. Use inherited project ACLs.
    path = BASE / (".efm-tmp-" + uuid.uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def check_name(name):
    if (not isinstance(name, str) or not name or len(name) > 240
        or name in (".", "..") or name[-1] in " ."
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or RESERVED.match(name)):
        raise Problem(400, "Invalid filename or directory name")
    return name

def no_link(path):
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        raise Problem(403, "Links and reparse points are not allowed")
    return st

def resolve(root, relative, new=False):
    if not isinstance(relative, str) or len(relative) > 4096:
        raise Problem(400, "Invalid path")
    parts = relative.split("/") if relative else []
    current = root
    no_link(root)
    for i, part in enumerate(parts):
        current = current / check_name(part)
        if new and i == len(parts)-1 and not os.path.lexists(current):
            break
        no_link(current)
    try:
        current.resolve(strict=False).relative_to(root.resolve(strict=True))
    except ValueError:
        raise Problem(403, "Path outside root")
    return current

def item(root, p):
    st = no_link(p)
    return {"name": p.name, "path": p.relative_to(root).as_posix(), "absolute_path": str(p),
            "directory": stat.S_ISDIR(st.st_mode), "size": st.st_size,
            "modified": st.st_mtime, "type": "" if stat.S_ISDIR(st.st_mode) else p.suffix.lower().lstrip("."), "device": CONFIG.get("default_device", "local")}

def sort_options(key, order):
    if key not in SORT_KEYS or order not in ("asc", "desc"):
        raise Problem(400, "Invalid sort options")
    return key, order

def sort_entries(entries, key, order):
    # Stable tie-breaking, with files and directories sorted together.
    entries.sort(key=lambda x: (x["name"].casefold(), x["path"].casefold()))
    if key == "modified":
        entries.sort(key=lambda x: x.get("modified") or 0, reverse=order == "desc")
    else:
        entries.sort(key=lambda x: x.get(key, "").casefold(), reverse=order == "desc")
    return entries

class FavoriteStore:
    """Shared persistent collection; serialize independent add/remove operations."""
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def list(self):
        with self.lock:
            return list(self._read().values())

    def set(self, path, entry):
        with self.lock:
            items = self._read()
            if entry is None:
                items.pop(path, None)
            else:
                items[path] = entry
            tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
            try:
                tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
            return list(items.values())

def mount_table(device):
    roots = {}
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            letter = chr(65+i)
            if ctypes.windll.kernel32.GetDriveTypeW(letter+":\\") != 4:
                roots[letter] = (Path(letter+":\\"), device, letter+":")
    profile = CONFIG.get("devices", {}).get(device, {})
    for key, entry in profile.get("mounts", {}).items():
        roots[key] = (Path(entry["path"]), entry.get("device", device), entry.get("label", key))
    return roots

def mounted_path(mounts, path, new=False):
    if not isinstance(path, str):
        raise Problem(400, "Invalid path")
    key, _, rel = path.partition("/")
    if key not in mounts:
        raise Problem(400, "Select a filesystem first")
    root, _, _ = mounts[key]
    return root, resolve(root, rel, new), key

def desktop_path(mounts):
    if mounts is None or os.name != "nt":
        return None
    from ctypes import wintypes
    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641").bytes_le)
    result = ctypes.c_void_p()
    get_folder = ctypes.windll.shell32.SHGetKnownFolderPath
    get_folder.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    get_folder.restype = ctypes.c_long
    try:
        if get_folder(ctypes.byref(folder_id), 0, None, ctypes.byref(result)) != 0 or not result.value:
            return None
        desktop = Path(ctypes.wstring_at(result.value))
        for key, (root, _, _) in mounts.items():
            try:
                rel = desktop.relative_to(root).as_posix()
                path = key + ("/" + rel if rel != "." else "")
                if mounted_path(mounts, path)[1].is_dir():
                    return path
            except (ValueError, OSError, Problem):
                continue
    finally:
        if result.value:
            ctypes.windll.ole32.CoTaskMemFree(result)
    return None

def mounted_item(mounts, key, p):
    root, device, _ = mounts[key]
    x = item(root, p)
    x["path"] = key + ("/" + x["path"] if x["path"] != "." else "")
    x["device"] = device
    return x

def indexed_item(mounts, row, device):
    p = Path(row["Filename"])
    # Old Everything indexes may refer to mapped drives; normalize those
    # paths to the corresponding UNC mount without network I/O.
    aliases = CONFIG.get("devices", {}).get(device, {}).get("aliases", {})
    if p.drive.upper() in aliases and aliases[p.drive.upper()] in mounts:
        key = aliases[p.drive.upper()]
        root = Path(p.anchor)
        rel = p.relative_to(root).as_posix()
    else:
        for key, (root, _, _) in mounts.items():
            try:
                rel = p.relative_to(root).as_posix()
                break
            except ValueError:
                continue
        else:
            return None
    if rel == ".":
        return None
    for part in rel.split("/"):
        check_name(part)
    attr = row.get("Attributes", "")
    directory = bool(int(attr or 0) & 16) or row.get("Size", "") == ""
    ticks = int(row.get("Date Modified") or 0)
    return {"name": p.name, "path": key+"/"+rel, "absolute_path": str(mounts[key][0] / Path(rel)), "directory": directory,
            "size": int(row.get("Size") or 0), "device": mounts[key][1],
            "modified": (ticks - 116444736000000000) / 10000000 if ticks else None,
            "type": "" if directory else p.suffix.lower().lstrip(".")}

def search(root, query, es, mounts=None, device="local", sort="name", order="asc"):
    sort_options(sort, order)
    # ES 1.1 parses switches itself. Allow a deliberately restricted query
    # grammar, excluding quotes, controls, and tokens that can be switches.
    if (not query or len(query) > 300 or re.search(r'["\x00-\x1f]', query)
            or re.search(r'(^|\s)[-/]', query)):
        raise Problem(400, "Use a search without quotes or switch-like tokens")
    if not es:
        raise Problem(503, "ES executable unavailable")
    if not SEARCH_SLOT.acquire(blocking=False):
        raise Problem(429, "Search already running")
    try:
        with project_temp() as tmp:
            out = Path(tmp) / "results.efu"
            args = [es, "-timeout", "3000", "-n", str(MAX_RESULTS),
                    "-sort", SORT_KEYS[sort] + ("-ascending" if order == "asc" else "-descending")]
            if root is not None:
                args += ["-path", str(root)]
            args += ["-utf8-bom", "-export-efu", str(out), query]
            try:
                proc = subprocess.run(args, capture_output=True, timeout=8,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                raise Problem(503, "Everything is busy or unavailable")
            if proc.returncode != 0 or not out.exists():
                raise Problem(503, "Everything search unavailable (ES exit %s)" % proc.returncode)
            results = []
            seen = set()
            with out.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))[:MAX_RESULTS]
            for row in rows:
                try:
                    if mounts is not None:
                        x = indexed_item(mounts, row, device)
                        if x and x["path"].casefold() not in seen:
                            seen.add(x["path"].casefold())
                            results.append(x)
                        continue
                    rel = Path(row["Filename"]).relative_to(root).as_posix()
                    if rel == ".":
                        continue
                    results.append(item(root, resolve(root, rel)))
                except (OSError, ValueError, KeyError, Problem):
                    continue
            return sort_entries(results, sort, order)
    finally:
        SEARCH_SLOT.release()

class Handler(BaseHTTPRequestHandler):
    server_version = "EFM/0.1"
    def log_message(self, fmt, *args):
        # Do not log query strings or filenames.
        print("%s %s" % (self.command, self.path.split("?", 1)[0]), flush=True)

    def reply(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def guard(self, write=False):
        local = "http://127.0.0.1:%d" % self.server.server_port
        external = self.server.public_origin
        origins = [local]
        if external:
            origins.append(external)
        if self.headers.get("Host") not in [urlsplit(x).netloc for x in origins]:
            raise Problem(403, "Unexpected Host")
        # The loopback backend is exposed only by the tailnet-only Serve mapping.
        # Tagged clients may legitimately have no Tailscale-User-Login header.
        if write and (self.headers.get("Origin") not in origins or
                      self.headers.get("X-EFM-Request") != "1"):
            raise Problem(403, "Origin check failed")
        # Launching a web app or following a link from another app can carry
        # cross-site fetch metadata. Only the public shell and its fixed
        # installation assets may be loaded this way, never file APIs.
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and (
            write or urlsplit(self.path).path not in (
                "/", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/icon-180.png"
            )
        ):
            raise Problem(403, "Cross-site request denied")

    def length(self, limit):
        try:
            n = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            raise Problem(400, "Invalid content length")
        if not 0 <= n <= limit:
            raise Problem(413, "Request too large or missing length")
        return n

    def route(self, write=False):
        self.guard(write)
        url = urlsplit(self.path)
        q = parse_qs(url.query, keep_blank_values=True)
        arg = lambda name, default="": q.get(name, [default])[0]
        root = self.server.root
        mounts = self.server.mounts
        def locate(rel, new=False):
            if mounts is None:
                return root, resolve(root, rel, new), None
            return mounted_path(mounts, rel, new)
        def describe(r, p, key):
            return item(r, p) if key is None else mounted_item(mounts, key, p)
        if not write:
            pwa_assets = {
                "/sw.js": "text/javascript; charset=utf-8",
                "/share-store.js": "text/javascript; charset=utf-8",
                "/manifest.webmanifest": "application/manifest+json; charset=utf-8",
                "/icon-192.png": "image/png",
                "/icon-512.png": "image/png",
                "/icon-180.png": "image/png",
            }
            if url.path in pwa_assets:
                data = (BASE / url.path[1:]).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", pwa_assets[url.path])
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if url.path == "/":
                data = (BASE / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; worker-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; manifest-src 'self'; img-src 'self'; media-src 'self'; base-uri 'none'; frame-ancestors 'none'")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if url.path == "/api/health":
                return self.reply({"device": self.server.device, "mode": "filesystem" if mounts else "local-test", "es": bool(self.server.es), "desktop": desktop_path(mounts)})
            if url.path == "/api/favorites":
                return self.reply({"items": self.server.favorites.list()})
            if url.path == "/api/archives":
                return self.reply({"jobs": self.server.archives.list()})
            if url.path == "/api/archive/download":
                try:
                    f, name, size = self.server.archives.open_download(arg("id"))
                except KeyError:
                    raise Problem(404, "压缩包尚未完成或已过期")
                with f:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name, safe=""))
                    self.send_header("Content-Length", str(size))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)
                return
            if url.path == "/api/list":
                rel = arg("path")
                sort, order = sort_options(arg("sort", "name"), arg("order", "asc"))
                if mounts is not None and not rel:
                    return self.reply({"path": "", "items": [{"name": label, "path": key, "absolute_path": str(mount), "directory": True, "size": 0, "device": dev} for key, (mount, dev, label) in mounts.items()]})
                r, p, key = locate(rel)
                if not p.is_dir():
                    raise Problem(400, "Not a directory")
                entries = []
                for child in p.iterdir():
                    try:
                        check_name(child.name)
                        entries.append(describe(r, child, key))
                    except (Problem, OSError):
                        continue
                sort_entries(entries, sort, order)
                return self.reply({"path": rel, "items": entries[:1000], "limited": len(entries) > 1000})
            if url.path == "/api/search":
                sort, order = sort_options(arg("sort", "name"), arg("order", "asc"))
                return self.reply({"items": search(root, arg("q").strip(), self.server.es, mounts, self.server.device, sort, order)})
            if url.path in ("/api/details", "/api/details/metadata", "/api/details/scan", "/api/details/preview"):
                rel = arg("path")
                r, p, key = locate(rel)
                st = no_link(p)
                directory = stat.S_ISDIR(st.st_mode)
                kind = preview_kind(p) if stat.S_ISREG(st.st_mode) else None
                if url.path == "/api/details":
                    x = describe(r, p, key)
                    x["path"] = rel
                    if mounts is not None and rel == key: x["name"] = mounts[key][2]
                    x.update(created=getattr(st, "st_birthtime", st.st_ctime if os.name == "nt" else None), accessed=st.st_atime,
                             size=None if directory else st.st_size, preview=kind)
                    return self.reply({"item": x})
                if url.path == "/api/details/scan":
                    if not directory: raise Problem(400, "Not a directory")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    events = scan_directory(p)
                    try:
                        for event in events:
                            self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
                            self.wfile.flush()
                    except (OSError, ConnectionError): pass
                    finally: events.close()
                    return
                if url.path == "/api/details/metadata":
                    try: return self.reply({"metadata": extra_metadata(p) if kind else {}})
                    except Exception as exc:
                        raise Problem(422, "无法读取扩展属性：" + str(exc))
                if kind == "text": return self.reply(text_preview(p))
                if kind == "pdf":
                    try: data = pdf_page(p, int(arg("page", "1")))
                    except Exception as exc: raise Problem(422, "无法预览 PDF：" + str(exc))
                    return self.preview_bytes(data, "image/png")
                if kind in ("image", "audio", "video"):
                    ext = p.suffix.lower().lstrip(".")
                    return self.preview_file(p, (IMAGES if kind == "image" else MEDIA)[ext])
                raise Problem(415, "不支持该文件的预览")
            if url.path == "/api/download":
                _, p, _ = locate(arg("path"))
                if not p.is_file():
                    raise Problem(400, "Not a file")
                with p.open("rb") as f:
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(p.name, safe=""))
                    self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)
                return
        else:
            if url.path in ("/api/archive/start", "/api/archive/cancel"):
                try:
                    payload = json.loads(self.rfile.read(self.length(65536)))
                    if url.path.endswith("/cancel"):
                        job_id = payload["id"]
                        if not isinstance(job_id, str):
                            raise ValueError()
                        try:
                            return self.reply({"job": self.server.archives.cancel(job_id)})
                        except KeyError:
                            raise Problem(404, "任务不存在或已过期")
                    paths, git_only = payload["paths"], payload.get("git_only", False)
                    if not isinstance(paths, list) or not 1 <= len(paths) <= 1000 or type(git_only) is not bool or any(not isinstance(rel, str) or not rel for rel in paths):
                        raise ValueError()
                    sources = []
                    for rel in paths:
                        r, p, key = locate(rel)
                        if p == r:
                            raise Problem(400, "请选择普通文件或文件夹，而不是磁盘根目录")
                        sources.append(p)
                    return self.reply({"job": self.server.archives.start(sources, git_only)}, 202)
                except (ValueError, TypeError, KeyError):
                    raise Problem(400, "打包请求无效")
                except ArchiveError as exc:
                    raise Problem(400, str(exc))
            if url.path == "/api/favorites":
                try:
                    payload = json.loads(self.rfile.read(self.length(65536)))
                    rel, saved = payload["path"], payload["saved"]
                    if not isinstance(rel, str) or not rel or len(rel) > 4096 or type(saved) is not bool:
                        raise ValueError()
                except (ValueError, TypeError, KeyError):
                    raise Problem(400, "Invalid favorite request")
                entry = None
                if saved:
                    r, p, key = locate(rel)
                    entry = describe(r, p, key)
                    if mounts is not None and rel == key:
                        entry["name"] = mounts[key][2]
                    entry["path"] = rel
                return self.reply({"items": self.server.favorites.set(rel, entry)})
            if url.path in ("/api/mkdir", "/api/create"):
                try:
                    payload = json.loads(self.rfile.read(self.length(65536)))
                    name = check_name(payload["name"])
                    parent = payload.get("parent", "")
                    if not isinstance(parent, str):
                        raise ValueError()
                    if mounts is not None and not parent:
                        raise Problem(400, "Select a filesystem first")
                    r, p, key = locate((parent + "/" if parent else "") + name, new=True)
                except (ValueError, KeyError, TypeError):
                    raise Problem(400, "Invalid request")
                if url.path == "/api/mkdir":
                    p.mkdir()
                else:
                    content = payload.get("content", "")
                    if not isinstance(content, str):
                        raise Problem(400, "Invalid text")
                    with p.open("xb") as f:
                        f.write(content.encode("utf-8"))
                return self.reply({"item": describe(r, p, key)}, 201)
            if url.path == "/api/upload":
                name = check_name(arg("name"))
                parent = arg("parent")
                if mounts is not None and not parent:
                    raise Problem(400, "Select a filesystem first")
                r, p, key = locate((parent + "/" if parent else "") + name, new=True)
                remaining = self.length(MAX_UPLOAD)
                # Exclusive create, never overwrite. Remove only our own
                # incomplete file if the connection fails.
                f = p.open("xb")
                try:
                    with f:
                        while remaining:
                            chunk = self.rfile.read(min(remaining, 1024 * 1024))
                            if not chunk:
                                raise Problem(400, "Incomplete upload")
                            f.write(chunk)
                            remaining -= len(chunk)
                except Exception:
                    p.unlink(missing_ok=True)
                    raise
                return self.reply({"item": describe(r, p, key)}, 201)
        raise Problem(404, "Not found")

    def preview_headers(self, content_type):
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")

    def preview_bytes(self, data, content_type):
        self.send_response(200)
        self.preview_headers(content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def preview_file(self, p, content_type):
        with p.open("rb") as f:
            size = os.fstat(f.fileno()).st_size
            start, end = 0, size - 1
            header = self.headers.get("Range")
            if header:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
                if match and size and any(match.groups()):
                    a, b = match.groups()
                    if a: start, end = int(a), min(int(b), end) if b else end
                    else: start = max(0, size - int(b))
                else: start = size
                if not 0 <= start <= end < size:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if header else 200)
            self.preview_headers(content_type)
            self.send_header("Accept-Ranges", "bytes")
            if header: self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            remaining = end - start + 1
            self.send_header("Content-Length", str(remaining))
            self.end_headers()
            f.seek(start)
            while remaining:
                data = f.read(min(remaining, 1024 * 1024))
                if not data: break
                self.wfile.write(data)
                remaining -= len(data)

    def run_route(self, write=False):
        try:
            self.route(write)
        except Problem as exc:
            self.reply({"error": exc.message}, exc.status)
        except FileExistsError:
            self.reply({"error": "Already exists; no overwrite"}, 409)
        except FileNotFoundError:
            self.reply({"error": "File or directory not found"}, 404)
        except PermissionError:
            self.reply({"error": "Permission denied"}, 403)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.reply({"error": "File operation failed"}, 500)

    def do_GET(self):
        self.run_route()
    def do_POST(self):
        self.run_route(True)

def make_server(port=8765, root=None, es=None, full=False, device=None, public_origin=None, favorite_file=None, archive_cache=None):
    device = device or CONFIG.get("default_device", "local")
    if not full:
        root = root or BASE / "sandbox"
        root.mkdir(exist_ok=True)
        no_link(root)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.root = root.resolve(strict=True) if not full else None
    server.mounts = mount_table(device) if full else None
    server.device = device
    server.public_origin = public_origin
    server.favorites = FavoriteStore(favorite_file or BASE / ("favorites.local.json" if full else "favorites.sandbox.local.json"))
    server.archives = ArchiveJobs(archive_cache or BASE / ".efm-archives")
    server.es = es if es is not None else shutil.which("es.exe")
    return server

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--device", default=CONFIG.get("default_device", "local"))
    parser.add_argument("--public-origin")
    parser.add_argument("--log")
    args = parser.parse_args()
    if args.log:
        log = open(args.log, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    with make_server(args.port, full=args.full, device=args.device, public_origin=args.public_origin) as server:
        print("Local prototype: http://127.0.0.1:%d" % server.server_port, flush=True)
        server.serve_forever()
