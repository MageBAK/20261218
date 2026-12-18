"""Render narrated vertical motion slides from generated image prompts."""
import json
import math
import re
import subprocess
import tempfile
import wave
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FPS = 24
SECONDS = 30
WIDTH, HEIGHT = 720, 1280
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def run(args):
    subprocess.run([str(x) for x in args], check=True)


def caption_image(text, path):
    image = Image.new("RGBA", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    size = 52
    while True:
        font = ImageFont.truetype(FONT, size)
        if draw.textlength(text, font=font) <= WIDTH - 100 or size <= 18:
            break
        size -= 2
    draw.text((WIDTH // 2, int(HEIGHT * .66)), text, font=font,
              anchor="mm", fill="white", stroke_width=3, stroke_fill="#161616")
    image.save(path)


def render(video_id, blocks, directory):
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Invalid video ID")
    destination = Path("generated_videos")
    destination.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        speech = " ".join(b["subtitle"] for b in blocks)
        raw_audio = tmp / "speech.wav"
        run(["espeak-ng", "-v", "en-us", "-s", "145", "-w", raw_audio, "--", speech])
        with wave.open(str(raw_audio)) as audio:
            duration = audio.getnframes() / audio.getframerate()
        if duration <= 0:
            raise ValueError("Empty narration")
        speed = duration / SECONDS
        factors = []
        while speed > 2:
            factors.append(2.0)
            speed /= 2
        while speed < .5:
            factors.append(.5)
            speed /= .5
        factors.append(speed)
        audio_filter = ",".join(f"atempo={f:.6f}" for f in factors)
        audio_filter += f",apad,atrim=duration={SECONDS},asetpts=PTS-STARTPTS"
        fitted = tmp / "narration.wav"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw_audio,
             "-af", audio_filter, "-ar", "44100", fitted])

        weights = [max(1, len(b["subtitle"].split())) for b in blocks]
        total = sum(weights)
        elapsed = 0
        previous = 0
        segments = []
        for i, (block, weight) in enumerate(zip(blocks, weights)):
            elapsed += weight
            end = round(FPS * SECONDS * elapsed / total)
            frames = end - previous
            previous = end
            if frames < 1:
                raise ValueError("Too many blocks for video length")
            index = int(block["index"])
            source = directory / f"{video_id}_{index:03d}.png"
            overlay = tmp / f"caption_{i}.png"
            caption_image(block["subtitle"], overlay)
            segment = tmp / f"segment_{i:03d}.mp4"
            zoom = ("min(zoom+0.0015,1.08)" if i % 2 == 0
                    else "if(eq(on,0),1.08,max(1.0,zoom-0.0015))")
            filters = (f"[0:v]scale=1440:2560,zoompan=z='{zoom}':"
                       f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:"
                       f"s={WIDTH}x{HEIGHT}:fps={FPS},setsar=1[base];"
                       "[base][1:v]overlay=eof_action=repeat,format=yuv420p[out]")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", source,
                 "-i", overlay, "-filter_complex_threads", "1", "-filter_complex", filters,
                 "-map", "[out]", "-frames:v", frames, "-an", "-c:v", "libx264",
                 "-preset", "ultrafast", "-crf", "23", "-threads", "2", segment])
            segments.append(segment)
        listing = tmp / "concat.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p in segments))
        output = destination / f"{video_id}.mp4"
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", listing, "-i", fitted, "-map", "0:v:0", "-map", "1:a:0",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-t", SECONDS,
             "-movflags", "+faststart", output])
        print(f"[Video] Saved {output}", flush=True)


def main():
    groups = defaultdict(list)
    for line in Path("image_prompts.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if int(item["index"]) > 0:
            groups[item["video_id"]].append(item)
    for video_id, blocks in groups.items():
        blocks.sort(key=lambda x: int(x["index"]))
        render(video_id, blocks, Path("generated_images"))


if __name__ == "__main__":
    main()
