"""Weekly YouTube video and commenter counts compared with the daily Trends replay.

Rules: research/youtube-volume-2026-12-14.md
"""

import argparse
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from html import unescape
from pathlib import Path
from statistics import mean

from backtest.report import write_csv
from collectors.youtube import YouTube, YouTubeError
from signals.youtube import normalize, term_in

CASES = (
    {"id": "barbie", "name": "Barbie", "ticker": "MAT", "entry": date(2023, 7, 25), "query": "Barbie",
     "terms": ["barbie"], "trends_ratio": 6.26, "trends_signal": True, "excess_pp": 0.98},
    {"id": "iphone-16", "name": "iPhone 16", "ticker": "AAPL", "entry": date(2024, 10, 30), "query": "iPhone 16",
     "terms": ["iphone 16"], "trends_ratio": 0.73, "trends_signal": False, "excess_pp": -1.58},
    {"id": "vomero-18", "name": "Nike Vomero 18", "ticker": "NKE", "entry": date(2025, 3, 19),
     "query": "Nike Vomero 18", "terms": ["vomero"], "trends_ratio": 1.15, "trends_signal": False,
     "excess_pp": -6.66},
    {"id": "gta-6", "name": "GTA 6", "ticker": "TTWO", "entry": date(2026, 11, 6), "query": "GTA 6",
     "terms": ["gta 6", "gta vi", "grand theft auto vi"], "trends_ratio": 2.07, "trends_signal": True,
     "excess_pp": 2.56},
)
WEEKS = 5
LIFT = 2.0
MIN_COMMENTER_BASELINE = 5
VIDEOS_PER_WEEK = 10
COMMENT_PAGES = 15


def week_bounds(entry):
    """Five 7-day weeks of completed UTC days ending the day before entry."""
    end = datetime.combine(entry, time.min, tzinfo=timezone.utc)
    return [(end - timedelta(days=7 * (WEEKS - index)), end - timedelta(days=7 * (WEEKS - index - 1)))
            for index in range(WEEKS)]


def names(text, terms):
    text = normalize(unescape(text or ""))
    return any(term_in(text, term) for term in terms)


def lift(values, minimum=0):
    baseline = mean(values[:-1])
    if baseline <= 0 or baseline < minimum:
        return baseline, None, "insufficient_baseline"
    ratio = values[-1] / baseline
    return baseline, ratio, "signal" if ratio >= LIFT else "no_signal"


def search_week(api, query, start, end):
    page = api.get("search", {
        "part": "snippet", "type": "video", "q": query, "order": "viewCount", "maxResults": 50,
        "publishedAfter": start.isoformat().replace("+00:00", "Z"),
        "publishedBefore": end.isoformat().replace("+00:00", "Z"), "relevanceLanguage": "en",
    })
    videos = [{
        "video_id": item["id"]["videoId"], "channel_id": item["snippet"]["channelId"],
        "published_at": item["snippet"]["publishedAt"], "title": item["snippet"]["title"],
        "description": item["snippet"].get("description", ""),
    } for item in page.get("items", []) if item.get("id", {}).get("videoId")]
    return page.get("pageInfo", {}).get("totalResults"), videos


