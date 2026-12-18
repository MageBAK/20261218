import json
import os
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
    print(f"[수집] 미국 인기 차트 | 최근 24시간 | 최대 50개 | 시작 ID {IDS[start]}")
    categories = {}
    try:
        params = dict(part="snippet", regionCode="US", key=key)
        with urlopen("https://www.googleapis.com/youtube/v3/videoCategories?" + urlencode(params), timeout=30) as response:
            categories = {item["id"]: item["snippet"]["title"] for item in json.load(response)["items"]}
    except (HTTPError, URLError, TimeoutError):
        print("::warning::Category names unavailable; retaining category IDs")
    for offset in range(len(IDS)):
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
                print(f"[건너뜀] {category} ({categories.get(str(category), 'Unknown')}): 인기 차트 미지원")
                continue
            raise SystemExit(f"Category {category}: API error HTTP {exc.code}; reasons={sorted(reasons)}") from None
        except (URLError, TimeoutError):
            raise SystemExit("API connection failed") from None
        titles = []
        for item in data["items"]:
            snippet = item["snippet"]
            published = datetime.fromisoformat(snippet["publishedAt"].replace("Z", "+00:00"))
            if cutoff <= published <= now:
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
        print(f"[수집] {category} ({categories.get(str(category), 'Unknown')}): {len(data['items'])}개 조회 / 최근 24시간 {len(titles)}개")
        if titles:
            output.write_text(json.dumps(titles, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state.write_text(json.dumps({"next_id": IDS[(index + 1) % len(IDS)]}, indent=2) + "\n")
            print(f"[순회] 다음 실행 ID: {IDS[(index + 1) % len(IDS)]} (저장 단계에서 확정)")
            if os.environ.get("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"], "a") as handle:
                    handle.write("found=true\n")
            return
    print("[종료] 15개 카테고리 모두 결과 없음. 기존 파일 유지.")

if __name__ == "__main__":
    main()
