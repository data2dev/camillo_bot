"""Collect a frozen YouTube panel and replay historical demand alerts."""

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from html import unescape
from pathlib import Path

from backtest.report import write_csv
from collectors.youtube import YouTube, YouTubeError, timestamp
from signals.youtube import Week, cues, evaluate, normalize, term_in, windows
from utils.config import load_section

FILES = ("videos", "comments", "coverage", "discovery")
AUTH_OR_QUOTA = {"accessNotConfigured", "dailyLimitExceeded", "keyInvalid", "quotaExceeded", "rateLimitExceeded"}


def select_videos(rows, case, start, end, limit):
    selected, channels = [], set()
    for row in sorted(rows, key=lambda item: (timestamp(item["published_at"]), item["video_id"]), reverse=True):
        if not start <= timestamp(row["published_at"]) < end or row["channel_id"] in channels:
            continue
        title = normalize(unescape(row["title"]))
        if all(term_in(title, term) for term in case["video_terms"]):
            selected.append({**row, "case_id": case["id"]})
            channels.add(row["channel_id"])
        if len(selected) == limit:
            break
    return selected


def deadline_of(case):
    return datetime.combine(datetime.fromisoformat(case["deadline"]).date(), time.min, tzinfo=timezone.utc)


def save_rows(output, name, rows):
    with (output / f"{name}.jsonl").open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def collect(api, protocol, output):
    settings = protocol["settings"]
    data = {name: [] for name in FILES}
    schedule = {}
    provider_issue = ""
    for case in protocol["cases"]:
        case_id = case["id"]
        cutoff = deadline_of(case)
        start = windows(cutoff, settings)[0]
        schedule[case_id] = start, cutoff
        outcome = {"case_id": case_id, "videos": 0, "search_page_cap": False, "status": "complete"}
        if provider_issue:
            outcome["status"] = provider_issue
        else:
            lower = start - timedelta(days=settings["video_lookback_days"])
            try:
                hits, capped = api.videos(case["query"], lower, start, settings["search_pages"])
            except YouTubeError as error:
                outcome["status"] = str(error)
                if error.reason in AUTH_OR_QUOTA or error.reason == "request failed":
                    provider_issue = str(error)
            except OSError:
                provider_issue = outcome["status"] = "YouTube transport unavailable"
            else:
                videos = select_videos(hits, case, lower, start, settings["videos_per_case"])
                outcome.update(videos=len(videos), search_page_cap=capped)
                data["videos"].extend(videos)
        data["discovery"].append(outcome)

    # Keep this panel fixed before looking up any comments.
    save_rows(output, "videos", data["videos"])
    save_rows(output, "discovery", data["discovery"])

    blocked = ""
    for row in data["videos"]:
        key = {"case_id": row["case_id"], "video_id": row["video_id"]}
        start, cutoff = schedule[row["case_id"]]
        status, pages, comments = blocked, 0, []
        if not blocked:
            try:
                comments, status, pages = api.comments(
                    row["case_id"], row["video_id"], start, cutoff, settings["comment_pages_per_video"],
                )
            except YouTubeError as error:
                status = str(error)
                if error.reason in AUTH_OR_QUOTA or error.reason == "request failed":
                    blocked = status
            except OSError:
                blocked = status = "YouTube transport unavailable"
        data["comments"].extend(comments)
        data["coverage"].append({**key, "status": status, "pages": pages, "comments": len(comments)})
    for name in ("comments", "coverage"):
        save_rows(output, name, data[name])
    return data


def case_weeks(case, starts, data):
    case_id = case["id"]
    cutoff = deadline_of(case)
    complete = {row["video_id"] for row in data["coverage"]
                if row["case_id"] == case_id and row["status"] == "complete"}
    videos = {row["video_id"]: row for row in data["videos"] if row["case_id"] == case_id}
    eligible = {video_id: row for video_id, row in videos.items()
                if video_id in complete and timestamp(row["published_at"]) < starts[0]}
    weeks = [Week() for _ in starts]
    seen, texts, exclusions = set(), set(), Counter()
    comments = (row for row in data["comments"] if row["case_id"] == case_id and row["video_id"] in eligible)
    for row in sorted(comments, key=lambda item: (timestamp(item["published_at"]), item["comment_id"])):
        if row["comment_id"] in seen:
            continue
        seen.add(row["comment_id"])
        published = timestamp(row["published_at"])
        if not starts[0] <= published < cutoff or published < timestamp(eligible[row["video_id"]]["published_at"]):
            exclusions["out_of_window"] += 1
            continue
        if timestamp(row["updated_at"]) != published:
            exclusions["edited"] += 1
            continue
        author = row["author_key"]
        text = normalize(row["text"])
        if not author or not text:
            exclusions["unattributed_or_empty"] += 1
            continue
        number = (published - starts[0]).days // 7
        week = weeks[number]
        week.authors.add(author)
        if (number, text) in texts:
            exclusions["duplicate_text"] += 1
            continue
        labels = cues(row["text"], case["comment_terms"])
        texts.add((number, text))
        for label in labels:
            week.counts[label].add(author)
        if labels & {"purchase", "event"}:
            week.demand_channels.add(eligible[row["video_id"]]["channel_id"])
    return weeks, len(videos), len(eligible), len({row["channel_id"] for row in eligible.values()}), exclusions


