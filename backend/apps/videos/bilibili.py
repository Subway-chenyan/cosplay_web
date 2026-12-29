"""Resolve public Bilibili links without making a successful lookup a save requirement."""
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import requests
from django.core.cache.backends.locmem import LocMemCache

logger = logging.getLogger(__name__)
# Short-lived, bounded per worker. A Redis outage must not disable the upload form.
_cache = LocMemCache("bilibili-public", {"MAX_ENTRIES": 512})
BV = re.compile(r"BV[A-Za-z0-9]{10}", re.I | re.ASCII)
AV = re.compile(r"av[1-9][0-9]{0,17}", re.I)
LINK = re.compile(
    r"(?<![a-zA-Z0-9._/@-])(?:https?://)?(?:(?:(?:www|m)\.)?bilibili\.com|b23\.tv|bili2233\.cn)/[^\s<>\"'，。！？【】]+",
    re.I,
)
PAGE = "https://www.bilibili.com/video/{}/"
INVALID = "请粘贴完整的 B 站视频链接、分享文案、BV 号或 AV 号。"
UNRESOLVED = "暂时无法解析该链接，请在 B 站打开视频后复制完整的 BV 链接。"


class InvalidLink(ValueError):
    pass


def parse_link(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise InvalidLink(INVALID)
    value = value.strip()
    match = LINK.search(value)
    if match:
        value = match.group().rstrip(")）]】,.;")
    if "/" not in value:
        value = "www.bilibili.com/video/" + value
    parsed = urlsplit(value if "://" in value else "https://" + value)
    host = parsed.netloc.lower()
    if parsed.scheme not in ("http", "https"):
        raise InvalidLink(INVALID)
    page = parse_qs(parsed.query).get("p", ["1"])[0]
    page = int(page) if re.fullmatch(r"[1-9][0-9]{0,3}", page) else 1
    if host in ("b23.tv", "bili2233.cn") and re.fullmatch(r"/[A-Za-z0-9_-]{1,64}/?", parsed.path):
        return f"https://{host}{parsed.path}", page
    video = re.fullmatch(r"/video/([A-Za-z0-9]+)/?", parsed.path, re.I)
    if host not in ("www.bilibili.com", "m.bilibili.com", "bilibili.com") or not video:
        raise InvalidLink(INVALID)
    code = video[1]
    if BV.fullmatch(code):
        return "BV" + code[2:], page
    if AV.fullmatch(code):
        return code.lower(), page
    raise InvalidLink(INVALID)


def _request(url, deadline, *, params=None):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise requests.Timeout()
    return requests.get(
        url, params=params, allow_redirects=False, stream=True,
        timeout=(min(1.5, remaining / 2), min(2.5, remaining / 2)),
        headers={
            "Accept": "application/json" if params else "text/html",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://www.bilibili.com/",
            "User-Agent": "CosDrama/1.0 (+https://www.cosdrama.cn/)",
        },
    )


def _body(response, deadline):
    data = bytearray()
    for chunk in response.iter_content(16384):
        if monotonic() > deadline or len(data) + len(chunk) > 2_000_000:
            raise requests.Timeout()
        data.extend(chunk)
    return data.decode("utf-8", errors="replace")


def _resolve_short(url, deadline):
    cached = _cache.get(url)
    if cached:
        return cached
    try:
        with _request(url, deadline) as response:
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location", "")
                if location.startswith("//"):
                    location = "https:" + location
                code, page = parse_link(location)
                if not code.startswith("https:"):
                    _cache.set(url, (code, page), 3600)
                    return code, page
    except (requests.RequestException, ValueError):
        pass
    raise InvalidLink(UNRESOLVED)


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _metadata(code, data, source):
    if not isinstance(data, dict):
        return None
    bvid = _text(data.get("bvid")) or code
    title = _text(data.get("title"))
    if not BV.fullmatch(bvid) or not title or (code.startswith("BV") and code != bvid):
        return None
    if code.startswith("av") and str(data.get("aid")) != code[2:]:
        return None
    pic = _text(data.get("pic"))
    if pic.startswith("//"):
        pic = "https:" + pic
    pic = re.sub(r"^http://", "https://", pic)
    if len(pic) > 200 or not re.fullmatch(r"https://(?:[a-z0-9-]+\.)*hdslb\.com/[^\s]+", pic, re.I):
        pic = ""
    year = None
    try:
        stamp = int(data.get("pubdate") or 0)
        if stamp > 0:
            year = datetime.fromtimestamp(stamp, timezone(timedelta(hours=8))).year
    except (TypeError, ValueError, OSError, OverflowError):
        pass
    return {
        "bv_number": bvid, "title": title[:255], "description": _text(data.get("desc")),
        "thumbnail": pic, "year": year, "source": source,
    }


class _PageTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
            self.meta[key] = _text(attrs.get("content"))


def _from_page(code, html):
    initial = re.search(r"window\.__INITIAL_STATE__\s*=\s*", html)
    if initial:
        try:
            state, _ = json.JSONDecoder().raw_decode(html, initial.end())
            if isinstance(state, dict):
                result = _metadata(code, state.get("videoData"), "page")
                if result:
                    return result
        except (ValueError, RecursionError):
            pass
    tags = _PageTags()
    tags.feed(html)
    meta = tags.meta
    title = meta.get("og:title", "")
    if not title or "安全验证" in title or "访问异常" in title:
        return None
    # Generic error pages must never become the title of a video.
    canonical = meta.get("og:url", "")
    if canonical:
        try:
            if parse_link(canonical)[0] != code:
                return None
        except ValueError:
            return None
    elif not (meta.get("og:image") or meta.get("og:type", "").startswith("video")):
        return None
    result = _metadata(code, {
        "title": re.sub(r"[_-]哔哩哔哩(?:_bilibili)?$", "", title),
        "desc": meta.get("og:description") or meta.get("description"),
        "pic": meta.get("og:image"),
    }, "page")
    published = meta.get("uploadDate") or meta.get("datePublished") or ""
    if result and re.match(r"^20[0-9]{2}-", published):
        result["year"] = int(published[:4])
    return result


def _lookup(code, deadline):
    params = {"bvid": code} if code.startswith("BV") else {"aid": code[2:]}
    try:
        with _request("https://api.bilibili.com/x/web-interface/view", deadline, params=params) as response:
            if response.status_code == 429:
                return None
            if response.status_code == 200:
                payload = json.loads(_body(response, deadline))
                if isinstance(payload, dict) and payload.get("code") == 0:
                    result = _metadata(code, payload.get("data"), "api")
                    if result:
                        return result
            logger.info("Bilibili metadata unavailable, HTTP %s", response.status_code)
    except (requests.RequestException, ValueError, RecursionError):
        logger.info("Bilibili metadata request failed")
    try:
        with _request(PAGE.format(code), deadline) as response:
            if response.status_code == 200:
                return _from_page(code, _body(response, deadline))
    except (requests.RequestException, ValueError, RecursionError, AssertionError):
        logger.info("Public video page unavailable")
    return None


def get_metadata(value):
    deadline = monotonic() + 7
    try:
        code, page = parse_link(value)
    except ValueError:
        raise InvalidLink(INVALID) from None
    if code.startswith("https:"):
        code, target_page = _resolve_short(code, deadline)
        if page == 1:
            page = target_page
    # Only cache verified public fields. The selected part and pasted title belong to this request.
    data = _cache.get(code)
    if not data:
        data = _lookup(code, deadline)
        if data:
            _cache.set(code, data, 900)
    if not data:
        if not code.startswith("BV"):
            raise InvalidLink(UNRESOLVED)
        share = re.search(r"【(.{1,255})】", value)
        data = {
            "bv_number": code, "source": "link", "year": None,
            "title": share[1].strip() if share else "", "description": "", "thumbnail": "",
            "warning": "已识别 BV 号，暂未获取到 B 站详情。请核对标题和年份后保存，或稍后重试。",
        }
    url = PAGE.format(data["bv_number"])
    return {**data, "url": url + (f"?p={page}" if page > 1 else "")}
