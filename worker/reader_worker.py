"""Local capture/OCR/filter/Kokoro worker for Nicole Screen Reader.

No network service is used by this worker. The packaged app ships Tesseract and
the Kokoro model beside the frozen worker; a development checkout falls back to
the PC's own installs. The Tauri shell supplies settings as a JSON argument.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import difflib
import io
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from threading import Thread

KOKORO_REPO = "hexgrad/Kokoro-82M"


def bundled_resources() -> Path | None:
    """Resource folder of the installed app: <resources>/worker/reader_worker.exe."""
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve().parent.parent


def bundled_path(*parts: str) -> Path | None:
    base = bundled_resources()
    if base is None:
        return None
    path = base.joinpath(*parts)
    return path if path.exists() else None


def probe() -> dict:
    import mss
    import sounddevice as sd

    with mss.MSS() as grabber:
        displays = [
            {"left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"]}
            for m in grabber.monitors[1:]
        ]
    audio = []
    for idx, device in enumerate(sd.query_devices()):
        if int(device.get("max_output_channels", 0)) > 0:
            audio.append({"id": str(idx), "name": device["name"]})
    return {"displays": displays, "audio_devices": audio}


def preview(display_index: int) -> dict:
    import mss
    from PIL import Image

    with mss.MSS() as grabber:
        monitor = grabber.monitors[1:][display_index]
        shot = grabber.grab(monitor)
        image = Image.frombytes("RGB", shot.size, shot.rgb)
    original_width, original_height = image.size
    image.thumbnail((1400, 850), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return {
        "image": base64.b64encode(output.getvalue()).decode("ascii"),
        "preview_width": image.width,
        "preview_height": image.height,
        "screen_width": original_width,
        "screen_height": original_height,
    }


def strip_markdown_italics(text: str) -> str:
    # Remove italic spans entirely: they are stage directions, not dialogue.
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", " ", text)
    text = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", " ", text)
    return text


def quoted_text(text: str) -> str:
    matches = re.findall(r'[\"“](.*?)[\"”]', text, flags=re.DOTALL)
    return " ".join(part.strip() for part in matches if part.strip())


def speakable_emoji(text: str) -> str:
    """Replace native Unicode emoji with concise spoken names."""
    try:
        import emoji

        def spoken_name(_chars, data):
            name = data.get("en", ":emoji:").strip(":").replace("_", " ")
            name = re.sub(r" (?:light|medium(?: light| dark)?|dark) skin tone$", "", name)
            return f" {name} "

        text = emoji.replace_emoji(text, replace=spoken_name)
    except ImportError:
        text = "".join(
            f" {unicodedata.name(ch).lower().replace('_', ' ')} "
            if unicodedata.category(ch) == "So"
            else ch
            for ch in text
        )
    return "".join(
        ch for ch in text
        if ch not in {"\ufe0e", "\ufe0f", "\u200d"}
        and unicodedata.category(ch) != "Sk"
    )


def visual_italic_score(image) -> float:
    """Estimate rightward glyph slant. It is deliberately conservative.

    This is a fallback for screenshots where markdown markers are invisible.
    Ordinary letters produce mixed slopes; an italic line tends to produce a
    consistent top-right displacement across many connected ink runs.
    """
    import numpy as np

    gray = np.asarray(image.convert("L"))
    ink = gray < max(80, int(np.percentile(gray, 30)))
    h, w = ink.shape
    if h < 8 or w < 20 or ink.sum() < 30:
        return 0.0
    ys = np.arange(h)[:, None]
    top = ink & (ys < h * 0.42)
    bottom = ink & (ys > h * 0.58)
    scores = []
    # Small vertical strips approximate individual glyph groups without OpenCV.
    for x0 in range(0, w, max(4, h // 3)):
        x1 = min(w, x0 + max(8, h // 2))
        tx = np.where(top[:, x0:x1])[1]
        bx = np.where(bottom[:, x0:x1])[1]
        if len(tx) >= 2 and len(bx) >= 2:
            scores.append((float(np.mean(tx)) - float(np.mean(bx))) / h)
    return float(np.median(scores)) if len(scores) >= 4 else 0.0


def _capture_bounds(cfg: dict) -> tuple[int, int, int, int]:
    import mss

    with mss.MSS() as grabber:
        display = grabber.monitors[int(cfg.get("display", 0)) + 1]
    left = display["left"] + int(cfg["left"])
    top = display["top"] + int(cfg["top"])
    return left, top, left + int(cfg["width"]), top + int(cfg["height"])


def capture_native_lines(cfg: dict) -> list[dict]:
    """Capture only text explicitly exposed by Windows UI Automation."""
    if sys.platform != "win32":
        return []
    try:
        import uiautomation as auto

        left, top, right, bottom = _capture_bounds(cfg)
        control = auto.ControlFromPoint((left + right) // 2, (top + bottom) // 2)
        if not control:
            return []
        root = control
        while root:
            parent = root.GetParentControl()
            if not parent or root.ControlTypeName == "WindowControl":
                break
            root = parent
        found = []
        seen = set()
        for item, _depth in auto.WalkControl(root, includeTop=True, maxDepth=24):
            if item.ControlTypeName not in {"TextControl", "DocumentControl"}:
                continue
            name = re.sub(r"\s+", " ", (item.Name or "")).strip()
            if not name or name in seen:
                continue
            rect = item.BoundingRectangle
            if rect.right <= left or rect.left >= right or rect.bottom <= top or rect.top >= bottom:
                continue
            if item.ControlTypeName == "DocumentControl" and item.GetFirstChildControl():
                continue
            seen.add(name)
            found.append((max(top, rect.top), max(left, rect.left), name, item.ControlTypeName))
        found.sort(key=lambda value: (value[0], value[1]))
        return [
            {"text": name, "italic_score": 0.0, "source": "native", "control_type": kind}
            for _y, _x, name, kind in found
        ]
    except Exception:
        return []


def capture_ocr_lines(cfg: dict):
    import mss
    import pytesseract
    from PIL import Image, ImageOps

    with mss.MSS() as grabber:
        monitors = grabber.monitors[1:]
        display = monitors[int(cfg["display"])]
        area = {
            "left": display["left"] + int(cfg["left"]),
            "top": display["top"] + int(cfg["top"]),
            "width": int(cfg["width"]),
            "height": int(cfg["height"]),
        }
        shot = grabber.grab(area)
        image = Image.frombytes("RGB", shot.size, shot.rgb)

    configured = (cfg.get("tesseractPath") or "").strip()
    candidates = [
        configured,
        str(bundled_path("tesseract", "tesseract.exe") or ""),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
    ]
    pytesseract.pytesseract.tesseract_cmd = next((path for path in candidates if path and os.path.isfile(path)), configured or "tesseract")
    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT, config="--psm 6")
    grouped = {}
    for i, raw in enumerate(data["text"]):
        word = raw.strip()
        try:
            confidence = float(data["conf"][i])
        except (ValueError, TypeError):
            confidence = -1
        if not word or confidence < 25:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        grouped.setdefault(key, []).append(i)

    lines = []
    split = image.width * int(cfg.get("splitPercent", 50)) / 100
    mode = cfg.get("speakerMode", "all")
    for indices in grouped.values():
        left = min(data["left"][i] for i in indices)
        top = min(data["top"][i] for i in indices)
        right = max(data["left"][i] + data["width"][i] for i in indices)
        bottom = max(data["top"][i] + data["height"][i] for i in indices)
        center = (left + right) / 2
        if (mode == "left" and center >= split) or (mode == "right" and center < split):
            continue
        text = " ".join(data["text"][i].strip() for i in indices)
        crop = gray.crop((max(0, left - 2), max(0, top - 2), min(gray.width, right + 2), min(gray.height, bottom + 2)))
        lines.append({"text": text, "italic_score": visual_italic_score(crop), "source": "ocr"})
    return lines


def capture_lines(cfg: dict):
    source = cfg.get("textSource", "native")
    if source == "native":
        return capture_native_lines(cfg)
    if source == "ocr":
        return capture_ocr_lines(cfg)
    raise ValueError(f"Unsupported text source: {source}")


def looks_like_tool_line(text: str) -> bool:
    value = re.sub(r"\s+", " ", text).strip()
    patterns = (
        r"^\$[A-Za-z_][\w]*\s*=",
        r"^&\s+['\"]",
        r"^(?:Get|Set|Start|Stop|Write|Where|Select|Test|New|Remove|Copy|Move|Invoke)-[A-Za-z]+\b",
        r"^git\s+(?:-c\s+\S+\s+)?(?:status|diff|log|show|branch|commit|push|pull)\b",
        r"^(?:npm(?:\.cmd)?|cargo|python|py)\s+(?:run|test|build|-m)\b",
        r"^Ran\s+(?:rg|git|&|Get-|npm|cargo|python|py)\b",
        r"^Running\s+(?:rg|&|Get-|npm|cargo|python|py|\.\\|[A-Za-z]:\\)",
        r"^Edited files, ran a command\.?$",
        r"^Edited\s+\d+\s+files?\.?$",
        r"^[+-]\d+\s+[+-]\d+$",
        r"^(?:[\w.-]+/)+[\w.-]+\.(?:py|js|ts|tsx|rs|toml|json|css|html|md)$",
        r"^[A-Za-z]:\\",
        r"^(?:EXE|SIZE|BUILT|SHA256)=",
        r"^(?:Ran \d+ tests?|OK|FAILED|FAIL:|ERROR:|warning:|Compiling |Finished |Built application at:|vite v\d)",
        r"^(?:Script completed|Wall time|Process exited|Command output)$",
        r"^(?:still\s+)?(?:working|worked|thinking)(?:\s+for)?(?:\s+\d+\s*(?:h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)?)+(?:\s*[.…]*)?$",
        r"^\d{2,4}$",
        r"^(?:\d+\s+){1,3}\d+$",
        r"^[.=-]{6,}$",
    )
    return any(re.search(pattern, value, re.I) for pattern in patterns)


def filter_lines(lines: list[dict], cfg: dict) -> str:
    excluded = cfg.get("excludedTalker", "").strip()
    excluded_re = re.compile(excluded, re.I) if excluded else None
    kept = []
    for line in lines:
        text = line["text"].strip()
        if line.get("source") == "ocr" and looks_like_tool_line(text):
            continue
        if excluded_re and excluded_re.search(text):
            continue
        if cfg.get("removeItalicLines") and line["italic_score"] > 0.075:
            continue
        if cfg.get("removeBrackets"):
            text = re.sub(r"\([^)]*\)|\[[^]]*\]|<[^>]*>", " ", text)
        if cfg.get("removeMarkdownItalics"):
            text = strip_markdown_italics(text)
        text = speakable_emoji(text)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            kept.append(text)
    result = "\n".join(kept)
    if cfg.get("keepQuotedOnly"):
        result = quoted_text(result)
    return re.sub(r"\s+", " ", result).strip()


class Speaker:
    def __init__(self, cfg: dict):
        import sounddevice as sd

        import espeak_cli

        espeak_cli.install_if_needed()
        self.sd = sd
        self.voice = cfg.get("voice", "af_nicole")
        model_dir = bundled_path("kokoro")
        if model_dir:
            # Use the shipped model and voices; never reach for the network.
            os.environ["HF_HUB_OFFLINE"] = "1"
            from kokoro import KModel, KPipeline

            model = KModel(
                repo_id=KOKORO_REPO,
                config=str(model_dir / "config.json"),
                model=str(model_dir / "kokoro-v1_0.pth"),
            ).eval()
            self.pipeline = KPipeline(lang_code=cfg.get("language", "a"), repo_id=KOKORO_REPO, model=model)
            voice_file = model_dir / "voices" / f"{self.voice}.pt"
            if not voice_file.is_file():
                raise RuntimeError(f"Kokoro voice '{self.voice}' is not included with Nicole")
            self.voice = str(voice_file)
        else:
            from kokoro import KPipeline

            self.pipeline = KPipeline(lang_code=cfg.get("language", "a"))
        self.device = int(cfg["audioDevice"]) if str(cfg.get("audioDevice", "")).strip() else None

    def say(self, text: str):
        for _gs, _ps, audio in self.pipeline(text, voice=self.voice):
            self.sd.play(audio, 24000, device=self.device)
            self.sd.wait()


@dataclass
class ResponseBuffer:
    settle_seconds: float = 3.0
    text: str = ""
    last_update: float | None = None

    def add(self, fragment: str, now: float):
        fragment = re.sub(r"\s+", " ", fragment).strip()
        if not fragment:
            return
        self.text = f"{self.text} {fragment}".strip()
        self.last_update = now

    def release_if_settled(self, now: float) -> str:
        if not self.text or self.last_update is None or now - self.last_update < self.settle_seconds:
            return ""
        ready = self.text
        self.text = ""
        self.last_update = None
        return ready


@dataclass
class NativeBlockTracker:
    seen: list[str]
    max_entries: int = 512

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()

    @classmethod
    def from_lines(cls, lines: list[dict], cfg: dict):
        return cls([
            cls._normalize(filter_lines([line], cfg))
            for line in lines
            if cls._normalize(filter_lines([line], cfg))
        ])

    def update(self, lines: list[dict], cfg: dict) -> str:
        additions = []
        for line in lines:
            current = self._normalize(filter_lines([line], cfg))
            if not current or current in self.seen:
                continue
            prefixes = [old for old in self.seen if old and current.startswith(old)]
            if prefixes:
                old = max(prefixes, key=len)
                suffix = current[len(old):].strip(" \n\t-–—")
                if suffix:
                    additions.append(suffix)
            elif any(current in old for old in self.seen):
                pass
            else:
                additions.append(current)
            self.seen.append(current)
            self.seen = self.seen[-self.max_entries:]
        return " ".join(additions).strip()


@dataclass
class OcrLineTracker:
    """A monotonic OCR playhead: once a line is consumed it cannot return."""

    seen: list[str]
    max_entries: int = 1024

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip()

    @classmethod
    def from_lines(cls, lines: list[dict], cfg: dict):
        tracker = cls([])
        for line in lines:
            text = tracker._normalize(filter_lines([line], cfg))
            if text:
                tracker._remember(text)
        return tracker

    def _already_consumed(self, current: str) -> bool:
        if current in self.seen:
            return True
        history = " ".join(self.seen)
        if len(current) >= 12 and current in history:
            return True
        for old in self.seen:
            if len(current) >= 12 and current in old:
                return True
            if min(len(current), len(old)) >= 20:
                ratio = difflib.SequenceMatcher(None, old, current, autojunk=False).ratio()
                if ratio >= 0.88:
                    return True
        return False

    def _remember(self, text: str):
        if text and text not in self.seen:
            self.seen.append(text)
            self.seen = self.seen[-self.max_entries:]

    def update(self, lines: list[dict], cfg: dict) -> str:
        additions = []
        for line in lines:
            current = self._normalize(filter_lines([line], cfg))
            if not current or self._already_consumed(current):
                continue
            prefixes = [old for old in self.seen if old and current.startswith(old)]
            if prefixes:
                old = max(prefixes, key=len)
                suffix = current[len(old):].strip(" \n\t-–—")
                if suffix:
                    additions.append(suffix)
            else:
                additions.append(current)
            self._remember(current)
        return " ".join(additions).strip()


def once(cfg: dict) -> str:
    lines = capture_lines(cfg)
    filtered = filter_lines(lines, cfg)
    diagnostic = "\n".join(f"{x['italic_score']:+.3f}  {x['text']}" for x in lines)
    source = cfg.get("textSource", "native")
    unavailable = "[no accessible native text found]" if source == "native" else "[nothing passed the filters]"
    return f"MODE\n{source}\n\nFILTERED SPEECH\n{filtered or unavailable}\n\nCAPTURED LINES\n{diagnostic or '[none]'}"


_worker_mutex = None


def acquire_single_worker():
    """Prevent separate Nicole windows from creating separate voices."""
    global _worker_mutex
    if sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.CreateMutexW(None, False, "Local\\NicoleScreenReaderWorker")
    if not handle or kernel32.GetLastError() == 183:
        if handle:
            kernel32.CloseHandle(handle)
        raise RuntimeError("Another Nicole reader is already running")
    _worker_mutex = handle


def watch_parent(parent_pid: int | None):
    if not parent_pid or sys.platform != "win32":
        return

    def monitor():
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        while True:
            handle = kernel32.OpenProcess(0x1000, False, parent_pid)
            if not handle:
                os._exit(0)
            kernel32.CloseHandle(handle)
            time.sleep(0.5)

    Thread(target=monitor, daemon=True).start()


def run(cfg: dict, parent_pid: int | None = None):
    acquire_single_worker()
    watch_parent(parent_pid)
    speaker = Speaker(cfg)
    baseline_lines = capture_lines(cfg)
    source = cfg.get("textSource", "native")
    native_tracker = NativeBlockTracker.from_lines(baseline_lines, cfg)
    ocr_tracker = OcrLineTracker.from_lines(baseline_lines, cfg)
    playback = ResponseBuffer()
    if source == "native" and not baseline_lines:
        print("NICOLE_NATIVE_EMPTY", flush=True)
    print("NICOLE_READY", flush=True)
    while True:
        time.sleep(max(0.5, int(cfg.get("intervalMs", 1500)) / 1000))
        lines = capture_lines(cfg)
        if source == "native":
            new_text = native_tracker.update(lines, cfg)
        else:
            new_text = ocr_tracker.update(lines, cfg)
        now = time.monotonic()
        if new_text:
            playback.add(new_text, now)
        ready = playback.release_if_settled(now)
        if ready:
            speaker.say(ready)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--preview", type=int)
    parser.add_argument("--once")
    parser.add_argument("--run")
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--say", nargs=2, metavar=("JSON", "TEXT"), help="speak TEXT once (diagnostic)")
    args = parser.parse_args()
    if args.say:
        Speaker(json.loads(args.say[0])).say(args.say[1])
    elif args.probe:
        print(json.dumps(probe()))
    elif args.preview is not None:
        print(json.dumps(preview(args.preview)))
    elif args.once:
        print(once(json.loads(args.once)))
    elif args.run:
        run(json.loads(args.run), args.parent_pid)
    else:
        parser.error("choose --probe, --once JSON, or --run JSON")


if __name__ == "__main__":
    main()
