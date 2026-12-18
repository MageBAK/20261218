import json
import re
from collections import Counter
from statistics import median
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

def ratio(a, b, scale=1):
    return round(float(a) / float(b) * scale, 4) if a is not None and b is not None and float(b) > 0 else None

def enrich(v, now, previous):
    age = (now - datetime.fromisoformat(v["published"].replace("Z", "+00:00"))).total_seconds() / 3600
    v["age_hours"] = round(age, 4)
    v["views_per_hour"] = ratio(v["views"], age)
    v["like_rate"] = ratio(v["likes"], v["views"], 100)
    v["comment_rate"] = ratio(v["comments"], v["views"], 100)
    v["engagement_rate"] = ratio(int(v["likes"]) + int(v["comments"]), v["views"], 100) if v["likes"] is not None and v["comments"] is not None else None
    v["title_characters"] = len(v["title"])
    v["title_words"] = len(v["title"].split())
    v["hashtags"] = sorted(set(re.findall(r"#\w+", v["title"] + " " + v["description"])))
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v["duration"] or "")
    v["duration_seconds"] = sum(int(n or 0)*factor for n, factor in zip(m.groups(), (86400,3600,60,1))) if m else None
    old = previous.get(v["video_id"], {})
    v["view_change"] = int(v["views"]) - int(old["views"]) if v["views"] is not None and old.get("views") is not None else None
    v["view_change_per_hour"] = ratio(v["view_change"], (now-datetime.fromisoformat(old["collected_at"])).total_seconds()/3600) if old.get("collected_at") else None

def compare(videos):
    result = {"sample_size": len(videos)}
    for key in ("views", "views_per_hour", "like_rate", "comment_rate", "duration_seconds"):
        values = [float(v[key]) for v in videos if v.get(key) is not None]
        result[key+"_median"] = median(values) if values else None
    result["top_two_view_gap"] = int(videos[0]["views"]) - int(videos[1]["views"]) if len(videos)>1 and all(v.get("views") is not None for v in videos[:2]) else None
    result["common_tags"] = Counter(t.casefold() for v in videos for t in set(v["tags"])).most_common(10)
    result["common_title_words"] = Counter(w for v in videos for w in set(re.findall(r"\b\w+\b", v["title"].casefold()))).most_common(10)
    return result

def download_thumbnail(v):
    images = v["thumbnails"]
    image = next((images[k] for k in ("maxres","standard","high","medium","default") if k in images), {})
    v["thumbnail_url"] = image.get("url")
    v["thumbnail_downloaded"] = False
    if not v["thumbnail_url"]:
        return
    try:
        with urlopen(v["thumbnail_url"], timeout=15) as response:
            data = response.read(5*1024*1024+1)
        if len(data)>5*1024*1024:
            return
        folder = Path("thumbnails")
        folder.mkdir(exist_ok=True)
        (folder / (v["video_id"]+".jpg")).write_bytes(data)
        v["thumbnail_downloaded"] = True
    except (HTTPError, URLError, TimeoutError, OSError):
        print("[Thumbnail] Download unavailable", flush=True)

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
    previous = {v.get("video_id"): v for v in json.loads(output.read_text()) if v.get("video_id")} if output.exists() else {}
    for offset in range(len(IDS) - start if remaining else len(IDS)):
        index = (start + offset) % len(IDS)
        category = IDS[index]
        params = dict(part="snippet,statistics,contentDetails,topicDetails,paidProductPlacementDetails", chart="mostPopular", regionCode="US",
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
        for rank, item in enumerate(data["items"], 1):
            snippet = item["snippet"]
            published = datetime.fromisoformat(snippet["publishedAt"].replace("Z", "+00:00"))
            if cutoff <= published <= now and snippet.get("categoryId") == str(category):
                titles.append({
                    "title": snippet["title"],
                    "channel": snippet.get("channelTitle"),
                    "description": snippet.get("description", ""),
                    "video_id": item.get("id"),
                    "channel_id": snippet.get("channelId"),
                    "thumbnails": snippet.get("thumbnails", {}),
                    "language": snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage"),
                    "topics": item.get("topicDetails", {}).get("topicCategories", []),
                    "duration": item.get("contentDetails", {}).get("duration"),
                    "caption": item.get("contentDetails", {}).get("caption"),
                    "definition": item.get("contentDetails", {}).get("definition"),
                    "paid_promotion": item.get("paidProductPlacementDetails", {}).get("hasPaidProductPlacement"),
                    "live_status": snippet.get("liveBroadcastContent"),
                    "chart_rank": rank,
                    "collected_at": now.isoformat(),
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
        for video in titles:
            enrich(video, now, previous)
        eligible_count = len(titles)
        if titles:
            titles[0]["category_comparison"] = compare(titles)
            download_thumbnail(titles[0])
        titles = titles[:1]
        print(f"[Collect] {category} ({categories.get(str(category), 'Unknown')}): {len(data['items'])} fetched / Last 24 hours and actual category match: {eligible_count} eligible / Selected: {len(titles)}")
        if titles and os.environ.get("ANALYZE_INLINE") == "1":
            print(f"[Category] {category} ({categories.get(str(category), 'Unknown')}) | {len(titles)} titles", flush=True)
            with tempfile.TemporaryDirectory() as directory:
                batch_path = Path(directory) / "titles.json"
                batch_path.write_text(json.dumps(titles, ensure_ascii=False), encoding="utf-8")
                subprocess.run([sys.executable, "-u", "summarize.py", str(batch_path)], check=True)
            print(f"[Category] {category} curiosity extraction complete", flush=True)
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
