import json
from pathlib import Path
from urllib.request import Request, urlopen

titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Task: Read each local numbered title independently in order. For each real topic, copy one meaningful noun phrase or proper name of 1 or 2 adjacent words.
- Copy exact characters and letter case from that title.
- Prefer names, shows, products, brands and places over verbs.
- Match each output to its own input number. Continue through the last title.
- Include adjacent version numbers in names. Every keyword must contain letters.
- Skip leading news labels, articles outside names, trailing source credits and episode codes. Stop at the first hash symbol.
- Skip chatter without a topic.
- w=2 for proper names, people, organizations, named works or brands; w=1 for common nouns or events.
- Exclude terms promoting dangerous or age-restricted activities.
- Output only: - exact keyword (w=N) [local number]
Example input:
1. Weekend desk setup
2. Sherlock Stops The Rival | Sherlock S2.E1 | #Clips
3. Testing the PlayStation 5
Example output:
- desk setup (w=1) [1]
- Sherlock (w=2) [2]
- PlayStation 5 (w=2) [3]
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

sizes = [5] * (len(titles) // 5)
remainder = len(titles) % 5
if remainder in (1, 2) and sizes:
    sizes.pop()
    sizes.extend([3, 2 + remainder])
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
