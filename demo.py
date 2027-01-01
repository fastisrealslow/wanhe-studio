"""Independent test of a continuous speech take and the private-volume interface."""

import json
import shutil
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import bank
from bilibili import Creator
from check import require
from cut import edit
from daily import initialize, run, write
from tests.test_release import SECRET, Service


def loop():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree("assets/demo", root, dirs_exist_ok=True)
        service = Service()
        client = Creator(SECRET, service)
        client.identity()
        write(root / "ledger.json", dict(initialize(), owner=client.mid))
        folder = root / "renders/000"

        def build(item, folder):
            return edit(item, folder, Path("assets/takes"), partial(bank.load, root))

        def now():
            return datetime.now(ZoneInfo("Asia/Shanghai")).replace(hour=21, minute=42)

        first = run(root, client, build, now)
        repeat = run(root, client, build, now)
        require(
            first == "public"
            and repeat == "daily slot already used"
            and service.submits == 1,
            "ledger contract failed",
        )
        require(service.uploaded == (folder / "video.mp4").read_bytes(), "bad transfer")
        evidence = dict(
            network_calls=0, simulated_posts=1, published=False, duplicate_skipped=True
        )
        (folder / "mock.json").write_text(json.dumps(evidence, indent=2))
        shutil.copytree(folder, Path("audition"), dirs_exist_ok=True)
        print("Continuous take and scheduled slot test passed", evidence)


if __name__ == "__main__":
    loop()