def score(output, protocol, data):
    settings = protocol["settings"]
    summary, weekly, sample_sizes = [], [], []
    notes = [
        "# YouTube demand-signal backtest", "",
        "A fixed video panel was selected by upload date before the observation window. This replay "
        "scores English-language phrases in surviving top-level comments, using publication timestamps. "
        "The calendar weeks are anchored to each case deadline. Edited text and incomplete video histories "
        "are omitted from scoring. Buy intent and attendance plans drive the alert. Scarcity and bearish "
        "phrases are reported separately. Company links are study labels, with revenue materiality still unverified.", "",
        "| Case | Deadline (UTC) | Expected | Result | Demand trigger (UTC) | Complete / selected videos |",
        "|---|---|---|---|---|---:|",
    ]
    observed = 0
    for case in protocol["cases"]:
        starts = windows(deadline_of(case), settings)
        weeks, selected, completed, channels, exclusions = case_weeks(case, starts, data)
        status, alert, rate, qualified = evaluate(weeks, starts, settings, case["issuer_link"], channels)
        split = settings["baseline_weeks"]
        baseline_authors = sum(len(week.authors) for week in weeks[:split])
        baseline_demand = sum(len(week.demand) for week in weeks[:split])
        review_authors = sum(len(week.authors) for week in weeks[split:])
        review_demand = sum(len(week.demand) for week in weeks[split:])
        sample_sizes.append((case["name"], baseline_authors, baseline_demand, review_authors, review_demand))
        alert_date = alert.date().isoformat() if alert else ""
        if case["expected"] != "comparison" and not status.startswith("insufficient"):
            observed += 1
        notes.append(f"| {case['name']} | {case['deadline']} | {case['expected']} | "
                     f"{status.replace('_', ' ')} | {alert_date or '—'} | {completed}/{selected} |")
        summary.append((
            case["id"], case.get("ticker"), case["deadline"], case["expected"], case["issuer_link"],
            status, alert_date, selected, completed, channels, rate, exclusions["edited"],
            exclusions["duplicate_text"], exclusions["unattributed_or_empty"], exclusions["out_of_window"],
            baseline_authors, baseline_demand, review_authors, review_demand,
        ))
        for index, (week, start, over) in enumerate(zip(weeks, starts, qualified, strict=True)):
            weekly.append((
                case["id"], start.date(), (start + timedelta(weeks=1)).date(),
                "baseline" if index < settings["baseline_weeks"] else "review",
                len(week.authors), len(week.demand), len(week.demand_channels),
                *(len(week.counts[label]) for label in ("purchase", "scarcity", "event", "bearish")), over,
            ))

    write_csv(output / "case_results.csv", (
        "case_id", "ticker", "deadline_utc", "expected", "issuer_link", "result", "trigger_utc",
        "selected_videos", "complete_videos", "complete_channels", "baseline_demand_share",
        "edited_excluded", "duplicate_text_excluded", "unattributed_or_empty_excluded", "out_of_window_excluded",
        "baseline_author_weeks", "baseline_demand_author_weeks", "review_author_weeks", "review_demand_author_weeks",
    ), summary)
    write_csv(output / "weekly.csv", (
        "case_id", "week_start", "week_end_exclusive", "phase", "unique_authors", "demand_authors",
        "demand_channels", "purchase_authors", "scarcity_authors", "event_authors", "bearish_authors", "qualified",
    ), weekly)

    notes += [
        "", "## Evidence counts", "",
        "Each author counts once per week. The baseline requires at least "
        f"{settings['min_baseline_author_weeks']} author-weeks and "
        f"{settings['min_baseline_demand_author_weeks']} demand-author-weeks.", "",
        "| Case | Baseline author-weeks | Baseline demand | Review author-weeks | Review demand |",
        "|---|---:|---:|---:|---:|",
        *(f"| {name} | {base} | {base_demand} | {review} | {review_demand} |"
          for name, base, base_demand, review, review_demand in sample_sizes),
        "", "## Source coverage", "",
    ]
    by_case = defaultdict(Counter)
    for row in data["coverage"]:
        by_case[row["case_id"]][row["status"]] += 1
    for row in data["discovery"]:
        statuses = ", ".join(f"{status} {count}" for status, count in sorted(by_case[row["case_id"]].items()))
        page_note = ". Search reached its page limit" if row["search_page_cap"] else ""
        notes.append(f"- {row['case_id']}. Discovery {row['status']}{page_note}. "
                     f"Selected {row['videos']} videos. {statuses or 'No comment histories collected'}.")
    notes += ["", f"Evaluable target cases: {observed}. "
              "The replay has no share-price or portfolio outcome. The source population excludes deleted, hidden, "
              "and otherwise unavailable historical comments.", ""]
    (output / "report.md").write_text("\n".join(notes), encoding="utf-8")
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/backtest/youtube"))
    parser.add_argument("--replay", type=Path, help="Directory containing a saved YouTube study")
    parser.add_argument("--panel-size", type=int, choices=range(1, 21), help="Maximum videos per case during collection")
    parser.add_argument("--cache", type=Path, default=Path(".cache/youtube"))
    args = parser.parse_args()
    if args.replay and args.panel_size:
        parser.error("A replay uses the panel frozen in the saved study")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.replay:
        protocol = json.loads((args.replay / "protocol.json").read_text(encoding="utf-8"))
        data = {
            name: [json.loads(line) for line in (args.replay / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
            for name in FILES
        }
    else:
        key = os.environ.get("YOUTUBE_API_KEY", "").strip()
        if not key:
            parser.exit(1, "YOUTUBE_API_KEY is missing. Set the repository Actions secret for live collection.\n")
        cases = load_section(Path("config/backtest_cases.yaml"), "youtube")
        protocol = {
            "cases": [{**case, "deadline": str(case["deadline"])} for case in cases],
            "settings": load_section(Path("config/settings.yaml"), "youtube"),
        }
        if args.panel_size:
            protocol["settings"]["videos_per_case"] = args.panel_size
        (args.output / "protocol.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
        data = collect(YouTube(key, args.cache), protocol, args.output)
    return 0 if score(args.output, protocol, data) else 1


if __name__ == "__main__":
    raise SystemExit(main())
