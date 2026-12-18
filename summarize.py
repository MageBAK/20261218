import json
from pathlib import Path
from urllib.request import Request, urlopen

titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Task: For each valid numbered title in order, copy two exact contiguous keywords (1 or 2 adjacent words each): first the subject, then the song, event or object.
- When an artist or group precedes a quoted work title, output BOTH on separate lines.
- Copy exact capitalization, spaces, spelling and word endings. Never skip intervening words.
- Ignore quotation marks, release tags (M/V, MV, Official), hashtag suffixes, emojis, social handles, episode codes and filler such as lol.
- Skip greetings and chatter with no topic. If only one meaningful keyword exists, output one rather than inventing another.
- Copy the actual source number, including numbers greater than 3.
- w=2 for proper names, groups, songs, brands or places; w=1 for common nouns, roles, events or verbs.
- Exclude terms promoting dangerous or age-restricted activities.
- Output only: - exact substring (w=N) [exact source number]
Example input:
4. NewJeans "Super Shy" M/V
5. Manager called my office complaining lol #cctv
Example output:
- NewJeans (w=2) [4]
- Super Shy (w=2) [4]
- office (w=1) [5]
- complaining (w=1) [5]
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
        raise SystemExit("Model output empty")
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

print(f"[AI] {len(titles)} titles | Batches of 3", flush=True)
groups = {}
for start in range(0, len(titles), 3):
    batch = titles[start:start + 3]
    raw = "<raw_titles>\n" + "\n".join(
        f"{start + i + 1}. {item['title']}" for i, item in enumerate(batch)
    ) + "\n</raw_titles>"
    log_group(f"Raw titles {start + 1}-{start + len(batch)}", raw)
    result = generate(SYSTEM, raw, max_tokens=512)
    log_group(f"Keywords {start + 1}-{start + len(batch)}", result)
    for line in result.splitlines():
        match = re.fullmatch(r"- (.+?) \(w=([12])\) \[(\d+)\]", line.strip())
        if not match:
            continue
        keyword, weight, number = match.groups()
        number = int(number)
        if not start < number <= start + len(batch):
            continue
        main_title = titles[number - 1]["title"].split("#", 1)[0]
        if not 1 <= len(keyword.split()) <= 2 or any(ch in keyword for ch in ":#[]()"):
            continue
        if not re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", main_title, re.IGNORECASE):
            continue
        group = groups.setdefault(number, [])
        if len(group) < 2 and not any(k.casefold() == keyword.casefold() for k, _ in group):
            group.append((keyword, int(weight)))

validated = "\n".join(f"- {keyword} (w={weight}) [{number}]" for number, group in sorted(groups.items()) for keyword, weight in group)
log_group("Validated English keyword summary", validated or "No valid keywords")
