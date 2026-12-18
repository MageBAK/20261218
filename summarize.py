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

SYSTEM = """Turn line 1 inside <raw_titles> into one scroll-stopping English title using these 3 silent steps. Do not print the steps.

Step 1 (strip noise): Ignore emojis, hashtags, slash handles, and trailing channel or format tags.
Step 2 (pick one viewer hook): Using only facts, subjects, numbers, and tensions already in line 1, choose one strongest angle: an unanswered outcome, a sharp contrast, real stakes or limits, an unexpected turn, or direct viewer relevance supported by the original title. Invent no new objects, people, claims, or drama.
Step 3 (shape the hook): Write one tight English title of at most 55 characters around that single angle. No colon, guide cliche, emojis, or trailing period.

Preserve the original meaning and proper names. Skip unsuitable titles and terms promoting dangerous or age-restricted activities.
Print only that single title line.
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
        print("[AI] No rewritten title returned", flush=True)
    if reason == "length":
        print("::warning::Model output truncated; partial title follows", flush=True)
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

print(f"[AI] {len(titles)} titles | One title per call", flush=True)
accepted = 0
for number, item in enumerate(titles, 1):
    original = item["title"]
    raw = "<raw_titles>\n1. " + original + "\n</raw_titles>"
    log_group(f"Raw title {number}", raw)
    result = generate(SYSTEM, raw, max_tokens=512)
    log_group(f"Title comparison {number}", f"Original: {original}\nRewritten: {result}")
    if result and len(result.splitlines()) == 1 and any(ch.isalpha() for ch in result) and result != original:
        accepted += 1
    else:
        print("[AI] Rejected: empty, multiline, non-alphabetic or unchanged output", flush=True)
print(f"[AI] Basic rewrite coverage: {accepted}/{len(titles)}", flush=True)
print("[AI] Semantic fidelity and curiosity require separate evaluation", flush=True)
