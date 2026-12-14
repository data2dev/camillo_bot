import hashlib
import json
import logging
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)


class JsonClient:
    def __init__(self, cache: Path, user_agent: str, interval: float = 0.25, *, headers=None, shared_queue=False):
        self.cache = cache
        self.headers = {"User-Agent": user_agent, **(headers or {})}
        self.interval = interval
        self.shared_queue = shared_queue
        self.next_request = {}

    def get(self, url: str, *, max_age: float | None = None, validate=None, decode=json.load):
        key = hashlib.sha256(url.encode()).hexdigest()
        cached = self.cache / f"{key}.json"
        if cached.exists() and (
            max_age is None or time.time() - cached.stat().st_mtime <= max_age
        ):
            try:
                payload = json.loads(cached.read_text(encoding="utf-8"))
                if validate:
                    validate(payload)
                return payload
            except ValueError:
                LOG.warning("Refreshing an invalid cached response from %s", urlsplit(url).hostname)

        host = urlsplit(url).hostname
        queue = "all" if self.shared_queue else host
        request = Request(url, headers=self.headers)
        for attempt in range(4):
            time.sleep(max(0, self.next_request.get(queue, 0) - time.monotonic()))
            self.next_request[queue] = time.monotonic() + self.interval
            try:
                with urlopen(request, timeout=30) as response:
                    payload = decode(response)
                if validate:
                    validate(payload)
                break
            except HTTPError as error:
                if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                    raise
                retry_after = error.headers.get("Retry-After", "")
                delay = max(2**attempt, int(retry_after)) if retry_after.isdigit() else 2**attempt
            except (URLError, TimeoutError, ValueError):
                if attempt == 3:
                    raise
                delay = 2**attempt
            LOG.warning("Retrying %s in %ss", host, delay)
            time.sleep(delay)

        self.cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.cache, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            try:
                json.dump(payload, temporary)
                temporary.close()
                temporary_path.replace(cached)
            finally:
                temporary_path.unlink(missing_ok=True)
        return payload
