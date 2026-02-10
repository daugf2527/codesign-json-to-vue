import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def eprint(msg: str):
    print(msg, file=sys.stderr)


def slugify(name: str) -> str:
    name = name.strip()
    name = re.sub(r"\s+", "_", name)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    name = re.sub(r"_+", "_", name).strip("_")
    return name


def is_ascii(text: str) -> bool:
    try:
        return text.isascii()
    except AttributeError:
        return all(ord(ch) < 128 for ch in text)


def parse_ids_from_url(url: str):
    m = re.search(r"/app/design/(\d+)/(\d+)/inspect(?:/|\?|$)", url)
    if m:
        return m.group(1), m.group(2)
    return None, None


def http_get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 30):
    req = Request(url, headers=headers or {})
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read().decode("utf-8")
    return json.loads(data)


def find_project_root(start: Path) -> Path:
    cur = start.resolve()
    for _ in range(8):
        if (cur / "package.json").exists() or (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return start.resolve()


def load_token(
    project_root: Path,
    explicit: Optional[str],
    token_file: Optional[str],
) -> Optional[str]:
    if explicit:
        return explicit
    env = os.environ.get("CODESIGN_TOKEN")
    if env:
        return env
    candidates = []
    if token_file:
        candidates.append(Path(token_file).expanduser())
    candidates += [
        project_root / ".codesign_token",
        project_root / "designs" / ".codesign_token",
    ]
    for path in candidates:
        if path.exists():
            return path.read_text(encoding="utf-8").strip()
    return None


def preview_url_from_info(info: Dict) -> Optional[str]:
    image = info.get("image") or {}
    image_url = image.get("url")
    if image_url:
        return image_url
    preview_path = info.get("preview_path")
    if preview_path:
        cdn_host = info.get("cdn_host") or "https://cdn4.codesign.qq.com"
        if not preview_path.startswith("/"):
            preview_path = "/" + preview_path
        return cdn_host.rstrip("/") + preview_path
    return None


def guess_ext(url: str) -> str:
    path = urlparse(url).path
    suffix = Path(path).suffix
    if suffix and len(suffix) <= 5:
        return suffix
    return ".png"


def download_binary(url: str, dest: Path):
    headers = {
        "accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.4 Safari/605.1.15",
        "accept-language": "zh-CN,zh-Hans;q=0.9,en;q=0.8",
    }
    req = Request(url, headers=headers)
    with urlopen(req, timeout=60) as resp:
        data = resp.read()
    dest.write_bytes(data)


_PREVIEW_COMPRESS_QUERY = "imageMogr2/thumbnail/1580x/format/jpg/quality/85"


def preview_compressed_url(url: str) -> str:
    if _PREVIEW_COMPRESS_QUERY in url:
        return url
    return f"{url}&{_PREVIEW_COMPRESS_QUERY}" if "?" in url else f"{url}?{_PREVIEW_COMPRESS_QUERY}"


def download_preview_with_fallback(url: str, dest: Path) -> str:
    compressed = preview_compressed_url(url)
    try:
        download_binary(compressed, dest)
        return compressed
    except Exception:
        if compressed != url:
            download_binary(url, dest)
            return url
        raise
