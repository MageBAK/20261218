"""Render category-specific thumbnails and captioned still images."""
import json
from functools import lru_cache
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont
from design_styles import FONT_FILES, style, thumbnail_prompt

W, H = 1080, 1920
FONT_FAILURES = set()


@lru_cache(maxsize=128)
def font_for(family, size, weight=None):
    cache = Path(os.environ.get("DESIGN_FONTS", "design_fonts"))
    cache.mkdir(exist_ok=True, parents=True)
    remote, variation = FONT_FILES.get(family, FONT_FILES["Inter"])
    variation = weight or variation
    path = cache / Path(remote).name
    if not path.exists() and family not in FONT_FAILURES:
        try:
            url = "https://raw.githubusercontent.com/google/fonts/main/" + urllib.parse.quote(remote)
            with urllib.request.urlopen(url, timeout=20) as response:
                data = response.read()
            if len(data) < 1000:
                raise ValueError("Invalid font download")
            path.write_bytes(data)
        except Exception as exc:
            FONT_FAILURES.add(family)
            print(f"[Font] {family}: {type(exc).__name__}; using fallback", flush=True)
    for candidate in (path, Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        try:
            font = ImageFont.truetype(str(candidate), size)
            if variation and candidate == path:
                try:
                    names = font.get_variation_names()
                    if variation.encode() in names:
                        font.set_variation_by_name(variation)
                except (AttributeError, OSError):
                    pass
            return font
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def rgba(value, default=(0, 0, 0, 0)):
    return ImageColor.getcolor(value, "RGBA") if value else default


def text_layer(text, cfg, mode="caption"):
    layer = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(layer)
    if mode == "top" and cfg["pin_top"]:
        label = {25: "NEWS", 26: "HOW TO", 27: "COMPARE"}[cfg["category"]]
        text = label + "  |  " + text
    if cfg["uppercase"] or mode == "thumbnail":
        text = text.upper()
    size = 110 if mode == "thumbnail" else 90 if mode == "top" else 76
    y = H * (cfg["thumbnail_y"] if mode == "thumbnail" else cfg["top_y_ratio"] if mode == "top" else cfg["y_ratio"])
    words = text.split()
    while True:
        font = font_for(cfg["font"], size, cfg.get("weight"))
        lines, line = [], ""
        for word in words:
            trial = (line + " " + word).strip()
            if line and draw.textlength(trial, font=font) > 840:
                lines.append(line)
                line = word
            else:
                line = trial
        if line:
            lines.append(line)
        if (len(lines) <= 2 and all(draw.textlength(x, font=font) <= 860 for x in lines)) or size <= 24:
            break
        size -= 2
    line_h = int(size * 1.22)
    top = y - len(lines) * line_h / 2
    bg = rgba(cfg["bg"]) if mode == "caption" else (20, 20, 20, 205)
    if bg[3]:
        widest = max((draw.textlength(x, font=font) for x in lines), default=0)
        draw.rounded_rectangle((W/2-widest/2-28, top-12, W/2+widest/2+28,
                                top+len(lines)*line_h+12), radius=16, fill=bg)
    highlight = cfg["style"] in ("word_highlight", "film_caption") and mode == "caption"
    accent_word = len(words) - 1
    offset = 0
    for row, line in enumerate(lines):
        parts = line.split()
        width = draw.textlength(line, font=font)
        x = (W - width) / 2
        for word in parts:
            color = cfg["accent"] if highlight and offset == accent_word else cfg["color"]
            if mode != "caption":
                color = cfg["accent"] if mode == "thumbnail" else "#FFFFFF"
            draw.text((x, top + row*line_h), word, font=font, fill=color,
                      stroke_width=3, stroke_fill="#161616", anchor="lt")
            x += draw.textlength(word + " ", font=font)
            offset += 1
    return layer


def main():
    models = Path(os.environ["Z_IMAGE_MODELS"])
    folder = Path("generated_images")
    folder.mkdir(exist_ok=True)
    groups = {}
    for line in Path("image_prompts.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
            video_id = item["video_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                raise ValueError("Invalid video ID")
            index = int(item["index"])
            if index < 0:
                raise ValueError("Invalid index")
            groups.setdefault(video_id, []).append(item)
        except (ValueError, KeyError, TypeError) as exc:
            print(f"::warning::Invalid image record: {type(exc).__name__}", flush=True)
    succeeded = failed = 0
    for video_id, rows in groups.items():
        rows.sort(key=lambda r: int(r["index"]))
        cfg = style(rows[0].get("category_id"))
        hook = rows[0].get("top_hook") or rows[0].get("subtitle", "THE STORY")
        for item in rows:
            output = None
            try:
                index = int(item["index"])
                prompt = item["prompt"]
                if index == 0:
                    prompt = thumbnail_prompt(prompt, item["subtitle"], cfg["category"])
                else:
                    prompt = f"{prompt}, full bleed vertical photographic still, natural lighting, no lettering"
                prompt = "Photorealistic staged fictional scene, safe non-graphic imagery, no real-person likeness, " + prompt
                output = folder / (f"{video_id}_000_thumbnail.png" if index == 0 else f"{video_id}_{index:03d}.png")
                subprocess.run([os.environ["SD_CLI"], "--diffusion-model", str(models / "z-image-turbo-Q4_K_M.gguf"),
                                "--llm", str(models / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"), "--vae", str(models / "ae.safetensors"),
                                "-p", prompt, "-n", "nudity, sexual content, graphic injury, dangerous acts, illustration, cartoon, text, lettering",
                                "--cfg-scale", "1.0", "--steps", "8", "-W", "288", "-H", "512", "-t", "4", "-s", "42", "-o", str(output)], check=True)
                with Image.open(output) as im:
                    image = im.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
                if index == 0:
                    image = Image.alpha_composite(image.convert("RGBA"), text_layer(item["subtitle"], cfg, "thumbnail"))
                    image.convert("RGB").save(output)
                else:
                    layer = text_layer(item["subtitle"], cfg)
                    if cfg["pin_top"] or index == 1:
                        layer = Image.alpha_composite(layer, text_layer(hook, cfg, "top"))
                    final = output.with_name(output.stem + "_caption.png")
                    Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB").save(final)
                succeeded += 1
                print(f"[Image] Saved {output.name}", flush=True)
            except Exception as exc:
                failed += 1
                if output:
                    for partial in (output, output.with_name(output.stem + "_caption.png")):
                        try:
                            partial.unlink(missing_ok=True)
                        except OSError:
                            pass
                print(f"::warning::Image failed: {type(exc).__name__}", flush=True)
    print(f"[Images] Saved: {succeeded} | Failed: {failed}", flush=True)
    if failed and not succeeded:
        sys.exit("All images failed")


if __name__ == "__main__":
    main()
