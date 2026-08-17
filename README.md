# Nicole Screen Reader

[![Join the Nicole community on Discord](https://img.shields.io/badge/Discord-Join%20the%20Nicole%20community-5865F2?logo=discord&logoColor=white)](https://discord.gg/9TtZVB5eTb)

> **Beta:** Nicole is tested primarily with English, incrementally rendered
> dialogue. Screen OCR varies by game, font, animation, background, and layout.

Nicole Screen Reader watches a selected part of the screen, extracts visible text with Tesseract OCR, filters unwanted talkers and action text, and reads only new dialogue through Kokoro.

Everything runs locally. The reader does not inject code into the application being watched.

## Credits

- **Lead programmer:** Miss Cody Maitland
- **Original concept and project direction:** Steve Maitland

## Quick start

1. Install Tesseract using the instructions below.
2. Open `Nicole Screen Reader.exe`.
3. Select the display containing the conversation.
4. Press **Draw capture area**.
5. Move and resize the purple frame over the conversation, then press **Use this area**.
6. Choose the speaker area and voice profile.
7. Press **Test OCR once**. Confirm that the wanted dialogue appears under **FILTERED SPEECH**.
8. Press **Start reader**.

The first voice response may take longer while Kokoro loads. The reader immediately snapshots the text already visible on screen for its baseline before loading OCR or the voice model, then speaks only dialogue added afterwards.

New OCR text is buffered until a sentence-ending mark appears. Overlapping OCR updates are reconciled instead of repeated, small incremental updates accumulate rather than being discarded, and replaced or auto-scrolled panels rebaseline immediately. Compact text without spaces uses character-aware matching, including Japanese sentence punctuation. Text without sentence punctuation is spoken after a short pause, so it is not left waiting indefinitely.

## Installing Tesseract on Windows

Tesseract is the OCR engine that turns screen pixels into text. It must be installed separately.

1. Download a current Windows installer from the [UB Mannheim Tesseract builds](https://github.com/UB-Mannheim/tesseract/wiki).
2. Run the installer.
3. The recommended installation folder is:

   ```text
   C:\Program Files\Tesseract-OCR
   ```

4. Keep the English language data selected during installation.
5. Restart Nicole Screen Reader if it was open during installation.

Nicole Screen Reader automatically checks these common locations:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
C:\Program Files (x86)\Tesseract-OCR\tesseract.exe
%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe
```

## Pointing the reader to a custom Tesseract location

If Tesseract was installed somewhere else:

1. Find `tesseract.exe` in File Explorer.
2. Hold **Shift**, right-click `tesseract.exe`, and choose **Copy as path**.
3. In Nicole Screen Reader, scroll to **4. Voice and output**.
4. Paste the full path into **Tesseract command**. Remove surrounding quotation marks if Windows included them.
5. Press **Save settings**.
6. Press **Test OCR once**.

Example:

```text
D:\Apps\Tesseract-OCR\tesseract.exe
```

Entering only `tesseract` also works when the Tesseract installation directory has been added to the Windows `PATH` environment variable.

### Check the installation manually

Open PowerShell and run:

```powershell
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --version
```

If the installation is working, the first line reports a Tesseract version. If Nicole reports that Tesseract cannot be found, use the full executable path in **Tesseract command** instead of relying on `PATH`.

## Choosing and filtering speech

- **Speaker area** can use the whole capture region or only its left/right portion.
- **Side split (%)** controls where the left and right portions divide.
- **Exclude talker / label** removes lines matching a particular speaker label.
- **Remove italic spans** strips Markdown italic markers.
- **Drop entirely italic/action text** removes visually slanted narrative lines.
- **Drop bracketed stage directions** removes bracketed actions.
- **Dialogue mode** speaks quoted text only and can help with layouts that clearly quote dialogue.
- Voice profile buttons switch between the saved Kokoro voices.

Use **Test OCR once** after changing the capture area or filters. Its diagnostic output shows what will be spoken and lists the detected OCR lines.

## Compatibility and limitations

Nicole reads visible pixels rather than integrating with a particular game.
This makes it broadly useful, but not universal. High-contrast, stable dialogue
inside a fixed panel works best. Text that is clipped, covered, animated during
capture, or already scrolled away cannot be recovered. Speaker filtering works
only when a useful visual rule exists, such as a side, label, italic style,
brackets, or quotation marks.

The current language baseline is English. Compact text and Japanese sentence
punctuation are tracked correctly, but full Japanese reading also requires
Japanese Tesseract language data and a compatible TTS pipeline.

## Stopping and closing

Press **Stop reader** to stop scanning. Closing the main window also stops the background Python reader and exits the application.

## Developer setup

Requirements: Python 3.10 or newer, Node.js/npm, Rust, and the Tauri prerequisites for Windows.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r worker\requirements.txt
npm install
npm run tauri dev
```

Architecture, diagnostic events, extension points, and the reasons behind the
buffering safeguards are documented in [Developer field notes](FIELD_NOTES.md).

Build the standalone executable with:

```powershell
npm run tauri -- build --no-bundle
```

## Privacy

Screen capture, OCR, filtering, and speech generation are local. Nicole Screen Reader itself contains no remote service calls. Kokoro may download its model the first time it is used if that model is not already cached.

## Licence and independence

Nicole Screen Reader is independent software and is not affiliated with or
endorsed by Kokoro, Tesseract, Tauri, or their maintainers.

Nicole's source code is available under the [MIT License](LICENSE), which
permits use, modification, redistribution, and commercial use subject to its
copyright-notice requirement. The software is provided **as is**, without
warranty. Third-party libraries, tools, and model files remain subject to their
own licences; see [Third-party notices](THIRD-PARTY-NOTICES.md).

This repository distributes Nicole's source and build instructions. Users who
create or redistribute bundled installers are responsible for reviewing the
licences of the exact third-party components they include.
