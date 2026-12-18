"""Prefetch caption fonts before image generation. Missing fonts use renderer fallbacks."""
from pathlib import Path
import os
import time
import urllib.parse
import urllib.request

from design_styles import FONT_FILES


def main():
    folder = Path(os.environ["DESIGN_FONTS"])
    folder.mkdir(parents=True, exist_ok=True)
    complete = True
    for remote, _ in FONT_FILES.values():
        target = folder / Path(remote).name
        if target.exists() and target.stat().st_size > 1000:
            print(f"[Font] Cache hit: {target.name}", flush=True)
            continue
        for attempt in range(3):
            try:
                url = "https://raw.githubusercontent.com/google/fonts/main/" + urllib.parse.quote(remote)
                with urllib.request.urlopen(url, timeout=30) as response:
                    data = response.read()
                if len(data) < 1000 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO"):
                    raise ValueError("Invalid font data")
                temporary = target.with_suffix(target.suffix + ".tmp")
                temporary.write_bytes(data)
                temporary.replace(target)
                print(f"[Font] Downloaded: {target.name}", flush=True)
                break
            except (OSError, ValueError) as exc:
                print(f"::warning::Font {target.name}: {type(exc).__name__}", flush=True)
                if attempt < 2:
                    time.sleep(2 ** attempt)
        else:
            complete = False
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"complete={str(complete).lower()}\n")


if __name__ == "__main__":
    main()
