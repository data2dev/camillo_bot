import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from backtest.youtube import case_weeks, deadline_of, save_rows, select_videos
from collectors.youtube import YouTube
from signals.youtube import cues, windows


UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]
SETTINGS = {
    "baseline_weeks": 1, "review_weeks": 2, "persistence_weeks": 2,
    "min_complete_channels": 2, "min_baseline_author_weeks": 4,
    "min_baseline_demand_author_weeks": 1, "min_weekly_authors": 4,
    "min_weekly_demand_authors": 2, "min_weekly_demand_channels": 2, "min_lift": 2.0,
}


def panel(case_id, start):
    return [
        {"case_id": case_id, "video_id": name, "channel_id": name,
         "published_at": (start - timedelta(days=10)).isoformat(), "title": "Barbie movie"}
        for name in ("a", "b")
    ]


class YouTubeBacktestTest(unittest.TestCase):
    def test_video_panel_uses_only_published_videos_and_distinct_channels(self):
        end = datetime(2023, 7, 1, tzinfo=UTC)
        base = {"title": "BARBIE trailer", "channel_id": "a"}
        search = [
            {**base, "video_id": "later", "published_at": "2023-07-01T00:00:00Z"},
            {**base, "video_id": "new", "published_at": "2023-06-18T00:00:00Z"},
            {**base, "video_id": "old", "published_at": "2023-06-17T00:00:00Z"},
            {**base, "video_id": "other", "channel_id": "b", "published_at": "2023-06-16T00:00:00Z"},
            {**base, "video_id": "wrong", "channel_id": "c", "published_at": "2023-06-16T00:00:00Z",
             "title": "New Barbiery trailer"},
        ]
        selected = select_videos(search, {"id": "barbie", "video_terms": ["barbie"]},
                                 end - timedelta(days=60), end, 5)
        self.assertEqual([row["video_id"] for row in selected], ["new", "other"])

    def test_language_cues_check_context_and_explicit_negation(self):
        self.assertEqual(cues("I BOUGHT Barbie tickets!", ["barbie"]), {"purchase", "event"})
        self.assertEqual(cues("Barbie sold out.", ["barbie"]), {"scarcity"})
        self.assertEqual(cues("The Barbie trailer is funny. I bought socks.", ["barbie"]), set())
        self.assertEqual(cues("I won't buy Barbie after seeing the lineup.", ["barbie"]), {"bearish"})

    def test_comments_pagination_keeps_only_cutoff_window(self):
        before = datetime(2023, 7, 1, tzinfo=UTC)
        after = datetime(2023, 7, 8, tzinfo=UTC)

        def item(comment_id, day):
            time = datetime(2023, 7, day, tzinfo=UTC).isoformat()
            return {"snippet": {"topLevelComment": {"id": comment_id, "snippet": {
                "publishedAt": time, "updatedAt": time, "textOriginal": "Barbie",
                "authorChannelId": {"value": "public-author"},
            }}}}

        api = YouTube("unused", Path("."))
        api.get = Mock(side_effect=[
            {"items": [item("cutoff", 8), item("inside", 7)], "nextPageToken": "older"},
            {"items": [item("inside", 7), item("inside_2", 1)]},
        ])
        rows, status, pages = api.comments("barbie", "a", before, after, 2)
        self.assertEqual((status, pages), ("complete", 2))
        self.assertEqual([row["comment_id"] for row in rows], ["inside", "inside_2"])
        self.assertNotEqual(rows[0]["author_key"], "public-author")

    def test_cli_replay_reports_demand_and_materiality_from_the_same_pattern(self):
        cases = [{"id": case_id, "name": case_id, "expected": expected, "deadline": "2023-07-21",
                  "comment_terms": ["barbie"], "issuer_link": link}
                 for case_id, expected, link in (("barbie", "alert", "candidate"),
                                                 ("generic", "reject", "generic_product"))]
        starts = windows(deadline_of(cases[0]), SETTINGS)
        data = dict(videos=[], comments=[], coverage=[], discovery=[])
        for case in cases:
            case_id = case["id"]
            data["videos"].extend(panel(case_id, starts[0]))
            data["discovery"].append(
                dict(case_id=case_id, status="complete", videos=2, search_page_cap=False))
            data["coverage"].extend(
                dict(case_id=case_id, video_id=name, status="complete") for name in ("a", "b"))
            for number, start in enumerate(starts):
                for index in range(4):
                    day = (start + timedelta(days=1)).isoformat()
                    data["comments"].append({
                        "case_id": case_id, "video_id": "a" if index % 2 == 0 else "b",
                        "comment_id": f"{number}-{index}", "author_key": str(index),
                        "published_at": day, "updated_at": day,
                        "text": f"I bought Barbie tickets for group {index}."
                        if index < (1 if number == 0 else 3) else f"I saw the poster with group {index}.",
                    })
        last = data["comments"][10]
        edited = (deadline_of(cases[0]) + timedelta(days=1)).isoformat()
        data["comments"].append({**last, "comment_id": "edited", "updated_at": edited})
        data["comments"].append({
            **last, "comment_id": "deadline", "published_at": deadline_of(cases[0]).isoformat(),
            "updated_at": deadline_of(cases[0]).isoformat(),
        })
        _, _, _, _, exclusions = case_weeks(cases[0], starts, data)
        self.assertEqual((exclusions["edited"], exclusions["out_of_window"]), (1, 1))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            output = Path(directory) / "output"
            source.mkdir()
            (source / "protocol.json").write_text(json.dumps({"cases": cases, "settings": SETTINGS}))
            for name, rows in data.items():
                save_rows(source, name, rows)
            result = subprocess.run(
                [sys.executable, "-m", "backtest.youtube", "--replay", str(source), "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with (output / "case_results.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([row["result"] for row in rows], ["demand_alert", "materiality_reject"])
            self.assertEqual(rows[0]["trigger_utc"], "2023-07-21")
