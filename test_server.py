import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from server import BASE, make_server, check_name, Problem, search, project_temp

class TestAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = project_temp()
        self.root = self.tmp.__enter__() / "root"
        self.favorite_file = self.root.parent / "favorites.local.json"
        self.srv = make_server(0, self.root, es="", favorite_file=self.favorite_file)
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
