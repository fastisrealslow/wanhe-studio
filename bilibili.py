"""Opt-in Bilibili web creator adapter. Requests are not logged. No mutation retries."""

import base64
import json
import math
import re
import urllib.parse
import urllib.request

from check import require
from models import sha
from render import validate

MEMBER = "https://member.bilibili.com"
API = "https://api.bilibili.com"
AI = 1


def credential(text):
    obj = json.loads(text)
    mid = str(obj["expected_mid"])
    raw = obj.get("cookie_info", {}).get("cookies") or obj.get("cookies", {})
    if isinstance(raw, list):
        raw = {p["name"]: p["value"] for p in raw}
    require(
        re.fullmatch("[1-9][0-9]{1,18}", mid) and obj.get("accept_public_post") is True,
        "not_armed",
    )
    require(str(raw.get("DedeUserID")) == mid, "wrong_cookie_owner")
    values = {
        k: str(raw[k])
        for k in (
            "SESSDATA",
            "bili_jct",
            "DedeUserID",
            "DedeUserID__ckMd5",
            "buvid3",
            "buvid4",
            "sid",
        )
        if k in raw
    }
    require(
        all(values.get(k) for k in ("SESSDATA", "bili_jct", "DedeUserID")),
        "incomplete_auth",
    )
    require(
        all(re.fullmatch(r"[^;\s\x00-\x1f\x7f]+", x) for x in values.values()),
        "malformed_cookie",
    )
    return mid, values


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(method, url, headers, body=None):
    req = urllib.request.Request(url, headers=headers, data=body, method=method)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=65) as res:
        require(200 <= res.status < 300, "http_status")
        if method == "PUT":
            return {}
        return json.loads(res.read(8 * 1024 * 1024))


def payload(item, filename, cover):
    validate(item)
    require(re.fullmatch("[A-Za-z0-9_-]{2,180}", filename), "bad_media_name")
    require(
        re.fullmatch(r"(?:https?:)?//[\w.-]+\.hdslb\.com/[\w./-]+", cover), "bad_cover"
    )
    return {
        "title": item["title"],
        "copyright": 1,
        "no_reprint": 1,
        "tid": 21,
        "cover": cover,
        "tag": "自律,戒色,睡前,生活记录,AI生成",
        "creation_statement": {"id": AI},
        "desc": "含有AI生成内容。真人出镜，声音由 AI 合成。仅分享日常习惯练习，请勿留言个人隐私。"
        if item.get("camera")
        else "含有AI生成内容。出镜者为原创虚拟角色，画面和声音由 AI 生成。仅分享日常习惯练习，请勿留言个人隐私。",
        "subtitle": {"open": 0, "lan": ""},
        "videos": [{"filename": filename, "title": item["title"], "desc": ""}],
        "web_os": 1,
        "desc_format_id": 0,
        "dynamic": "",
    }


