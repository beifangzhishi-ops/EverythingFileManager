import json
import tempfile
import threading
import time
import io
import zipfile
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urljoin
from server import BASE, make_server, check_name, Problem, search, project_temp

class TestAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = project_temp()
        self.root = self.tmp.__enter__() / "root"
        self.favorite_file = self.root.parent / "favorites.local.json"
        self.srv = make_server(0, self.root, es="", favorite_file=self.favorite_file, archive_cache=self.root.parent / "archive-cache")
        self.base = "http://127.0.0.1:%d" % self.srv.server_port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join()
        self.tmp.__exit__(None, None, None)

    def get(self, p):
        with urlopen(self.base+p, timeout=4) as r:
            return r.read()

    def post(self, p, data, good=True):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        headers = {"Origin": self.base if good else "http://other.invalid",
                   "X-EFM-Request":"1"}
        with urlopen(Request(self.base+p, data=data, headers=headers), timeout=4) as r:
            return r.status

    def denied(self, code, fn):
        with self.assertRaises(HTTPError) as ex:
            fn()
        self.assertEqual(ex.exception.code, code)

    def test_flow(self):
        self.assertEqual(self.post("/api/mkdir", {"name":"cases"}), 201)
        self.assertEqual(self.post("/api/create", {"parent":"cases","name":"readme.txt","content":"hello"}),201)
        self.assertEqual(self.get("/api/download?path=cases/readme.txt"), b"hello")
        self.assertEqual(self.post("/api/upload?parent=cases&name=data.bin",b"\x00\x01"),201)
        items = json.loads(self.get("/api/list?path=cases"))["items"]
        self.assertEqual(len(items),2)
        self.denied(409, lambda: self.post("/api/upload?parent=cases&name=data.bin",b"changed"))
        self.assertEqual(self.get("/api/download?path=cases/data.bin"),b"\x00\x01")

    def test_guard(self):
        self.denied(400, lambda: self.get("/api/list?path=../"))
        self.denied(400, lambda: self.post("/api/create", {"name":"CON.txt"}))
        self.denied(403, lambda: self.post("/api/mkdir", {"name":"bad"},False))
        self.denied(400, lambda: self.get("/api/search?q=-exit"))
        self.denied(503, lambda: self.get("/api/search?q=hello"))
        self.assertEqual(json.loads(self.get("/api/list"))["items"],[])

    def test_pwa_assets(self):
        import struct
        with urlopen(self.base + "/") as response:
            self.assertIn("manifest-src 'self'", response.headers["Content-Security-Policy"])
            self.assertIn(b'href="./manifest.webmanifest"', response.read())
        with urlopen(self.base + "/manifest.webmanifest") as response:
            self.assertTrue(response.headers["Content-Type"].startswith("application/manifest+json"))
            manifest = json.load(response)
        self.assertEqual(manifest["display"], "standalone")
        for prefix in ("/", "/efm/"):
            manifest_url = self.base + prefix + "manifest.webmanifest"
            self.assertEqual(urljoin(manifest_url, manifest["start_url"]), self.base + prefix)
            self.assertEqual(urljoin(manifest_url, manifest["scope"]), self.base + prefix)
            self.assertEqual(urljoin(manifest_url, manifest["share_target"]["action"]), self.base + prefix + "share-target")
            for icon in manifest["icons"]:
                self.assertTrue(urljoin(manifest_url, icon["src"]).startswith(self.base + prefix))
        self.assertEqual(manifest["share_target"]["method"], "POST")
        self.assertEqual(manifest["share_target"]["params"]["files"][0]["name"], "files")
        for path in ("/sw.js", "/share-store.js"):
            with urlopen(self.base + path) as response:
                self.assertIn("javascript", response.headers["Content-Type"])
                self.assertTrue(response.read())
        self.assertIsNone(json.loads(self.get("/api/health"))["desktop"])
        self.assertEqual({i["sizes"] for i in manifest["icons"]}, {"192x192", "512x512"})
        for path, size in [(i["src"], int(i["sizes"].split("x")[0])) for i in manifest["icons"]] + [("/icon-180.png", 180)]:
            with urlopen(urljoin(self.base + "/", path)) as response:
                self.assertEqual(response.headers["Content-Type"], "image/png")
                data = response.read()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))

    def test_pwa_cross_site_launch(self):
        headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                   "Sec-Fetch-Dest": "document"}
        with urlopen(Request(self.base + "/", headers=headers)) as response:
            self.assertEqual(response.status, 200)
            self.assertIn(b'id="install-app"', response.read())
        for path in ("/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/icon-180.png"):
            with urlopen(Request(self.base + path, headers=headers)) as response:
                self.assertEqual(response.status, 200)
        for path in ("/api/list", "/api/favorites", "/api/download?path=test.txt", "/api/archives"):
            self.denied(403, lambda: urlopen(Request(self.base + path, headers=headers)))
        headers.update({"Origin": self.base, "X-EFM-Request": "1"})
        self.denied(403, lambda: urlopen(Request(self.base + "/api/mkdir",
                    data=b'{"name":"blocked"}', headers=headers)))
        self.denied(403, lambda: urlopen(Request(self.base + "/",
                    headers={"Host": "other.invalid", "Sec-Fetch-Site": "cross-site"})))

    def wait_archive(self):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            j = json.loads(self.get("/api/archives"))["jobs"][0]
            if j["state"] not in ("scanning", "packing"):
                return j
            time.sleep(.02)
        self.fail("archive timeout")

    def test_archive(self):
        p = self.root / "项目"
        p.mkdir()
        (p / "空目录").mkdir()
        (p / "说明.txt").write_bytes(b"hello" * 10000)
        (p / ".hidden").write_bytes(b"hidden")
        self.denied(403, lambda: self.post("/api/archive/start", {"path":"项目"}, False))
        self.denied(400, lambda: self.post("/api/archive/start", {"path":"../"}))
        self.denied(400, lambda: self.post("/api/archive/start", {"path":""}))
        self.assertEqual(self.post("/api/archive/start", {"path":"项目"}), 202)
        j = self.wait_archive()
        self.assertEqual(j["state"], "ready", j)
        self.assertEqual(j["done"], j["total"])
        self.assertEqual(j["completed_files"], 2)
        url = "/api/archive/download?id=" + j["id"]
        data = self.get(url)
        self.assertEqual(len(data), j["size"])
        self.assertEqual(self.get(url), data)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(z.testzip(), None)
            self.assertIn("项目/空目录/", z.namelist())
            self.assertEqual(z.read("项目/说明.txt"), b"hello" * 10000)
            self.assertEqual(z.read("项目/.hidden"), b"hidden")
        self.denied(404, lambda: self.get("/api/archive/download?id=missing"))

    def test_archive_git(self):
        import subprocess
        p = self.root / "repo"
        p.mkdir()
        subprocess.run(["git", "init", "-q", str(p)], check=True)
        (p / ".gitignore").write_text("ignored.bin\n")
        (p / "ignored.bin").write_bytes(b"skip")
        (p / "readme.txt").write_text("keep")
        self.assertEqual(self.post("/api/archive/start", {"path":"repo", "git_only":True}), 202)
        j = self.wait_archive()
        self.assertEqual(j["state"], "ready", j)
        with zipfile.ZipFile(io.BytesIO(self.get("/api/archive/download?id="+j["id"]))) as z:
            self.assertEqual(set(z.namelist()), {"repo/", "repo/.gitignore", "repo/readme.txt"})

    def test_archive_cancel(self):
        from unittest.mock import patch
        p = self.root / "slow"
        p.mkdir()
        started, release = threading.Event(), threading.Event()
        original = self.srv.archives._scan
        def slow_scan(job, source):
            started.set()
            release.wait(5)
            return original(job, source)
        with patch.object(self.srv.archives, "_scan", side_effect=slow_scan):
            self.assertEqual(self.post("/api/archive/start", {"path":"slow"}), 202)
            try:
                self.assertTrue(started.wait(2))
                j = json.loads(self.get("/api/archives"))["jobs"][0]
                self.assertEqual(j["state"], "scanning")
                self.denied(400, lambda: self.post("/api/archive/start", {"path":"slow"}))
                self.denied(404, lambda: self.get("/api/archive/download?id="+j["id"]))
                self.assertEqual(self.post("/api/archive/cancel", {"id":j["id"]}), 200)
            finally:
                release.set()
            self.assertEqual(self.wait_archive()["state"], "cancelled")
            self.assertFalse(list(self.srv.archives.cache.glob("*.zip")))

    def test_favorites(self):
        from server import FavoriteStore
        (self.root / "a.txt").write_text("a")
        (self.root / "folder").mkdir()
        def paths():
            return {x["path"] for x in json.loads(self.get("/api/favorites"))["items"]}
        self.assertEqual(paths(), set())
        self.assertEqual(self.post("/api/favorites", {"path":"a.txt","saved":True}), 200)
        self.assertEqual(self.post("/api/favorites", {"path":"folder","saved":True}), 200)
        self.assertEqual(self.post("/api/favorites", {"path":"a.txt","saved":True}), 200)
        self.assertEqual(paths(), {"a.txt","folder"})
        self.assertEqual({x["path"] for x in FavoriteStore(self.favorite_file).list()}, paths())
        self.denied(403, lambda: self.post("/api/favorites", {"path":"a.txt","saved":False},False))
        self.denied(400, lambda: self.post("/api/favorites", {"path":"../a.txt","saved":True}))
        self.denied(404, lambda: self.post("/api/favorites", {"path":"missing.txt","saved":True}))
        (self.root / "a.txt").unlink()
        self.assertEqual(self.post("/api/favorites", {"path":"a.txt","saved":False}), 200)
        self.assertEqual(paths(), {"folder"})

    def test_sort(self):
        import os
        for name, stamp in [("z.txt", 1700000000), ("a.pdf", 1700000200), ("b.txt", 1700000100)]:
            p = self.root / name
            p.write_text(name)
            os.utime(p, (stamp, stamp))
        folder = self.root / "m-folder"
        folder.mkdir()
        os.utime(folder, (1700000150, 1700000150))
        def names(key, order):
            return [x["name"] for x in json.loads(self.get("/api/list?sort="+key+"&order="+order))["items"]]
        self.assertEqual(names("name", "asc"), ["a.pdf", "b.txt", "m-folder", "z.txt"])
        self.assertEqual(names("name", "desc"), ["z.txt", "m-folder", "b.txt", "a.pdf"])
        self.assertEqual(names("modified", "desc"), ["a.pdf", "m-folder", "b.txt", "z.txt"])
        self.assertEqual(names("modified", "asc"), ["z.txt", "b.txt", "m-folder", "a.pdf"])
        self.assertEqual(names("type", "asc"), ["m-folder", "a.pdf", "b.txt", "z.txt"])
        self.assertEqual(names("type", "desc"), ["b.txt", "z.txt", "a.pdf", "m-folder"])
        self.denied(400, lambda: self.get("/api/list?sort=invalid"))

if __name__ == "__main__":
    unittest.main()
