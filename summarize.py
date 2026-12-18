import json
from pathlib import Path
from urllib.request import Request, urlopen

titles = json.loads(Path("titles.json").read_text(encoding="utf-8"))
if not titles:
    raise SystemExit("No titles to analyze")

SYSTEM = """Task: Extract 2 to 3 short keywords (1 to 3 words each) per valid numbered title. Include the subject and the main event or object. Never copy a full title.
- Ignore emojis, hashtag suffixes, social handles, dates, broadcast labels and filler such as Full Vid.
- Copy the exact source number for every keyword, including numbers greater than 3.
- Use exact words from that title, preserving spelling and capitalization.
- w=2 for a named brand, company, person or product; w=1 for role, object or event.
- Exclude terms promoting dangerous or age-restricted activities.
- Output only: - keyword (w=N) [exact source number]
Example input:
4. Chef Spots Dog Inside Bakery IG/demo
5. Pixel update is FAST
6. Watch Link
Example output:
- Chef (w=1) [4]
- Dog (w=1) [4]
- Bakery (w=1) [4]
- Pixel (w=2) [5]
- update (w=1) [5]
"""

TITLE_SYSTEM = """Task: Write exactly 3 distinct English YouTube Shorts titles, each under 55 characters, with no ending period.
- Start lines with 1. , 2. , 3. respectively.
- Include every supplied keyword in each title, preserving spelling.
- Start each title with a different word, not a singular/plural variant.
- Use neutral connecting words only. Do not invent actions, causes, crimes, locations, outcomes or other facts.
- No parentheses, brackets, weights, hashtags or emojis.
- Avoid promoting dangerous or age-restricted activities.
- Output only the three numbered lines.
Example keywords: Chef, Dog, Bakery
Example output:
1. Chef, Dog and Bakery
2. Dog and Chef: A Bakery Moment
3. Bakery Moment with a Chef and Dog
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
        if len(group) < 3 and not any(k.casefold() == keyword.casefold() for k, _ in group):
            group.append((keyword, int(weight)))

eligible = [(n, g) for n, g in groups.items() if len(g) >= 2]
if not eligible:
    print("[AI] Insufficient validated keywords; using one original title as factual context", flush=True)
    number = next(iter(groups), 1)
    raw_title = titles[number - 1]["title"]
    log_group(f"Fallback topic | Source {number}", raw_title)
    fallback_system = TITLE_SYSTEM + "\nFallback: The input is one original title, not a keyword list. Preserve its factual meaning, ignore hashtags and handles, and use neutral paraphrases only. If it has no clear topic, output three neutral topic labels without inventing facts."
    candidates = generate(fallback_system, "<raw_title>\n" + raw_title + "\n</raw_title>", temperature=0.3, repeat_penalty=1.1, max_tokens=256)
    log_group("Three English Shorts title candidates", candidates)
else:
    number, group = max(eligible, key=lambda pair: (len(pair[1]), sum(w for _, w in pair[1]), -pair[0]))
    clean = ", ".join(k for k, _ in group)
    log_group(f"Selected topic | Source {number}", clean)
    candidates = generate(TITLE_SYSTEM, "<keywords>\n" + clean + "\n</keywords>", temperature=0.45, repeat_penalty=1.1, max_tokens=256)
    log_group("Three English Shorts title candidates", candidates)
