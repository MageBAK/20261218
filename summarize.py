import json
import base64
import re
from pathlib import Path
from urllib.request import Request, urlopen

import sys
import subprocess
import tempfile

if len(sys.argv) == 1:
    all_titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
    categories = {}
    for item in all_titles:
        categories.setdefault(item["requested_category"], []).append(item)
    with tempfile.TemporaryDirectory() as directory:
        for category, items in categories.items():
            name = items[0].get("requested_category_name") or "Unknown"
            print(f"[Category] {category} ({name}) | {len(items)} titles", flush=True)
            path = Path(directory) / "titles.json"
            path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, __file__, str(path)], check=True)
    raise SystemExit(0)

titles = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Identify the specific reason to watch from the title, description and thumbnail.

Follow these steps in order:

1. Understand: Interpret words in context. Preserve the main subject, central event and their relationship. Ignore promotions and unrelated information.

2. Filter: Use the title as primary context and relevant description or clearly visible thumbnail facts to identify or clarify the event. Ignore uncertain or irrelevant details.

3. Identify: Find the specific appeal supported by the evidence, such as novelty, contrast, tension, usefulness or curiosity. If no specific appeal is supported, output Unknown.

4. Verify: Never invent unseen events, actions, outcomes, materials, methods, emotions or intentions. Preserve the original facts, degree and certainty.

5. Output: Output only one short English phrase expressing the supported appeal in your own words, or exactly Unknown. Do not repeat the title or describe the image."""

def generate(system, user, temperature=0.15, repeat_penalty=1.08, max_tokens=4096):
    payload = {
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": temperature,
        "repeat_penalty": repeat_penalty,
        "max_tokens": max_tokens,
        "stream": False
    }
    request = Request("http://127.0.0.1:8080/v1/chat/completions",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=300) as response:
        result = json.load(response)
    choice = result["choices"][0]
    output = (choice["message"]["content"] or "").strip()
    reason = choice.get("finish_reason")
    usage = result.get("usage", {})
    print(f"[AI] Finish reason: {reason} | Input tokens: {usage.get('prompt_tokens', '?')} | Output tokens: {usage.get('completion_tokens', '?')} | Total tokens: {usage.get('total_tokens', '?')} | Output characters: {len(output)}", flush=True)
    if not output:
        print("[AI] No curiosity analysis returned", flush=True)
    if reason == "length":
        print("::warning::Model output truncated; partial analysis follows", flush=True)
    return output

def log_group(name, content):
    # Disable workflow command parsing while printing untrusted text.
    import uuid
    token = uuid.uuid4().hex
    print("::group::" + name, flush=True)
    print("::stop-commands::" + token, flush=True)
    print(content, flush=True)
    print("::" + token + "::", flush=True)
    print("::endgroup::", flush=True)

print(f"[AI] {len(titles)} videos | One video per call", flush=True)
for number, item in enumerate(titles, 1):
    metadata = {key: item.get(key) for key in ("title", "description")}
    description = metadata["description"] or ""
    title = (metadata["title"] or "").strip().casefold()
    lines = [line.strip() for line in description.splitlines()]
    metadata["description"] = "\n".join(line for line in lines if line and line.casefold() != title and not re.search(r"https?://", line, re.I) and not all(word.startswith("#") for word in line.split()))[:1600]
    raw = "Title: " + (metadata["title"] or "") + "\nDescription: " + metadata["description"]
    log_group(f"Video input {number}", raw)
    image_path = Path("thumbnails") / (str(item.get("video_id", "")) + ".jpg")
    content = [{"type": "text", "text": "<video_data>\n" + raw + "\n</video_data>\n\n<task>What specific thing would the viewer want to discover?</task>"}]
    if item.get("thumbnail_downloaded") and image_path.is_file():
        image = base64.b64encode(image_path.read_bytes()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}})
        print("[AI] Thumbnail attached", flush=True)
    else:
        print("::warning::Thumbnail unavailable; text-only analysis", flush=True)
    result = generate(SYSTEM, content, max_tokens=512)
    log_group(f"Curiosity analysis {number}", result)
    with Path("summary.txt").open("a", encoding="utf-8") as handle:
        handle.write(f"{item.get('video_id')}: {result}\n")
