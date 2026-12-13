"""Use the YouTube Data API to discover videos and collect public comments."""

import hashlib
import json
from datetime import datetime
from urllib.error import HTTPError
from urllib.parse import urlencode

from utils.http import JsonClient

ROOT = "https://www.googleapis.com/youtube/v3/"


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("YouTube timestamps must include a time zone")
    return parsed


class YouTubeError(RuntimeError):
    def __init__(self, endpoint, status, reason):
        super().__init__(f"YouTube {endpoint} returned HTTP {status} ({reason})")
        self.reason = reason


class YouTube:
    def __init__(self, api_key, cache):
        self.client = JsonClient(cache, "Camillo Bot research", headers={"X-Goog-Api-Key": api_key})

    def get(self, endpoint, params):
        try:
            return self.client.get(ROOT + endpoint + "?" + urlencode(params), max_age=86400)
        except HTTPError as error:
            known = {
                "accessNotConfigured", "commentsDisabled", "dailyLimitExceeded", "forbidden",
                "keyInvalid", "quotaExceeded", "rateLimitExceeded", "videoNotFound",
            }
            try:
                reason = json.loads(error.read(16384))["error"]["errors"][0]["reason"]
            except (KeyError, IndexError, TypeError, ValueError):
                reason = "request failed"
            raise YouTubeError(endpoint, error.code, reason if reason in known else "request failed") from None

    def videos(self, query, start, end, pages):
        params = {
            "part": "snippet", "type": "video", "q": query, "order": "date", "maxResults": 50,
            "publishedAfter": start.isoformat(), "publishedBefore": end.isoformat(), "relevanceLanguage": "en",
        }
        rows = []
        for _ in range(pages):
            page = self.get("search", params)
            for item in page["items"]:
                snippet = item["snippet"]
                rows.append({
                    "video_id": item["id"]["videoId"], "channel_id": snippet["channelId"],
                    "published_at": snippet["publishedAt"], "title": snippet["title"],
                })
            if "nextPageToken" not in page:
                return rows, False
            params["pageToken"] = page["nextPageToken"]
        return rows, True

    def comments(self, case_id, video_id, start, end, pages):
        params = {"part": "snippet", "videoId": video_id, "order": "time", "maxResults": 100,
                  "textFormat": "plainText"}
        rows, seen = [], set()
        oldest, ordered = None, True
        for page_number in range(1, pages + 1):
            try:
                page = self.get("commentThreads", params)
            except YouTubeError as error:
                if error.reason in {"commentsDisabled", "videoNotFound"}:
                    return rows, error.reason, page_number
                raise
            dates = []
            for item in page["items"]:
                comment = item["snippet"]["topLevelComment"]
                snippet = comment["snippet"]
                published = timestamp(snippet["publishedAt"])
                dates.append(published)
                if not start <= published < end or comment["id"] in seen:
                    continue
                seen.add(comment["id"])
                author = snippet.get("authorChannelId", {}).get("value")
                rows.append({
                    "case_id": case_id, "video_id": video_id, "comment_id": comment["id"],
                    "author_key": hashlib.sha256(f"{case_id}:{author}".encode()).hexdigest()[:24] if author else "",
                    "published_at": snippet["publishedAt"], "updated_at": snippet["updatedAt"],
                    "text": snippet.get("textOriginal") or snippet.get("textDisplay", ""),
                })
            if dates:
                if oldest is not None and max(dates) > oldest:
                    ordered = False
                oldest = min(dates)
            if "nextPageToken" not in page or (ordered and oldest is not None and oldest < start):
                return rows, "complete", page_number
            params["pageToken"] = page["nextPageToken"]
        return rows, "page_cap", pages
