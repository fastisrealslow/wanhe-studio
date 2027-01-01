"""Run the real transfer and submission code against an in-memory recording double."""

import json
from pathlib import Path

from bilibili import Creator
from check import inspect, require
from tests.test_release import SECRET, Service


def verify(folder, item):
    stub = Service()
    client = Creator(SECRET, stub)
    client.identity()
    require(client.recent() == [], "expected empty archive")
    qa = inspect(folder)
    request = client.stage(item, folder, qa)
    bv = client.submit(request)
    require(
        stub.uploaded == (folder / "video.mp4").read_bytes(), "transfer changed media"
    )
    require(
        client.verify(bv, item["title"])
        and stub.submits == 1
        and client.recent()[0]["bvid"] == bv,
        "contract",
    )
    evidence = {
        "network_calls": 0,
        "simulated_posts": 1,
        "published": False,
        "ai_statement": True,
        "verified_sha256": qa["video_sha256"],
    }
    (folder / "mock.json").write_text(json.dumps(evidence, indent=2))
    print(evidence)


if __name__ == "__main__":
    verify(Path("build"), json.loads(Path("sample.json").read_text()))
