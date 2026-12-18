"""One stable-diffusion.cpp server per rendering session."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


class ImageServer:
    def __init__(self, models):
        self.models = Path(models)
        self.process = None
        self.log = None
        self.url = "http://127.0.0.1:7861"

    def start(self):
        self.log = tempfile.TemporaryFile(mode="w+b")
        args = [
            os.environ["SD_SERVER"], "--listen-ip", "127.0.0.1", "--listen-port", "7861",
            "--diffusion-model", str(self.models / "z-image-turbo-Q4_K_M.gguf"),
            "--llm", str(self.models / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"),
            "--vae", str(self.models / "ae.safetensors"), "-t", "4",
            "--weight-residency-ttl", "-1",
        ]
        self.process = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(self.url + "/sdapi/v1/options", timeout=2):
                    print("[Image runtime] Shared server ready", flush=True)
                    return
            except urllib.error.HTTPError as exc:
            print(f"[Image runtime] HTTP {exc.code}: {exc.read(1000).decode(errors='replace')}", flush=True)
            raise
        except (OSError, urllib.error.URLError):
                time.sleep(2)
        self.log.seek(0)
        print(self.log.read()[-6000:].decode("utf-8", errors="replace"), flush=True)
        self.close()
        raise RuntimeError("Image server failed to start")

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None
        if self.log is not None:
            self.log.close()
            self.log = None

    def generate(self, prompt, output):
        if self.process is None or self.process.poll() is not None:
            self.close()
            self.start()
        payload = {
            "prompt": prompt, "negative_prompt": "nudity, sexual content, graphic injury, dangerous acts, illustration, cartoon, text, lettering",
            "width": 288, "height": 512, "steps": 8, "cfg_scale": 1.0,
            "seed": 42, "batch_size": 1,
        }
        request = urllib.request.Request(
            self.url + "/sdapi/v1/txt2img",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=1800) as response:
                result = json.load(response)
            encoded = result["images"][0].split(",", 1)[-1]
            data = base64.b64decode(encoded, validate=True)
            Path(output).write_bytes(data)
        except (OSError, urllib.error.URLError):
            # A timed-out request may still be running. Restart before the next image.
            self.close()
            raise