class Creator:
    def __init__(self, text, transport=send):
        self.mid, self.cookies = credential(text)
        self.tx = transport

    def request(self, method, url, params=None, form=None, message=None):
        require(url.startswith((MEMBER + "/", API + "/")), "untrusted_origin")
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36",
            "Referer": MEMBER + "/platform/upload/video/frame",
            "Origin": MEMBER,
            "Cookie": "; ".join(k + "=" + v for k, v in self.cookies.items()),
        }
        if params:
            url += "?" + urllib.parse.urlencode(params)
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
        if message is not None:
            body = json.dumps(message, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        obj = self.tx(method, url, headers, body)
        if "code" not in obj and url.startswith(MEMBER + "/preupload?"):
            return obj
        require(obj.get("code") == 0, "creator_api_denied")
        return obj["data"]

    def identity(self):
        a = self.request("GET", API + "/x/web-interface/nav")
        require(
            a.get("isLogin") is True and str(a.get("mid")) == self.mid, "wrong_account"
        )

    def recent(self):
        rows = self.request(
            "GET",
            MEMBER + "/x/web/archives",
            {
                "status": "pubed,not_pubed,is_pubing",
                "pn": 1,
                "ps": 50,
                "coop": 1,
                "interactive": 1,
            },
        )["arc_audits"]
        require(isinstance(rows, list), "bad_archive")
        out = []
        for row in rows:
            a = row.get("Archive") or row["archive"]
            require(str(a["mid"]) == self.mid, "wrong_archive_owner")
            out.append(
                {
                    k: a.get(k)
                    for k in (
                        "title",
                        "bvid",
                        "ctime",
                        "state",
                        "is_only_self",
                        "no_public",
                    )
                }
            )
        return out

    def verify(self, bv, title):
        require(re.fullmatch(r"BV[a-zA-Z0-9]{10}", bv), "invalid_bvid")
        info = self.request("GET", MEMBER + "/x/vupre/web/archive/view", {"bvid": bv})
        a = info.get("archive") or info.get("Archive") or {}
        require(
            a.get("bvid") == bv
            and a.get("title") == title
            and str(a.get("mid")) == self.mid,
            "verify_owner",
        )
        require((a.get("creation_statement") or {}).get("id") == AI, "verify_ai_label")
        return True

    def transfer(self, path):
        total = path.stat().st_size
        data = self.request(
            "GET",
            MEMBER + "/preupload",
            dict(
                r="upos",
                profile="ugcupos/bup",
                ssl=0,
                version="2.8.12",
                build=2081200,
                name=path.name,
                size=total,
                upcdn="qn",
                probe_version=20221109,
            ),
        )
        domain = data["endpoint"].removeprefix("https:").rstrip("/")
        uri = data["upos_uri"]
        require(
            re.fullmatch(r"//upos-[a-z0-9-]+\.bilivideo\.com", domain)
            and re.fullmatch(r"upos://[a-zA-Z0-9_/-]+\.mp4", uri),
            "unexpected_storage_host",
        )
        url = "https:" + domain + "/" + uri[7:]
        # Object-store requests do not receive account cookies.
        headers = {"X-Upos-Auth": data["auth"]}
        upload = self.tx("POST", url + "?uploads&output=json", headers, b"")[
            "upload_id"
        ]
        block = int(data["chunk_size"])
        require(0 < block <= 64 * 1024**2 and upload, "chunk_size")
        n = math.ceil(total / block)
        parts = []
        with path.open("rb") as stream:
            for i in range(n):
                chunk = stream.read(block)
                q = dict(
                    uploadId=upload,
                    chunks=n,
                    total=total,
                    chunk=i,
                    size=len(chunk),
                    partNumber=i + 1,
                    start=i * block,
                    end=i * block + len(chunk),
                )
                self.tx("PUT", url + "?" + urllib.parse.urlencode(q), headers, chunk)
                parts.append({"partNumber": i + 1, "eTag": "etag"})
        q = dict(
            name=path.name,
            uploadId=upload,
            biz_id=data["biz_id"],
            output="json",
            profile="ugcupos/bup",
        )
        done = self.tx(
            "POST",
            url + "?" + urllib.parse.urlencode(q),
            {**headers, "Content-Type": "application/json"},
            json.dumps({"parts": parts}).encode(),
        )
        require(done.get("OK") == 1, "incomplete_media")
        return uri.rsplit("/", 1)[1][:-4]

    def stage(self, item, folder, receipt):
        v = folder / "video.mp4"
        c = folder / "cover.jpg"
        require(
            sha(v) == receipt["video_sha256"] and sha(c) == receipt["cover_sha256"],
            "changed_media",
        )
        name = self.transfer(v)
        cover = self.request(
            "POST",
            MEMBER + "/x/vu/web/cover/up",
            form={
                "cover": "data:image/jpeg;base64,"
                + base64.b64encode(c.read_bytes()).decode(),
                "csrf": self.cookies["bili_jct"],
            },
        )
        require(
            sha(v) == receipt["video_sha256"] and sha(c) == receipt["cover_sha256"],
            "changed_during_transfer",
        )
        return payload(item, name, cover["url"])

    def submit(self, body):
        require(body.get("creation_statement", {}).get("id") == AI, "missing_ai_label")
        response = self.request(
            "POST",
            MEMBER + "/x/vu/web/add",
            {"csrf": self.cookies["bili_jct"]},
            message=body,
        )
        bv = response.get("bvid", "")
        require(re.fullmatch("BV[a-zA-Z0-9]{10}", bv), "receipt_uncertain")
        return bv
