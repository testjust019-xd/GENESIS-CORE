"""Read-only extra sources for Explorer: public GitHub repositories and YouTube videos.

Only public data, no accounts, no tokens, no downloads of video files. Hosts are allow-listed and
every response is size-capped. Everything returned is untrusted text for a human to review.
"""

from __future__ import annotations

import base64
import html
import json
import re
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

ALLOWED_HOSTS = {"api.github.com", "www.youtube.com", "youtube.com", "youtu.be"}
MAX_BYTES = 1_500_000
Fetcher = Callable[[str], str]


class SourceError(RuntimeError):
    pass


class _SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        if (urlparse(newurl).hostname or "") not in ALLOWED_HOSTS or urlparse(newurl).scheme != "https":
            raise SourceError("Redirect to a host that is not allowed.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_text(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "") not in ALLOWED_HOSTS:
        raise SourceError("Host is not on the Explorer allow-list.")
    request = Request(url, headers={"User-Agent": "GENESIS-CORE/0.1 (+local explorer)", "Accept-Language": "en,fr;q=0.8",
                                    "Accept": "application/vnd.github+json, text/html, text/xml, */*;q=0.5"})
    try:
        with build_opener(_SameHostRedirect).open(request, timeout=12) as response:
            raw = response.read(MAX_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise SourceError(f"Request failed: {exc}") from exc
    if len(raw) > MAX_BYTES:
        raise SourceError("Response is too large.")
    return raw.decode("utf-8", errors="replace")


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text or "")).strip()[:limit]


# ---------------------------------------------------------------- GitHub
def strip_markdown(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)       # images and badges
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)    # links keep their text
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    return _clean(re.sub(r"[#>*_`|]", " ", text), 100_000)


def github_items(query: str, limit: int, fetch: Fetcher = fetch_text, readmes: int = 2) -> list[dict[str, Any]]:
    data = json.loads(fetch("https://api.github.com/search/repositories?" +
                            urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": max(1, min(limit, 10))})))
    items = []
    for index, repo in enumerate((data.get("items") or [])[:limit]):
        full = str(repo.get("full_name") or "")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", full):
            continue
        snippet = _clean(str(repo.get("description") or ""), 300)
        stars = repo.get("stargazers_count")
        if index < readmes:
            try:
                readme = json.loads(fetch(f"https://api.github.com/repos/{full}/readme"))
                body = base64.b64decode(readme.get("content") or "").decode("utf-8", errors="replace")
                snippet = _clean(f"{snippet} README: {strip_markdown(body)}", 700)
            except (SourceError, ValueError, json.JSONDecodeError):
                pass
        items.append({"title": f"{full}" + (f" ({stars} stars)" if isinstance(stars, int) else ""),
                      "url": f"https://github.com/{full}", "snippet": snippet, "origin": "github"})
    return items


# ---------------------------------------------------------------- YouTube
def video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host == "youtu.be":
        candidate = parsed.path.strip("/")
    elif host in {"www.youtube.com", "youtube.com", "m.youtube.com"} and parsed.path == "/watch":
        candidate = (parse_qs(parsed.query).get("v") or [""])[0]
    else:
        return None
    return candidate if re.fullmatch(r"[\w-]{11}", candidate) else None


def parse_caption_url(page: str, prefer: tuple[str, ...] = ("en", "fr")) -> str | None:
    match = re.search(r'"captionTracks":(\[.*?\])', page)
    if not match:
        return None
    try:
        tracks = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    tracks = [t for t in tracks if isinstance(t, dict) and str(t.get("baseUrl", "")).startswith("https://www.youtube.com/")]
    for lang in prefer:
        for track in tracks:
            if str(track.get("languageCode", "")).lower().startswith(lang):
                return track["baseUrl"]
    return tracks[0]["baseUrl"] if tracks else None


def parse_transcript(xml: str, limit: int = 6000) -> str:
    parts = re.findall(r"<text[^>]*>(.*?)</text>", xml, flags=re.DOTALL)
    return _clean(html.unescape(" ".join(html.unescape(p) for p in parts)), limit)


def youtube_transcript(url: str, fetch: Fetcher = fetch_text) -> str:
    vid = video_id(url)
    if not vid:
        raise SourceError("Not a YouTube video URL.")
    caption = parse_caption_url(fetch(f"https://www.youtube.com/watch?v={quote(vid)}"))
    if not caption:
        raise SourceError("This video has no public captions.")
    return parse_transcript(fetch(caption))


def youtube_items(query: str, limit: int, provider: Any, fetch: Fetcher = fetch_text,
                  transcripts: int = 2) -> list[dict[str, Any]]:
    """Find tutorials through the configured search provider, then read captions of the first few."""
    if provider is None:
        raise SourceError("YouTube discovery needs a web search provider.")
    found = provider.search(f"{query} site:youtube.com", limit * 3)
    items = []
    for result in found:
        vid = video_id(str(result.get("url", "")))
        if not vid or any(i["url"].endswith(vid) for i in items):
            continue
        snippet = _clean(str(result.get("snippet") or ""), 300)
        if len(items) < transcripts:
            try:
                snippet = _clean(f"{snippet} CAPTIONS: {youtube_transcript(result['url'], fetch)}", 900)
            except (SourceError, ValueError):
                pass
        items.append({"title": _clean(str(result.get("title") or vid), 200), "url": f"https://www.youtube.com/watch?v={vid}",
                      "snippet": snippet, "origin": "youtube"})
        if len(items) >= limit:
            break
    return items
