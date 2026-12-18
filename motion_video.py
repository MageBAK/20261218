"""Generate real temporal motion with LTX, then assemble narration and captions."""
import json
import re
import subprocess
import tempfile
import wave
from collections import defaultdict
from pathlib import Path

from render_video import caption_image, run, FPS, SECONDS, WIDTH, HEIGHT


def fitted_audio(speech, tmp):
    raw, fitted = tmp / "speech.wav", tmp / "narration.wav"
    run(["espeak-ng", "-v", "en-us", "-s", "145", "-w", raw, "--", speech])
    with wave.open(str(raw)) as audio:
        speed = audio.getnframes() / audio.getframerate() / SECONDS
    if speed <= 0:
        raise ValueError("Empty audio")
    factors = []
    while speed > 2:
        factors.append(2.0)
        speed /= 2
    while speed < .5:
        factors.append(.5)
        speed /= .5
    factors.append(speed)
    filt = ",".join(f"atempo={x:.6f}" for x in factors)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af",
         filt + f",apad,atrim=duration={SECONDS},asetpts=PTS-STARTPTS",
         "-ar", "44100", fitted])
    return fitted


def main():
    import torch
    from PIL import Image
    from diffusers import LTXImageToVideoPipeline
    from diffusers.utils import export_to_video

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required for LTX video generation")
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("A CUDA GPU with bfloat16 support is required")
    groups = defaultdict(list)
    for line in Path("image_prompts.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if int(item["index"]) > 0:
            groups[item["video_id"]].append(item)
    if not groups:
        raise ValueError("No scene blocks")
    pipe = LTXImageToVideoPipeline.from_pretrained(
        "Lightricks/LTX-Video", torch_dtype=torch.bfloat16
    )
    pipe.enable_model_cpu_offload()
    pipe.vae.enable_tiling()
    destination = Path("generated_videos")
    destination.mkdir(exist_ok=True)
    for video_id, blocks in groups.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Invalid video ID")
        blocks.sort(key=lambda b: int(b["index"]))
        with tempfile.TemporaryDirectory() as temp:
            tmp = Path(temp)
            audio = fitted_audio(" ".join(b["subtitle"] for b in blocks), tmp)
            weights = [len(b["subtitle"].split()) for b in blocks]
            total = sum(weights)
            elapsed = previous = 0
            segments = []
            for i, (block, weight) in enumerate(zip(blocks, weights)):
                elapsed += weight
                end = round(FPS * SECONDS * elapsed / total)
                frames = end - previous
                previous = end
                index = int(block["index"])
                source = Path("generated_images") / f"{video_id}_{index:03d}.png"
                with Image.open(source) as img:
                    image = img.convert("RGB").resize((288, 512), Image.Resampling.LANCZOS)
                prompt = (block["prompt"] + ". " + block.get("motion", "Natural subtle subject movement") + ". "
                          "subtle realistic gestures and expressions where appropriate, "
                          "consistent identity and surroundings, steady camera.")
                print(f"[LTX] Generating scene {i + 1}/{len(blocks)}", flush=True)
                with torch.inference_mode():
                    result = pipe(image=image, prompt=prompt,
                                  negative_prompt="flicker, distorted anatomy, morphing, jitter",
                                  width=288, height=512, num_frames=49,
                                  num_inference_steps=40, guidance_scale=3.0)
                clip = tmp / f"raw_{i:03d}.mp4"
                export_to_video(result.frames[0], str(clip), fps=FPS)
                del result
                overlay = tmp / f"caption_{i:03d}.png"
                caption_image(block["subtitle"], overlay)
                segment = tmp / f"segment_{i:03d}.mp4"
                # Retime the generated motion to the subtitle's allotted duration.
                factor = frames / 49
                filters = (f"[0:v]setpts={factor:.8f}*PTS,fps={FPS},"
                           f"scale={WIDTH}:{HEIGHT},setsar=1,"
                           "tpad=stop_mode=clone:stop_duration=1[base];"
                           "[base][1:v]overlay=eof_action=repeat,format=yuv420p[out]")
                run(["ffmpeg", "-y", "-loglevel", "error", "-i", clip, "-i", overlay,
                     "-filter_complex_threads", "1", "-filter_complex", filters,
                     "-map", "[out]", "-frames:v", frames, "-an", "-c:v", "libx264",
                     "-preset", "ultrafast", "-crf", "23", "-threads", "2", segment])
                segments.append(segment)
            listing = tmp / "concat.txt"
            listing.write_text("".join(f"file '{p.name}'\n" for p in segments))
            output = destination / f"{video_id}.mp4"
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", listing, "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                 "-t", SECONDS, "-movflags", "+faststart", output])
            print(f"[LTX] Saved {output}", flush=True)


if __name__ == "__main__":
    main()
