"""Bounded downloads and a verified cache of original media."""
import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

CACHE = Path(os.environ.get("ATLAS_CACHE_DIR", Path(__file__).resolve().parents[1] / ".atlas-cache"))
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "YourTravelAtlasMediaRenderer/2.0 (+https://github.com/benbarraclough/yourtravelatlas-media)"
TRANSIENT = {408, 429, 500, 502, 503, 504}


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def https_url(url, hosts=None):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.port not in (None, 443) or (hosts and parsed.hostname not in hosts)):
        raise ValueError(f"Unsupported HTTPS media URL: {url}")
    return parsed


def retry_delay(value, attempt):
    try:
        return max(2 ** attempt, int(value))
    except ValueError:
        try:
            return max(2 ** attempt, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 2 ** attempt


def stream(url, target, hosts, kind, limit):
    for _ in range(6):
        host = https_url(url, hosts).hostname
        if host in {"upload.wikimedia.org", "thumb.wikimedia.org"}:
            time.sleep(2)
        with SESSION.get(url, timeout=(15, 30), stream=True, allow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError(f"Expected a complete {kind} response from {url}")
            media_type = response.headers.get("Content-Type", "").split(";")[0].lower()
            if not (media_type.startswith(kind + "/") or kind == "video" and media_type == "application/octet-stream"):
                raise ValueError(f"Expected {kind}, received {media_type or 'no content type'} from {url}")
            count = 0
            deadline = time.monotonic() + 120
            with target.open("wb") as output:
                for chunk in response.iter_content(128 * 1024):
                    if time.monotonic() > deadline:
                        raise requests.Timeout(f"Download exceeded 120s for {url}")
                    count += len(chunk)
                    if count > limit:
                        raise ValueError(f"Source exceeds {limit} bytes: {url}")
                    output.write(chunk)
            return
    raise ValueError(f"Too many redirects: {url}")


def acquire(url, hosts, kind, limit, validate):
    """Cache by exact URL, verify a checksum and decode/probe on every hit."""
    https_url(url, hosts)
    key = hashlib.sha256(f"{kind}:{url}".encode()).hexdigest()
    folder = CACHE / kind
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / key
    checksum = folder / f"{key}.sha256"
    try:
        sha = digest(target)
        if target.stat().st_size <= limit and sha == checksum.read_text().strip():
            return target, sha, validate(target)
    except (OSError, ValueError, RuntimeError):
        pass  # A bad entry can be replaced by the exact same approved source.
    if os.environ.get("ATLAS_OFFLINE") == "1":
        raise requests.ConnectionError(f"No valid offline cache entry for {url}")
    with tempfile.TemporaryDirectory(prefix="download-", dir=folder) as work:
        temp = Path(work) / "media"
        for attempt in range(3):
            try:
                stream(url, temp, hosts, kind, limit)
                break
            except requests.RequestException as exc:
                response = exc.response
                if response is not None and response.status_code not in TRANSIENT:
                    raise
                delay = retry_delay(response.headers.get("Retry-After", "") if response is not None else "", attempt)
                if attempt == 2 or delay > 30:
                    raise
                print(f"Retrying {kind} source in {delay:.0f}s: {url}", flush=True)
                time.sleep(delay)
        data = validate(temp)
        sha = digest(temp)
        proof = Path(work) / "checksum"
        proof.write_text(sha + "\n")
        temp.replace(target)
        proof.replace(checksum)
    return target, sha, data
