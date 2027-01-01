"""A single daily slot. Only the final authenticated stage has upload authority."""

import fcntl
import json
import os
import sys
import tempfile
from datetime import datetime
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import bank
from bilibili import Creator
from check import inspect, require
from cut import edit
from render import validate

ZONE = ZoneInfo("Asia/Shanghai")


def clock():
    return datetime.now(ZONE)


def read(p):
    return json.loads(p.read_text())


def write(p, d):
    with tempfile.NamedTemporaryFile("w", dir=p.parent, delete=False) as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, p)
    fd = os.open(p.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def initialize():
    return dict(owner=None, history=[], pending=None)


def reconcile(db, path, client, rows):
    q = db.get("pending")
    if not q:
        return
    found = [a for a in rows if a["title"] == q["title"]]
    require(len(found) == 1, "uncertain submission; no resubmission")
    a = found[0]
    bv = a["bvid"]
    require(bv and q.get("bvid", bv) == bv, "receipt mismatch")
    require(client.verify(bv, q["title"]), "statement not confirmed")
    q["bvid"] = bv
    if a.get("state") == 0 and a.get("is_only_self") == 0 and a.get("no_public") == 0:
        db["history"].append(dict(q, status="public"))
        db["pending"] = None
    write(path, db)


def run(root, client, build, now=clock):
    inventory = bank.clips(root)
    for i in inventory:
        validate(i)
    path = root / "ledger.json"
    require(path.is_file(), "explicit one-time enrollment required")
    db = read(path)
    client.identity()
    require(db["owner"] == client.mid, "account is not enrolled")
    rows = client.recent()
    reconcile(db, path, client, rows)
    if db["pending"]:
        return "review pending"
    at = now()
    day = at.date().isoformat()
    if not (21 <= at.hour < 23):
        return "outside posting hours"
    if any(row["day"] == day for row in db["history"]):
        return "daily slot already used"
    if any(
        datetime.fromtimestamp(int(row["ctime"]), ZONE).date() >= at.date()
        for row in rows
    ):
        return "archive already active today"
    prior = {a["title"] for a in db["history"] + rows}
    ids = {a["id"] for a in db["history"]}
    item = next(
        (a for a in inventory if a["title"] not in prior and a["id"] not in ids), None
    )
    require(item is not None, "inventory exhausted")
    folder = root / "renders" / item["id"]
    qa = build(item, folder)
    require(
        qa["video_sha256"] not in {z["sha"] for z in db["history"]}, "repeated media"
    )
    body = client.stage(item, folder, qa)
    client.identity()
    t = now()
    require(t.date() == at.date() and 21 <= t.hour < 23, "slot expired")
    require(
        all(
            a["title"] != item["title"]
            and datetime.fromtimestamp(int(a["ctime"]), ZONE).date() < t.date()
            for a in client.recent()
        ),
        "archive changed",
    )
    # Durable intent first. An ambiguous result always stays pending.
    db["pending"] = dict(
        day=day, id=item["id"], title=item["title"], sha=qa["video_sha256"]
    )
    write(path, db)
    db["pending"]["bvid"] = client.submit(body)
    write(path, db)
    reconcile(db, path, client, client.recent())
    return "review pending" if db["pending"] else "public"


def main(mode):
    os.umask(0o077)
    require(mode in ("enroll", "publish", "status"), "invalid mode")
    secret = os.environ.pop("WANHE_BILI", "")
    require(secret and os.getenv("WANHE_DATA"), "credentials or cloud volume missing")
    root = Path(os.environ["WANHE_DATA"]).resolve(strict=True)
    require(
        not root.is_relative_to(Path.cwd()),
        "private volume must be outside the checkout",
    )
    client = Creator(secret)
    with (root / "writer.lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if mode == "enroll":
            client.identity()
            require(
                not (root / "ledger.json").exists() and client.recent() == [],
                "only enroll a fresh account once",
            )
            require(len(bank.clips(root)) > 0, "no scripts")
            write(root / "ledger.json", dict(initialize(), owner=client.mid))
            print("new account verified; no submission")
        else:

            def build(item, folder):
                edit(item, folder, root / "media/takes", partial(bank.load, root))
                return inspect(folder)

            if mode == "status":
                client.identity()
                path = root / "ledger.json"
                db = read(path)
                require(db["owner"] == client.mid, "wrong owner")
                reconcile(db, path, client, client.recent())
                print(
                    "review pending" if db["pending"] else "no outstanding submission"
                )
            else:
                print(run(root, client, build))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as exc:
        # Do not expose the URL, cookies, server responses or private titles to logs.
        print(
            "Stopped safely. Check account, pending receipt, cloud disk and QA.",
            type(exc).__name__,
        )
        sys.exit(1)
