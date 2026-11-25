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
        self.srv = make_server(0, self.root, es="")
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

    def test_sort(self):
        import os
        for name, stamp in [("z.txt", 1700000000), ("a.pdf", 1700000200), ("b.txt", 1700000100)]:
            p = self.root / name
            p.write_text(name)
            os.utime(p, (stamp, stamp))
        def names(key, order):
            return [x["name"] for x in json.loads(self.get("/api/list?sort="+key+"&order="+order))["items"]]
        self.assertEqual(names("name", "asc"), ["a.pdf", "b.txt", "z.txt"])
        self.assertEqual(names("name", "desc"), ["z.txt", "b.txt", "a.pdf"])
        self.assertEqual(names("modified", "desc"), ["a.pdf", "b.txt", "z.txt"])
        self.assertEqual(names("modified", "asc"), ["z.txt", "b.txt", "a.pdf"])
        self.assertEqual(names("type", "asc"), ["a.pdf", "b.txt", "z.txt"])
        self.assertEqual(names("type", "desc"), ["b.txt", "z.txt", "a.pdf"])
        self.denied(400, lambda: self.get("/api/list?sort=invalid"))

if __name__ == "__main__":
    unittest.main()
