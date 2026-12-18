import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

IDS = [1, 2, 10, 15, 17, 19, 20, 22, 23, 24, 25, 26, 27, 28, 29]

def main():
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        raise SystemExit("Missing YOUTUBE_API_KEY")
    state = Path("state.json")
    output = Path("titles.json")
    next_id = json.loads(state.read_text())["next_id"] if state.exists() else IDS[0]
    start = next((i for i, category in enumerate(IDS) if category >= next_id), 0)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    print(f"[Collect] US popular chart | Last 24 hours | Top 1 eligible video per category | Fetch up to 50 | Start ID {IDS[start]}")
    categories = {}
    try:
        params = dict(part="snippet", regionCode="US", key=key)
        with urlopen("https://www.googleapis.com/youtube/v3/videoCategories?" + urlencode(params), timeout=30) as response:
            categories = {item["id"]: item["snippet"]["title"] for item in json.load(response)["items"]}
    except (HTTPError, URLError, TimeoutError):
        print("::warning::Category names unavailable; retaining category IDs")
    mode = os.environ.get("ROTATION_MODE", "full")
    remaining = mode in ("full", "remaining")
    if mode == "full":
        start = 0
        print("[Rotation] Full cycle from category 1 through 29", flush=True)
    collected = []
    for offset in range(len(IDS) - start if remaining else len(IDS)):
        index = (start + offset) % len(IDS)
        category = IDS[index]
        params = dict(part="snippet,statistics", chart="mostPopular", regionCode="US",
                      videoCategoryId=category, maxResults=50, key=key)
        try:
            with urlopen("https://www.googleapis.com/youtube/v3/videos?" + urlencode(params), timeout=30) as response:
                data = json.load(response)
        except HTTPError as exc:
            error = json.load(exc)
            reasons = {e.get("reason") for e in error.get("error", {}).get("errors", [])}
            if (exc.code == 404 and reasons.intersection({"videoChartNotFound", "notFound"})) or (exc.code == 400 and reasons.intersection({"invalidVideoCategoryId", "videoChartNotFound"})):
                print(f"[Skip] {category} ({categories.get(str(category), 'Unknown')}): Popular chart unavailable")
                continue
            raise SystemExit(f"Category {category}: API error HTTP {exc.code}; reasons={sorted(reasons)}") from None
        except (URLError, TimeoutError):
            raise SystemExit("API connection failed") from None
        titles = []
        for item in data["items"]:
            snippet = item["snippet"]
            published = datetime.fromisoformat(snippet["publishedAt"].replace("Z", "+00:00"))
            if cutoff <= published <= now and snippet.get("categoryId") == str(category):
                titles.append({
                    "title": snippet["title"],
                    "channel": snippet.get("channelTitle"),
                    "description": "".join(snippet.get("description", "").splitlines(keepends=True)[:2])[:400],
                    "views": item.get("statistics", {}).get("viewCount"),
                    "published": snippet["publishedAt"],
                    "category": snippet.get("categoryId"),
                    "category_name": categories.get(snippet.get("categoryId")),
                    "requested_category": category,
                    "requested_category_name": categories.get(str(category)),
                    "tags": snippet.get("tags", []),
                    "likes": item.get("statistics", {}).get("likeCount"),
                    "comments": item.get("statistics", {}).get("commentCount")
                })
        eligible_count = len(titles)
        titles = titles[:1]
        print(f"[Collect] {category} ({categories.get(str(category), 'Unknown')}): {len(data['items'])} fetched / Last 24 hours and actual category match: {eligible_count} eligible / Selected: {len(titles)}")
        if titles and os.environ.get("ANALYZE_INLINE") == "1":
            print(f"[Category] {category} ({categories.get(str(category), 'Unknown')}) | {len(titles)} titles", flush=True)
            with tempfile.TemporaryDirectory() as directory:
                batch_path = Path(directory) / "titles.json"
                batch_path.write_text(json.dumps(titles, ensure_ascii=False), encoding="utf-8")
                subprocess.run([sys.executable, "-u", "summarize.py", str(batch_path)], check=True)
            print(f"[Category] {category} keyword extraction complete", flush=True)
        if remaining:
            collected.extend(titles)
            continue
        if titles:
            output.write_text(json.dumps(titles, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state.write_text(json.dumps({"next_id": IDS[(index + 1) % len(IDS)]}, indent=2) + "\n")
            print(f"[Rotation] Next run ID: {IDS[(index + 1) % len(IDS)]} (pending save)")
            if os.environ.get("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as handle:
                    handle.write("found=true\n")
            return
    if remaining:
        state.write_text(json.dumps({"next_id": IDS[0]}, indent=2) + "\n")
        if collected:
            output.write_text(json.dumps(collected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if os.environ.get("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as handle:
                    handle.write("found=true\n")
        print(f"[Rotation] Remaining categories complete | {len(collected)} videos | Next run ID: {IDS[0]}")
        return
    print(f"[Done] No results across all {len(IDS)} categories. Previous files retained.")

if __name__ == "__main__":
    main()
