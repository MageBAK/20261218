import json
from pathlib import Path
from urllib.request import Request, urlopen

titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Task: Extract 1 or 2 keywords per numbered title, each 1 to 3 words. Never output a sentence or full title.
- Ignore everything from the first hashtag onward, emojis, dates, BREAKING, LIVE, Full Episode, Full Broadcast and format words.
- Skip pure chatter. Prefer specific subjects, preserving original spelling.
- w=2 for specific person, group, bill, company, place or named event; w=1 for general topic.
- Use only words in the corresponding main title. No invented terms.
- Exclude terms promoting dangerous or age-restricted activities.
- Output only lines: - keyword (w=N) [item number]
- Use actual input numbers, one number per line.
Example:
1. Senate passes AI bill LIVE
Output:
- Senate (w=2) [1]
- AI bill (w=1) [1]
"""

TITLE_SYSTEM = """Task: Write exactly 3 distinct English YouTube Shorts title candidates, each under 55 characters, about the supplied single topic.
- Start lines with 1. , 2. , 3. respectively.
- Start each title with a different word.
- No parentheses, brackets, weights, source numbers, hashtags or emojis.
- Use supplied keywords as the only factual content. Neutral connective words are allowed, but never invent actions, events, claims or relationships.
- Preserve names and spelling. Avoid promoting dangerous or age-restricted activities.
- Output only the three numbered lines.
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
        if not 1 <= len(keyword.split()) <= 3 or any(ch in keyword for ch in ":#[]()"):
            continue
        if not re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", main_title, re.IGNORECASE):
            continue
        group = groups.setdefault(number, [])
        if len(group) < 2 and not any(k.casefold() == keyword.casefold() for k, _ in group):
            group.append((keyword, int(weight)))

eligible = [(n, g) for n, g in groups.items() if any(w == 2 for _, w in g)]
if not eligible:
    print("::warning::No valid specific topic for title generation")
else:
    number, group = max(eligible, key=lambda pair: (len(pair[1]), sum(w for _, w in pair[1]), -pair[0]))
    clean = ", ".join(k for k, _ in group)
    log_group(f"Selected topic | Source {number}", clean)
    candidates = generate(TITLE_SYSTEM, "<keywords>\n" + clean + "\n</keywords>", temperature=0.45, repeat_penalty=1.1, max_tokens=256)
    log_group("Three English Shorts title candidates", candidates)
