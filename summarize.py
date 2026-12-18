import json
from pathlib import Path
from urllib.request import Request, urlopen

titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Task: For each local numbered title (1 to 5), extract 1 or 2 exact contiguous nouns or proper names (1 or 2 adjacent words each).
- Read the whole title. Prefer two distinct proper names, then meaningful common noun phrases.
- Copy exact spelling, capitalization and endings. Never copy a full title or leading line number.
- Ignore quotes, emojis, hashtags, social handles, release tags, LIVE, Official and filler.
- Never output bare numbers, pronouns, standalone verbs or duplicate keywords for an item.
- Skip chatter without a topic.
- w=2 for proper names, games, brands, people, places, shows or songs; w=1 for common nouns regardless of capitalization.
- Exclude terms promoting dangerous or age-restricted activities.
- Use the local input number [1] to [5], not any global number.
- Output only: - exact substring (w=N) [local number]
Example input:
1. Yes, South Korea is in Squid Game
2. LIVE | VALORANT Ranked With Shroud #fps
3. She saved her cat’s last toy
Example output:
- South Korea (w=2) [1]
- Squid Game (w=2) [1]
- VALORANT (w=2) [2]
- Shroud (w=2) [2]
- cat (w=1) [3]
- last toy (w=1) [3]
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
        if len(group) < 2 and not any(k.casefold() == keyword.casefold() for k, _ in group):
            group.append((keyword, int(weight)))

    start += size

print(f"[AI] Validated title coverage: {len(groups)}/{len(titles)}", flush=True)
validated = "\n".join(f"- {keyword} (w={weight}) [{number}]" for number, group in sorted(groups.items()) for keyword, weight in group)
log_group("Validated English keyword summary", validated or "No valid keywords")
