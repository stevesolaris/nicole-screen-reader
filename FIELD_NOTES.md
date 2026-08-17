# Nicole Screen Reader field notes

These notes capture the design decisions and failure modes discovered while
testing Nicole against incrementally rendered chat and game-like dialogue. They
are intended to help another programmer extend, replace, or remove parts of the
pipeline without having to rediscover the same edge cases.

## Pipeline

```text
screen pixels -> Tesseract lines -> visual/text filters -> new-tail tracker
              -> sentence buffer -> Kokoro -> selected audio device
```

The Tauri frontend and Rust shell live in `src/` and `src-tauri/`. The local
capture, OCR, filtering, buffering, diagnostics, and speech pipeline lives in
`worker/reader_worker.py`.

## Startup contract

The worker freezes the baseline pixels before importing the heavy OCR stack or
loading Kokoro. Text present in that frozen image is old; text rendered after
it is new. After the baseline has been analysed and Kokoro is ready, the worker
prints `NICOLE_READY`. Rust waits for that marker before the UI changes from
**Preparing baseline…** to **Listening**.

Do not move model initialization ahead of `capture_region()`. That previously
caused the opening of a new message to be absorbed into the baseline.

## Tail tracking

`TailTracker` compares each filtered capture with the last accepted capture.
Small rejected additions do not advance the baseline, allowing incremental
rendering to accumulate into a reliable tail. Once a sentence is pending, tiny
continuations are accepted. A capture with no usable overlap is treated as an
immediate full-panel replacement: it becomes the new baseline so dialogue added
on the next scan is not swallowed by an auto-scroll confirmation delay.

Before treating a panel as wholly unrelated, the tracker also searches for a
substantial shared fragment anywhere in the old and new captures. This recovers
new dialogue when auto-scroll moves a prompt from the middle of the old viewport
to the top of the replacement viewport.

The thresholds are deliberately conservative because OCR can change a cursor,
antialiasing edge, or single character between scans.

## Sentence buffering

`PlaybackBuffer` merges overlapping word fragments, or character fragments for
compact/CJK text. It releases completed sentences immediately, flushes
punctuation-free text after a short idle fallback, and caps runaway buffers.

The short delay is also useful for Bionic and similar interfaces that apply
italics after initial rendering: a later OCR scan can classify action text
before it reaches speech.

## Diagnostics

The rotating JSON-lines log is stored at:

```text
%LOCALAPPDATA%\Nicole Screen Reader\reader-flow.log
```

Each scan records counts only—captured lines, filtered characters, new
characters, buffered characters, spoken characters, and unmatched scans. It
does not record captured text. The log rotates at approximately 1 MB and keeps
one backup.

## Known limitations

- Nicole sees pixels, not a game's accessibility tree or internal dialogue
  state.
- Text outside, behind, or already scrolled beyond the capture area is
  unavailable.
- OCR quality depends on font, contrast, scale, animation, and background.
- Speaker separation requires spatial layout, visible labels, quoted dialogue,
  or another rule that can be inferred from pixels.
- English OCR/TTS is the supported baseline. Japanese punctuation and compact
  text are tracked, but full Japanese use still requires Japanese Tesseract
  data and a compatible voice pipeline.
- Very rapid replacement of an entire dialogue panel can be rebaselined as a
  page change. Text already present in the first replacement capture is treated
  as baseline; additions from the next scan onward are tracked.

## Extension points

- Add OCR engines behind `capture_lines()`.
- Add role/layout strategies in `filter_lines()`.
- Add language-specific boundary strategies around `SENTENCE_END_RE` and
  `PlaybackBuffer._merge_fragment()`.
- Replace Kokoro behind `Speaker` while retaining the ready marker.
- Add optional text-bearing diagnostics only with an explicit privacy control.

Deterministic screen-sequence fixtures live in
`worker/fixtures/game_layout_sequences.json`; add a fixture whenever a real
layout reveals a new tracking failure.
