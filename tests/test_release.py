import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import bilibili as b
import daily as d
from check import require
from models import sha
from render import validate

MID = "12345"
SECRET = json.dumps(
    {
        "expected_mid": MID,
        "accept_public_post": True,
        "cookies": {
            "DedeUserID": MID,
            "bili_jct": "demo-csrf",
            "SESSDATA": "demo-session",
        },
    }
)
BV = "BV1waNhe0001"


class Service:
    def __init__(self, simulate_loss=False):
        self.ambiguous = simulate_loss
        self.submits = 0
        self.rows = []
        self.owner = MID
        self.ai = 1
        self.uploaded = bytearray()

    def __call__(self, method, url, h, body):
        if ".bilivideo.com/" in url:
            require("Cookie" not in h, "cookies leaked")
            if "?uploads&" in url:
                return dict(upload_id="demo")
            if method == "PUT":
                self.uploaded += body
                return {}
            return {"OK": 1}
        require("Cookie" in h, "no login")
        if "/nav" in url:
            data = dict(mid=self.owner, isLogin=True)
        elif "/archives?" in url:
            data = dict(arc_audits=self.rows)
        elif "/preupload?" in url:
            return dict(
                endpoint="//upos-cs-upcdnqn.bilivideo.com",
                upos_uri="upos://test/FIXTURE.mp4",
                auth="test",
                chunk_size=256000,
                biz_id=42,
            )
        elif "/cover/up" in url:
            data = dict(url="https://i0.hdslb.com/bfs/test.jpg")
        elif "/web/add?" in url:
            self.submits += 1
            form = json.loads(body)
            require(
                form["creation_statement"] == {"id": 1} and form["copyright"] == 1,
                "bad declaration",
            )
            self.rows = [
                dict(
                    Archive=dict(
                        title=form["title"],
                        mid=self.owner,
                        bvid=BV,
                        state=0,
                        is_only_self=0,
                        no_public=0,
                        ctime=1798812000,
                    )
                )
            ]
            if self.ambiguous:
                raise TimeoutError()
            data = dict(bvid=BV)
        elif "/archive/view?" in url:
            data = dict(
                archive=dict(
                    self.rows[0]["Archive"], creation_statement=dict(id=self.ai)
                )
            )
        else:
            raise AssertionError("unknown route")
        return dict(code=0, data=data)


class TestDaily(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir()
        item = d.read(Path("sample.json"))
        (self.root / "config/season01.txt").write_text(
            "001|test|" + item["title"] + "|" + "/".join(item["lines"])
        )
        self.s = Service()
        self.client = b.Creator(SECRET, self.s)
        self.path = self.root / "ledger.json"
        d.write(self.path, dict(d.initialize(), owner=MID))

    def tearDown(self):
        self.temp.cleanup()

    def build(self, item, p):
        p.mkdir(exist_ok=True, parents=True)
        v = p / "video.mp4"
        c = p / "cover.jpg"
        v.write_bytes(b"v" * 520301)
        c.write_bytes(b"jpeg")
        return dict(video_sha256=sha(v), cover_sha256=sha(c))

    def task(self, h=21):
        return d.run(
            self.root,
            self.client,
            self.build,
            now=lambda: datetime(2027, 1, 1, h, 17, tzinfo=d.ZONE),
        )

    def test_only_once(self):
        self.assertEqual(self.task(), "public")
        self.assertEqual(len(self.s.uploaded), 520301)
        self.task()
        self.assertEqual(self.s.submits, 1)

    def test_blocked_before_window(self):
        self.task(20)
        self.task(23)
        self.assertEqual(self.s.submits, 0)

    def test_recover_after_lost_receipt(self):
        self.s.ambiguous = True
        with self.assertRaises(TimeoutError):
            self.task()
        self.task()
        self.assertEqual(self.s.submits, 1)
        self.assertEqual(d.read(self.path)["history"][0]["bvid"], BV)

    def test_missing_receipt_does_not_retry(self):
        self.s.ambiguous = True
        with self.assertRaises(TimeoutError):
            self.task()
        self.s.rows = []
        with self.assertRaises(ValueError):
            self.task()
        self.assertEqual(self.s.submits, 1)

    def test_mismatch(self):
        self.s.owner = "24680"
        with self.assertRaises(ValueError):
            self.task()
        self.assertEqual(self.s.submits, 0)

    def test_ai_check(self):
        self.s.ai = 0
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.task()
        self.assertEqual(self.s.submits, 1)

    def test_no_marketing(self):
        item = d.read(Path("sample.json"))
        for phrase in ["下载", "APP", "加群", "课程", "肾虚"]:
            with self.assertRaises(ValueError):
                validate(dict(item, title="今晚" + phrase))

    def test_no_silent_enable(self):
        with self.assertRaises(ValueError):
            b.credential(SECRET.replace("true", "false"))

    def test_new_volume_stops(self):
        self.path.unlink()
        with self.assertRaises(ValueError):
            self.task()

    def test_no_wrong_cookie(self):
        with self.assertRaises(ValueError):
            b.credential(SECRET.replace("12345", "12346", 1))


if __name__ == "__main__":
    unittest.main()
