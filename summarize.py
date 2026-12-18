import json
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

SYSTEM = """Task: For each numbered title in <raw_titles>, write one line starting with "- " and containing one full alphabetic word copied from the first 5 words of that title line. Skip titles without a suitable word.

Rules (apply silently, do not print):
- Output at most one keyword line per input title, with each bracket number used only once.
- Look inside the first 5 space-separated words of that title line, excluding the local number, and copy one full word with exact spelling and letter case (keep the whole word intact).
- Choose a concrete noun, proper name, game, product, brand, show or place.
- Start every line with "- " followed by that word from the same title line; keep each line independent from neighboring lines.
- Ignore hashtags, slash tokens, source credits and emojis.
- Weight tag is ONLY (w=1) for a common noun or (w=2) for a proper name, brand, game, product, show or place.
- End each line with its matching title number: [1], [2], or [3].
- Exclude terms promoting dangerous or age-restricted activities.
- Output only keyword lines.

Example input:
1. Weekend desk setup 🙏
2. Sherlock Stops The Rival | Sherlock S2.E1
3. Rider Films Bus Stop Near Mall demo/user1

Example output:
- desk (w=1) [1]
- Sherlock (w=2) [2]
- Rider (w=1) [3]
"""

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
        print("[AI] No keywords returned for this batch", flush=True)
    if reason == "length":
        print("::warning::Model output truncated; partial keywords follow", flush=True)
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

import re

category = str(titles[0].get("requested_category", ""))
batch_limit = 2 if category in ("20", "22") else 3
sizes = [batch_limit] * (len(titles) // batch_limit)
remainder = len(titles) % batch_limit
if batch_limit == 3 and remainder == 1 and sizes:
    sizes[-1:] = [2, 2]
elif remainder:
    sizes.append(remainder)
print(f"[AI] {len(titles)} titles | Batch sizes: {sizes} | Local numbering", flush=True)
groups = {}
start = 0
for size in sizes:
    batch = titles[start:start + size]
    raw = "<raw_titles>\n" + "\n".join(
        f"{i + 1}. {item['title']}" for i, item in enumerate(batch)
    ) + "\n</raw_titles>"
    log_group(f"Raw titles {start + 1}-{start + len(batch)}", raw)
    result = generate(SYSTEM, raw, max_tokens=512)
    log_group(f"Keywords {start + 1}-{start + len(batch)}", result)
    for line in result.splitlines():
        match = re.fullmatch(r"- (.+?) \(w=([12])\) \[(\d+)\]", line.strip())
        if not match:
            continue
        keyword, weight, number = match.groups()
        local = int(number)
        if not 1 <= local <= len(batch):
            continue
        number = start + local
        main_title = titles[number - 1]["title"].split("#", 1)[0]
        if not any(ch.isalpha() for ch in keyword) or re.match(r"^\d+\.", keyword):
            continue
        if not 1 <= len(keyword.split()) <= 2 or any(ch in keyword for ch in ":#[]()"):
            continue
        if not re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", main_title, re.IGNORECASE):
            continue
        group = groups.setdefault(number, [])
        if len(group) < 1 and not any(k.casefold() == keyword.casefold() for k, _ in group):
            group.append((keyword, int(weight)))

    start += size

print(f"[AI] Validated title coverage: {len(groups)}/{len(titles)}", flush=True)
validated = "\n".join(f"- {keyword} (w={weight}) [{number}]" for number, group in sorted(groups.items()) for keyword, weight in group)
log_group("Validated English keyword summary", validated or "No valid keywords")
