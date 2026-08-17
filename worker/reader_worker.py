"""Local capture/OCR/filter/Kokoro worker for Nicole Screen Reader.

No network service is used by this worker. Tesseract and the Kokoro model must
be installed on the PC. The Tauri shell supplies settings as a JSON argument.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import io
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


RESPONSE_SETTLE_SECONDS = 3.0
READ_MARKER_LIMIT = 256


def flow_log_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "Nicole Screen Reader" / "reader-flow.log"


def log_flow(event: str, **fields):
    """Write bounded local flow diagnostics without recording captured text."""
    path = flow_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size >= 1_000_000:
            backup = path.with_suffix(".log.1")
            if backup.exists():
                backup.unlink()
            path.replace(backup)
        record = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "event": event,
            **fields,
        }
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # Diagnostics must never interrupt reading.
        pass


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
    return {"displays": displays, "audio_devices": audio, "flow_log": str(flow_log_path())}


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
    """Replace emoji with short spoken names and remove invisible fragments."""
    try:
        import emoji

        def spoken_name(_chars, data):
            name = data.get("en", ":emoji:").strip(":").replace("_", " ")
            name = re.sub(r" (?:light|medium(?: light| dark)?|dark) skin tone$", "", name)
            return f" {name} "

        text = emoji.replace_emoji(
            text,
            replace=spoken_name,
        )
    except ImportError:
        # Keep the worker usable before dependencies are installed. This
        # fallback names simple emoji; the emoji package handles joined and
        # multi-codepoint sequences as one natural phrase.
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


def capture_region(cfg: dict) -> tuple[tuple[int, int], bytes]:
    """Grab screen pixels before importing the heavier OCR stack."""
    import mss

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
        return (shot.width, shot.height), shot.rgb


def _capture_bounds(cfg: dict) -> tuple[int, int, int, int]:
    """Return the selected capture rectangle in Windows desktop coordinates."""
    import mss

    with mss.MSS() as grabber:
        display = grabber.monitors[int(cfg.get("display", 0)) + 1]
    left = display["left"] + int(cfg["left"])
    top = display["top"] + int(cfg["top"])
    return left, top, left + int(cfg["width"]), top + int(cfg["height"])


def capture_accessible_lines(cfg: dict) -> list[dict]:
    """Read exact text exposed by Windows UI Automation inside the OCR box.

    Chromium and other accessible applications expose text runs even when their
    glyphs are stylised or momentarily clipped.  Returning the same line shape
    as Tesseract lets the existing filtering, buffering and read ledger remain
    unchanged.  Any failure or empty result deliberately falls back to OCR.
    """
    if sys.platform != "win32":
        return []
    try:
        import uiautomation as auto

        left, top, right, bottom = _capture_bounds(cfg)
        center_x, center_y = (left + right) // 2, (top + bottom) // 2
        control = auto.ControlFromPoint(center_x, center_y)
        if not control:
            return []

        # Restrict traversal to the window beneath the selected region rather
        # than walking every accessibility object on the desktop.
        root = control
        while root:
            parent = root.GetParentControl()
            if not parent or root.ControlTypeName == "WindowControl":
                break
            root = parent

        found = []
        seen = set()
        accepted_types = {"TextControl", "DocumentControl"}
        for item, _depth in auto.WalkControl(root, includeTop=True, maxDepth=24):
            if item.ControlTypeName not in accepted_types:
                continue
            name = re.sub(r"\s+", " ", (item.Name or "")).strip()
            if not name or name in seen:
                continue
            rect = item.BoundingRectangle
            if rect.right <= left or rect.left >= right or rect.bottom <= top or rect.top >= bottom:
                continue
            # Ignore broad document containers when their child text controls
            # provide the useful runs; this prevents whole-page duplication.
            if item.ControlTypeName == "DocumentControl" and item.GetFirstChildControl():
                continue
            seen.add(name)
            found.append((max(top, rect.top), max(left, rect.left), name))

        found.sort(key=lambda value: (value[0], value[1]))
        return [{"text": name, "italic_score": 0.0} for _y, _x, name in found]
    except Exception as exc:
        log_flow("uia_fallback", error=type(exc).__name__)
        return []


def capture_lines(cfg: dict, capture: tuple[tuple[int, int], bytes] | None = None):
    if capture is None and cfg.get("textSource", "auto") != "ocr":
        accessible = capture_accessible_lines(cfg)
        if sum(len(line["text"]) for line in accessible) >= 12:
            return accessible
    import pytesseract
    from PIL import Image, ImageOps

    size, rgb = capture if capture is not None else capture_region(cfg)
    image = Image.frombytes("RGB", size, rgb)

    configured = (cfg.get("tesseractPath") or "").strip()
    candidates = [
        configured,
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
        lines.append({"text": text, "italic_score": visual_italic_score(crop)})
    return lines


def filter_lines(lines: list[dict], cfg: dict) -> str:
    excluded = cfg.get("excludedTalker", "").strip()
    excluded_re = re.compile(excluded, re.I) if excluded else None
    kept = []
    for line in lines:
        text = line["text"].strip()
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
        from kokoro import KPipeline

        self.sd = sd
        self.pipeline = KPipeline(lang_code=cfg.get("language", "a"))
        self.voice = cfg.get("voice", "af_nicole")
        self.device = int(cfg["audioDevice"]) if str(cfg.get("audioDevice", "")).strip() else None

    def say(self, text: str):
        for _gs, _ps, audio in self.pipeline(text, voice=self.voice):
            self.sd.play(audio, 24000, device=self.device)
            self.sd.wait()


@dataclass
class ResponseBuffer:
    """Collect a complete OCR response before releasing any of it to TTS."""

    settle_seconds: float = RESPONSE_SETTLE_SECONDS
    text: str = ""
    last_update: float | None = None

    def add(self, fragment: str, now: float) -> str:
        fragment = re.sub(r"\s+", " ", fragment).strip()
        if not fragment:
            return ""
        merged = self._merge_fragment(fragment)
        if merged == self.text:
            return ""
        self.text = merged
        self.last_update = now
        return ""

    def _merge_fragment(self, fragment: str) -> str:
        """Append only words not already present at the pending tail."""
        if not self.text:
            return fragment
        compact_script = re.search(r"[\u3040-\u30ff\u3400-\u9fff]", self.text + fragment)
        compact_punctuation = re.search(r"[,;:\u3001\u3002\uff0c\uff01\uff1f]", self.text)
        continues_with_punctuation = fragment[0] in ",.;:!?\u3001\u3002\uff0c\uff01\uff1f"
        if (
            not re.search(r"\s", self.text)
            and not re.search(r"\s", fragment)
            and (compact_script or compact_punctuation or continues_with_punctuation)
        ):
            pending_folded = self.text.casefold()
            fragment_folded = fragment.casefold()
            max_overlap = min(len(self.text), len(fragment))
            for size in range(max_overlap, 0, -1):
                if pending_folded[-size:] == fragment_folded[:size]:
                    return self.text + fragment[size:]
            if fragment_folded in pending_folded:
                return self.text
            return self.text + fragment
        pending_words = self.text.split()
        fragment_words = fragment.split()
        comparable_pending = [word.casefold() for word in pending_words]
        comparable_fragment = [word.casefold() for word in fragment_words]
        max_overlap = min(len(pending_words), len(fragment_words))
        for size in range(max_overlap, 0, -1):
            if comparable_pending[-size:] == comparable_fragment[:size]:
                return " ".join(pending_words + fragment_words[size:])
        # Tesseract can wobble by a character while the same rendered words
        # settle. A conservative fuzzy seam prevents that near-identical
        # overlap from being appended and spoken twice.
        for size in range(max_overlap, 2, -1):
            pending_seam = " ".join(comparable_pending[-size:])
            fragment_seam = " ".join(comparable_fragment[:size])
            similarity = difflib.SequenceMatcher(
                None, pending_seam, fragment_seam, autojunk=False
            ).ratio()
            if similarity >= 0.88:
                return " ".join(pending_words + fragment_words[size:])
        # A repeated OCR fragment can be wholly contained in the pending text.
        folded_text = f" {self.text.casefold()} "
        if f" {fragment.casefold()} " in folded_text:
            return self.text
        return f"{self.text} {fragment}"

    def release_if_settled(self, now: float) -> str:
        if (
            not self.text
            or self.last_update is None
            or now - self.last_update < self.settle_seconds
        ):
            return ""
        ready = self.text
        self.text = ""
        self.last_update = None
        return ready


@dataclass
class HiddenReadMarker:
    """Keep spoken responses out of the buffer for the lifetime of this run."""

    max_entries: int = READ_MARKER_LIMIT
    fingerprints: list[str] | None = None
    spoken_texts: list[str] | None = None

    def __post_init__(self):
        if self.fingerprints is None:
            self.fingerprints = []
        if self.spoken_texts is None:
            self.spoken_texts = []

    @staticmethod
    def _normalize(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip().casefold()

    @staticmethod
    def _fingerprint(text: str, source_snapshot: str) -> str:
        normalized_text = HiddenReadMarker._normalize(text)
        normalized_source = HiddenReadMarker._normalize(source_snapshot)
        payload = f"{normalized_source}\0{normalized_text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    @staticmethod
    def _same_response(first: str, second: str) -> bool:
        if first == second:
            return True
        shorter, longer = sorted((first, second), key=len)
        if len(shorter) >= 20 and shorter in longer:
            return len(shorter) / max(1, len(longer)) >= 0.72
        if min(len(first), len(second)) < 24:
            return False
        return difflib.SequenceMatcher(None, first, second, autojunk=False).ratio() >= 0.88

    def observe(self, _source_snapshot: str):
        """Compatibility hook; consumed responses intentionally persist per run."""

    def is_read(self, text: str, source_snapshot: str) -> bool:
        if not text.strip():
            return True
        normalized_text = self._normalize(text)
        if any(self._same_response(normalized_text, old) for old in self.spoken_texts):
            return True
        return self._fingerprint(text, source_snapshot) in self.fingerprints

    def mark_read(self, text: str, source_snapshot: str):
        normalized_text = self._normalize(text)
        if normalized_text and not any(
            self._same_response(normalized_text, old) for old in self.spoken_texts
        ):
            self.spoken_texts.append(normalized_text)
            del self.spoken_texts[:-self.max_entries]
        fingerprint = self._fingerprint(text, source_snapshot)
        if fingerprint in self.fingerprints:
            return
        self.fingerprints.append(fingerprint)
        del self.fingerprints[:-self.max_entries]


def once(cfg: dict) -> str:
    lines = capture_lines(cfg)
    filtered = filter_lines(lines, cfg)
    diagnostic = "\n".join(f"{x['italic_score']:+.3f}  {x['text']}" for x in lines)
    return (
        "CAPTURE LIMIT: Nicole can only process text visible inside the selected area. "
        "Clipped, scrolled-away, or off-screen text cannot be recovered.\n\n"
        f"FILTERED SPEECH\n{filtered or '[nothing passed the filters]'}"
        f"\n\nOCR LINES (italic score, then text)\n{diagnostic}"
    )


def added_tail(previous: str, current: str, allow_tiny: bool = False) -> str:
    """Return only text appended after the prior capture.

    OCR can wobble by a character between scans. Matching the previous suffix
    inside the current capture prevents that wobble from replaying the page.
    """
    tail, _matched = added_tail_details(previous, current, allow_tiny)
    return tail


def added_tail_details(previous: str, current: str, allow_tiny: bool = False) -> tuple[str, bool]:
    """Return an accepted tail and whether the old capture still anchored."""
    previous = re.sub(r"\s+", " ", previous).strip()
    current = re.sub(r"\s+", " ", current).strip()
    if not previous or not current or previous == current:
        return "", previous == current
    matcher = difflib.SequenceMatcher(None, previous, current, autojunk=False)
    matching_blocks = matcher.get_matching_blocks()
    candidates = [
        block for block in matching_blocks
        if block.size >= 20 and block.a + block.size >= len(previous) - 12
    ]
    if not candidates:
        # Auto-scroll can move a surviving prompt or dialogue line from the
        # middle of the old viewport to the top of the replacement viewport.
        # A substantial shared fragment still gives us a safe place to recover
        # everything rendered after it.
        candidates = [
            block for block in matching_blocks
            if block.size >= 12 and block.b + block.size < len(current)
        ]
        if not candidates:
            return "", False
        anchor = max(candidates, key=lambda block: (block.size, block.b + block.size))
    else:
        anchor = max(candidates, key=lambda block: (block.a + block.size, block.size))
    tail = current[anchor.b + anchor.size:].strip(" \n\t-–—")
    tail = tail.lstrip("#| ")
    if allow_tiny:
        return (tail if any(ch.isalnum() for ch in tail) else ""), True
    # Tiny tails are almost always a cursor, antialiasing, or OCR correction.
    enough_words = len(tail.split()) >= 3
    compact_text = not re.search(r"\s", tail)
    accepted = tail if len(tail) >= 12 and (enough_words or compact_text) else ""
    return accepted, True


@dataclass
class TailTracker:
    """Advance the OCR baseline only after a new tail is accepted."""

    previous: str
    rebaseline_after: int = 1
    unmatched_scans: int = 0

    def update(self, current: str, allow_tiny: bool = False) -> str:
        normalized_current = re.sub(r"\s+", " ", current).strip()
        normalized_previous = re.sub(r"\s+", " ", self.previous).strip()
        if normalized_current == normalized_previous:
            self.unmatched_scans = 0
            return ""

        tail, matched = added_tail_details(self.previous, current, allow_tiny=allow_tiny)
        if tail:
            self.previous = current
            self.unmatched_scans = 0
            return tail

        if matched:
            self.unmatched_scans = 0
            return ""

        self.unmatched_scans += 1
        if self.unmatched_scans >= self.rebaseline_after:
            self.previous = current
            self.unmatched_scans = 0
        return ""


def run(cfg: dict):
    # Freeze the baseline pixels before loading either OCR or Kokoro. Their
    # first imports can take several seconds, during which dialogue may render.
    baseline_capture = capture_region(cfg)
    baseline_lines = capture_lines(cfg, baseline_capture)
    baseline_text = filter_lines(baseline_lines, cfg)
    tracker = TailTracker(baseline_text)
    log_flow(
        "baseline_captured",
        captured_lines=len(baseline_lines),
        filtered_chars=len(baseline_text),
        buffered_chars=0,
        spoken_chars=0,
    )
    speaker = Speaker(cfg)
    playback = ResponseBuffer(
        settle_seconds=max(1.0, float(cfg.get("responseSettleSeconds", RESPONSE_SETTLE_SECONDS)))
    )
    read_marker = HiddenReadMarker()
    print("NICOLE_READY", flush=True)
    log_flow("reader_ready", voice=cfg.get("voice", "af_nicole"))
    scan_number = 0
    while True:
        time.sleep(max(0.5, int(cfg.get("intervalMs", 1500)) / 1000))
        scan_number += 1
        lines = capture_lines(cfg)
        text = filter_lines(lines, cfg)
        read_marker.observe(text)
        new_text = tracker.update(text, allow_tiny=bool(playback.text))
        now = time.monotonic()
        ready = playback.add(new_text, now) if new_text else playback.release_if_settled(now)
        log_flow(
            "scan",
            scan=scan_number,
            captured_lines=len(lines),
            filtered_chars=len(text),
            new_chars=len(new_text),
            buffered_chars=len(playback.text),
            spoken_chars=len(ready),
            unmatched_scans=tracker.unmatched_scans,
        )
        if ready:
            if read_marker.is_read(ready, text):
                log_flow("already_read_skipped", scan=scan_number, skipped_chars=len(ready))
                continue
            speaker.say(ready)
            read_marker.mark_read(ready, text)
            log_flow("playback_complete", scan=scan_number, spoken_chars=len(ready))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--preview", type=int)
    parser.add_argument("--once")
    parser.add_argument("--run")
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe()))
    elif args.preview is not None:
        print(json.dumps(preview(args.preview)))
    elif args.once:
        print(once(json.loads(args.once)))
    elif args.run:
        run(json.loads(args.run))
    else:
        parser.error("choose --probe, --once JSON, or --run JSON")


if __name__ == "__main__":
    main()