def collect(api, output):
    weekly, videos_out, comments_out = [], [], []
    stopped = ""
    for case in CASES:
        for index, (start, end) in enumerate(week_bounds(case["entry"])):
            row = {"case_id": case["id"], "week": index + 1, "start": start.date().isoformat(),
                   "end_exclusive": end.date().isoformat(), "phase": "recent" if index == WEEKS - 1 else "baseline"}
            if stopped:
                weekly.append({**row, "status": stopped})
                continue
            try:
                total, videos = search_week(api, case["query"], start, end)
            except YouTubeError as error:
                stopped = str(error)
                weekly.append({**row, "status": stopped})
                continue
            matching = [video for video in videos if names(video["title"] + " " + video["description"], case["terms"])]
            panel = matching[:VIDEOS_PER_WEEK]
            authors, coverage = set(), []
            for video in panel:
                videos_out.append({**row, **video})
                try:
                    comments, status, pages = api.comments(case["id"], video["video_id"], start, end, COMMENT_PAGES)
                except YouTubeError as error:
                    if error.reason in {"quotaExceeded", "dailyLimitExceeded", "keyInvalid", "accessNotConfigured"}:
                        stopped = str(error)
                    comments, status, pages = [], str(error), 0
                coverage.append(status)
                for comment in comments:
                    mentions = names(comment["text"], case["terms"])
                    comments_out.append({**comment, "week": index + 1, "names_product": mentions})
                    if mentions and comment["author_key"]:
                        authors.add(comment["author_key"])
            weekly.append({
                **row, "status": "complete", "total_results": total, "returned": len(videos),
                "returned_naming_product": len(matching), "panel_videos": len(panel),
                "panel_complete": sum(status == "complete" for status in coverage),
                "panel_page_cap": sum(status == "page_cap" for status in coverage),
                "naming_commenters": len(authors),
            })
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("weekly", weekly), ("videos", videos_out), ("comments", comments_out)):
        with (output / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
            for item in rows:
                stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    return weekly


def verdict_line(case, measure, status):
    if status == "insufficient_baseline":
        return "insufficient data"
    agrees = (status == "signal") == case["trends_signal"]
    return "agrees" if agrees else "disagrees"


def score(weekly, output):
    rows, lines = [], [
        "# YouTube volume tests against Google Trends", "",
        "Rules were fixed before collection: research/youtube-volume-2026-12-14.md. "
        "Recent = the 7 days before entry; baseline = mean of the 4 weeks before that.", "",
        "| Case | Trends | New videos (recent / baseline mean) | Ratio | Result | Naming commenters (recent / baseline mean) | Ratio | Result |",
        "|---|---|---:|---:|---|---:|---:|---|",
    ]
    agreement = {"videos": [], "commenters": []}
    for case in CASES:
        weeks = sorted((row for row in weekly if row["case_id"] == case["id"]), key=lambda row: row["week"])
        complete = len(weeks) == WEEKS and all(row["status"] == "complete" for row in weeks)
        result = {"case_id": case["id"], "trends_ratio": case["trends_ratio"],
                  "trends_signal": case["trends_signal"], "excess_pp": case["excess_pp"]}
        if not complete:
            reason = next((row["status"] for row in weeks if row["status"] != "complete"), "missing weeks")
            lines.append(f"| {case['name']} | {case['trends_ratio']:.2f}× | — | — | not collected ({reason}) | — | — | — |")
            rows.append({**result, "videos_status": "not_collected", "commenters_status": "not_collected"})
            agreement["videos"].append("missing")
            agreement["commenters"].append("missing")
            continue
        videos = [row["total_results"] or 0 for row in weeks]
        commenters = [row["naming_commenters"] for row in weeks]
        video_base, video_ratio, video_status = lift(videos)
        comment_base, comment_ratio, comment_status = lift(commenters, MIN_COMMENTER_BASELINE)
        video_call = verdict_line(case, "videos", video_status)
        comment_call = verdict_line(case, "commenters", comment_status)
        agreement["videos"].append(video_call)
        agreement["commenters"].append(comment_call)
        fmt = lambda ratio: "—" if ratio is None else f"{ratio:.2f}×"
        lines.append(
            f"| {case['name']} | {case['trends_ratio']:.2f}× ({'signal' if case['trends_signal'] else 'no signal'}) | "
            f"{videos[-1]:,} / {video_base:,.0f} | {fmt(video_ratio)} | {video_status.replace('_', ' ')}, {video_call} | "
            f"{commenters[-1]:,} / {comment_base:,.1f} | {fmt(comment_ratio)} | {comment_status.replace('_', ' ')}, {comment_call} |"
        )
        rows.append({**result, "weekly_videos": videos, "videos_ratio": video_ratio, "videos_status": video_status,
                     "weekly_commenters": commenters, "commenters_ratio": comment_ratio,
                     "commenters_status": comment_status})
    lines += ["", "## Week-by-week inputs", "",
              "| Case | Week | Dates | Search total | Returned / naming product | Panel videos (complete, page cap) | Naming commenters |",
              "|---|---:|---|---:|---:|---:|---:|"]
    for row in weekly:
        if row["status"] != "complete":
            lines.append(f"| {row['case_id']} | {row['week']} | {row['start']} to {row['end_exclusive']} | {row['status']} | | | |")
            continue
        lines.append(
            f"| {row['case_id']} | {row['week']} | {row['start']} to {row['end_exclusive']} | {row['total_results']:,} | "
            f"{row['returned']} / {row['returned_naming_product']} | {row['panel_videos']} ({row['panel_complete']}, "
            f"{row['panel_page_cap']}) | {row['naming_commenters']:,} |")
    keep = [name for name, calls in agreement.items() if calls and all(call == "agrees" for call in calls)]
    dead = all(any(call == "disagrees" for call in calls) for calls in agreement.values())
    if keep:
        conclusion = f"Agrees with Trends on all four cases: {', '.join(keep)}. Worth keeping as an automatable source."
    elif dead:
        conclusion = "Both measures disagree with Trends on at least one case. Pre-registered call: dead end."
    else:
        conclusion = "Neither measure agrees on all four cases, and missing or thin data blocks the dead-end call."
    lines += ["", f"**Conclusion:** {conclusion}", ""]
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    write_csv(output / "case_results.csv", (
        "case_id", "trends_ratio", "trends_signal", "excess_pp", "weekly_videos", "videos_ratio", "videos_status",
        "weekly_commenters", "commenters_ratio", "commenters_status",
    ), [[row.get(field, "") for field in (
        "case_id", "trends_ratio", "trends_signal", "excess_pp", "weekly_videos", "videos_ratio", "videos_status",
        "weekly_commenters", "commenters_ratio", "commenters_status")] for row in rows])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/backtest/youtube-volume"))
    parser.add_argument("--replay", type=Path, help="Directory with a saved weekly.jsonl")
    parser.add_argument("--cache", type=Path, default=Path(".cache/youtube"))
    args = parser.parse_args()
    if args.replay:
        weekly = [json.loads(line) for line in (args.replay / "weekly.jsonl").read_text(encoding="utf-8").splitlines()]
    else:
        key = os.environ.get("YOUTUBE_API_KEY", "").strip()
        if not key:
            parser.exit(1, "YOUTUBE_API_KEY is missing.\n")
        weekly = collect(YouTube(key, args.cache), args.output)
    args.output.mkdir(parents=True, exist_ok=True)
    print(score(weekly, args.output))


if __name__ == "__main__":
    main()
