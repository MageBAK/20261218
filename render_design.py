"""Render category-specific thumbnail and captions, plus a silent timed preview."""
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
FPS = 24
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


def render_preview(video_id, rows, cfg, top_hook, folder):
    """Silent preview with timed English captions and top-hook transitions."""
    scenes = [r for r in rows if r["index"] > 0 and r.get("_raw")]
    if not scenes:
        return
    dest = Path("generated_videos")
    dest.mkdir(exist_ok=True)
    out = dest / f"{video_id}_design_preview.mp4"
    small = (720, 1280)
    resample = Image.Resampling.LANCZOS
    backgrounds, captions = [], []
    for r in scenes:
        with Image.open(r["_raw"]) as im:
            backgrounds.append(im.convert("RGB").resize(small, resample))
        captions.append(text_layer(r["subtitle"], cfg).resize(small, resample))
    top = text_layer(top_hook, cfg, "top").resize(small, resample)
    weights = [max(1, len(r["subtitle"].split())) for r in scenes]
    total, elapsed, prev = sum(weights), 0, 0
    frame_counts = []
    for weight in weights:
        elapsed += weight
        end = round(FPS * 30 * elapsed / total)
        frame_counts.append(end - prev)
        prev = end
    command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{small[0]}x{small[1]}", "-r", str(FPS), "-i", "-", "-an",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE)
    frame = 0
    try:
        for bg, caption, count in zip(backgrounds, captions, frame_counts):
            for local in range(count):
                image = bg.copy().convert("RGBA")
                t = local / FPS
                transition = cfg["transition"]
                if transition == "fade" and t < .25:
                    layer = caption.copy()
                    layer.putalpha(layer.getchannel("A").point(lambda a: round(a * t / .25)))
                elif transition == "pop" and t < .12:
                    scale = 1 + .06 * (1 - t / .12)
                    layer = caption.resize((round(small[0]*scale), round(small[1]*scale)), resample)
                    canvas = Image.new("RGBA", small)
                    canvas.paste(layer, ((small[0]-layer.width)//2, (small[1]-layer.height)//2))
                    layer = canvas
                else:
                    layer = caption
                image = Image.alpha_composite(image, layer)
                seconds = frame / FPS
                duration = cfg["top_duration_sec"]
                fade = cfg["top_fade_sec"]
                if seconds < duration:
                    opacity = min(1, (duration-seconds)/fade) if fade else 1
                    layer = top
                    if opacity < 1:
                        layer = top.copy()
                        layer.putalpha(layer.getchannel("A").point(lambda a: round(a * opacity)))
                    image = Image.alpha_composite(image, layer)
                proc.stdin.write(image.convert("RGB").tobytes())
                frame += 1
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("FFmpeg preview failed")
    except BaseException:
        proc.kill()
        proc.wait()
        out.unlink(missing_ok=True)
        raise
    print(f"[Preview] Saved {out}", flush=True)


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
                    item["_raw"] = str(output)
                    layer = text_layer(item["subtitle"], cfg)
                    if cfg["pin_top"] or index == 1:
                        layer = Image.alpha_composite(layer, text_layer(hook, cfg, "top"))
                    final = output.with_name(output.stem + "_caption.png")
                    Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB").save(final)
                succeeded += 1
                print(f"[Image] Saved {output.name}", flush=True)
            except Exception as exc:
                failed += 1
                item.pop("_raw", None)
                if output:
                    for partial in (output, output.with_name(output.stem + "_caption.png")):
                        try:
                            partial.unlink(missing_ok=True)
                        except OSError:
                            pass
                print(f"::warning::Image failed: {type(exc).__name__}", flush=True)
        try:
            render_preview(video_id, rows, cfg, hook, folder)
        except Exception as exc:
            print(f"::warning::Preview failed: {type(exc).__name__}", flush=True)
    print(f"[Images] Saved: {succeeded} | Failed: {failed}", flush=True)
    if failed and not succeeded:
        sys.exit("All images failed")


if __name__ == "__main__":
    main()
