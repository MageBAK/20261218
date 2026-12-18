"""Render six pose-guided clips with an installed Tencent/MimicMotion checkout."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path


def run(args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def ass_time(seconds):
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def ass_text(text):
    return text.replace("\\", " ").replace("{", "(").replace("}", ")").replace("\n", " ")


def subtitles(cues, path):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,72,&H00F5F5F5,&H00FFFFFF,&H00161616,&H00161616,-1,0,0,0,100,100,0,0,1,4,1,5,90,90,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    weights = [len(c.split()) for c in cues]
    total, elapsed, start = sum(weights), 0, 0
    events = []
    for cue, weight in zip(cues, weights):
        elapsed += weight
        end = 30 * elapsed / total
        events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{{\\pos(540,1267)}}{ass_text(cue)}")
        start = end
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def audio(speech, tmp):
    raw, fitted = tmp / "speech.wav", tmp / "narration.wav"
    run(["espeak-ng", "-v", "en-us", "-s", "145", "-w", raw, "--", speech])
    with wave.open(str(raw)) as wav:
        speed = wav.getnframes() / wav.getframerate() / 30
    if speed <= 0:
        raise ValueError("Empty narration")
    factors = []
    while speed > 2:
        factors.append(2.0)
        speed /= 2
    while speed < .5:
        factors.append(.5)
        speed /= .5
    factors.append(speed)
    filt = ",".join(f"atempo={v:.6f}" for v in factors) + ",apad,atrim=duration=30"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", filt, "-ar", "44100", fitted])
    return fitted


def main():
    root = Path(os.environ["MIMIC_ROOT"]).expanduser().resolve()
    drives = Path(os.environ["MOTION_DRIVES_DIR"]).expanduser().resolve()
    python = os.environ["MIMIC_PYTHON"]
    character = drives / "character.png"
    inputs = [drives / f"drive_{i:02}.mp4" for i in range(1, 7)]
    checkpoint = root / "models/MimicMotion_1-1.pth"
    required = [character, *inputs, checkpoint, root / "models/DWPose/yolox_l.onnx",
                root / "models/DWPose/dw-ll_ucoco_384.onnx", root / "inference.py"]
    for path in required:
        if not path.is_file():
            raise FileNotFoundError(f"Required input or model missing: {path}")
    groups = {}
    for line in Path("image_prompts.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if int(row["index"]) > 0:
            groups.setdefault(row["video_id"], []).append(row)
    if not groups:
        raise ValueError("No narration cues")
    dest = Path("generated_videos")
    dest.mkdir(exist_ok=True)
    for video_id, rows in groups.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            raise ValueError("Invalid video ID")
        rows.sort(key=lambda x: int(x["index"]))
        cues = [r["subtitle"] for r in rows]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cases = []
            for i, drive in enumerate(inputs, 1):
                normalized = tmp / f"drive_{i:02}.mp4"
                run(["ffmpeg", "-y", "-loglevel", "error", "-i", drive, "-t", "5",
                     "-vf", "scale=576:1024:force_original_aspect_ratio=increase,crop=576:1024,fps=30",
                     "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", normalized])
                probe = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                    "format=duration", "-of", "default=nw=1:nk=1", str(normalized)], text=True)
                if float(probe.strip()) < 4.9:
                    raise ValueError(f"Driving clip must be at least 5 seconds: {drive}")
                cases.append({"ref_video_path": str(normalized), "ref_image_path": str(character),
                              "num_frames": 72, "resolution": 576, "frames_overlap": 6,
                              "num_inference_steps": 25, "noise_aug_strength": 0,
                              "guidance_scale": 2.0, "sample_stride": 2, "fps": 15, "seed": 42})
            config = tmp / "config.json"
            config.write_text(json.dumps({"base_model_path": "stabilityai/stable-video-diffusion-img2vid-xt-1-1",
                                          "ckpt_path": str(checkpoint), "test_case": cases}))
            outputs = tmp / "outputs"
            run([python, "inference.py", "--inference_config", config, "--output_dir", outputs], cwd=root)
            clips = []
            for i in range(1, 7):
                matches = list(outputs.glob(f"drive_{i:02}_*.mp4"))
                if len(matches) != 1:
                    raise RuntimeError(f"Expected one output for drive {i}")
                clip = tmp / f"clip_{i:02}.mp4"
                run(["ffmpeg", "-y", "-loglevel", "error", "-i", matches[0], "-vf",
                     "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,tpad=stop_mode=clone:stop_duration=5",
                     "-t", "5", "-an", "-c:v", "libx264", "-preset", "veryfast",
                     "-pix_fmt", "yuv420p", clip])
                clips.append(clip)
            listing = tmp / "list.txt"
            listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
            captions = tmp / "captions.ass"
            subtitles(cues, captions)
            speech = audio(" ".join(cues), tmp)
            # Run in tmp so the subtitle filter uses a simple relative path.
            video_dir = dest / video_id
            video_dir.mkdir(exist_ok=True)
            for clip in clips:
                shutil.copy2(clip, video_dir / clip.name)
            output = (video_dir / "shorts_30s.mp4").resolve()
            run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                 "-i", listing, "-i", speech, "-vf", "subtitles=captions.ass",
                 "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "30", "-movflags", "+faststart", output],
                cwd=tmp)
            print(f"[MimicMotion] Saved {output}", flush=True)


if __name__ == "__main__":
    main()
