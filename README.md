# Nicole Screen Reader

Nicole Screen Reader watches a selected part of the screen, extracts visible text with Tesseract OCR, filters unwanted talkers and action text, and reads only new dialogue through Kokoro.

Everything runs locally. The reader does not inject code into the application being watched.

## Credits

- **Lead programmer:** Miss Cody Maitland
- **Original concept and project direction:** Steve Maitland

## Quick start

1. Run the **Nicole Screen Reader** installer. Tesseract OCR and the Kokoro voices are included, so nothing else is required.
2. Open **Nicole Screen Reader** from the Start menu.
3. Select the display containing the conversation.
4. Press **Draw capture area**.
5. Move and resize the purple frame over the conversation, then press **Use this area**.
6. Choose the speaker area and voice profile.
7. Press **Test OCR once**. Confirm that the wanted dialogue appears under **FILTERED SPEECH**.
8. Press **Start reader**.

The first voice response may take longer while Kokoro loads. The reader establishes the text already visible on screen as its baseline and speaks only dialogue added afterwards.

## Better pronunciation of names (optional: eSpeak NG)

Kokoro reads words from its own dictionary. Made-up names, such as game characters and places, are not in it and are skipped. Installing **eSpeak NG** lets Nicole pronounce those words too.

eSpeak NG is licensed under the GPL, so Nicole does not include it. To add it yourself:

1. Download the latest `espeak-ng.msi` from the [eSpeak NG releases page](https://github.com/espeak-ng/espeak-ng/releases).
2. Run the installer with its default folder (`C:\Program Files\eSpeak NG`).
3. Restart Nicole Screen Reader.

Nicole finds eSpeak NG automatically in that folder or on the Windows `PATH`. Nothing else needs configuring.

## Using a different Tesseract

Nicole uses its bundled Tesseract unless you enter a different one. To use your own installation, for example one with extra language data:

1. Find `tesseract.exe` in File Explorer.
2. Hold **Shift**, right-click `tesseract.exe`, and choose **Copy as path**.
3. In Nicole Screen Reader, scroll to **4. Voice and output**.
4. Paste the full path into **Tesseract command**. Remove surrounding quotation marks if Windows included them.
5. Press **Save settings**.
6. Press **Test OCR once**.

## Choosing and filtering speech

- **Speaker area** can use the whole capture region or only its left/right portion.
- **Side split (%)** controls where the left and right portions divide. Each line is judged by where it starts, so in chat apps where your own messages are indented bubbles, choose **Left side only** with a split of about 10% to read replies but never your messages.
- Text that appears above lines already read (for example when scrolling back through history) is never spoken; only new lines below are read.
- **Exclude talker / label** removes lines matching a particular speaker label.
- **Remove italic spans** strips Markdown italic markers.
- **Drop entirely italic/action text** removes visually slanted narrative lines.
- **Drop bracketed stage directions** removes bracketed actions.
- **Dialogue mode** speaks quoted text only and can help with layouts that clearly quote dialogue.
- Voice profile buttons switch between the saved Kokoro voices.

Use **Test OCR once** after changing the capture area or filters. Its diagnostic output shows what will be spoken and lists the detected OCR lines.

## Stopping and closing

Press **Stop reader** to stop scanning. Closing the main window also stops the background Python reader and exits the application.

## Developer setup

Requirements: Python 3.12, Node.js/npm, Rust, the Tauri prerequisites for Windows, and Tesseract installed in `C:\Program Files\Tesseract-OCR` (the release build copies it).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r worker\requirements.txt pyinstaller
npm install
npm run tauri dev
```

Development builds run `worker\reader_worker.py` with the `.venv` Python, so worker edits apply immediately.

## Building a release

Release builds never use the PC's Python. They run a frozen copy of the worker shipped inside the app, together with Tesseract and the Kokoro model.

1. Gather the dependencies into `src-tauri\resources` (several minutes, about 1 GB):

   ```powershell
   .venv\Scripts\python tools\bundle_dependencies.py
   ```

   Pass `--tesseract <folder>` if Tesseract is installed elsewhere. GPL components (phonemizer, eSpeak NG) are excluded, and the script stops if any appear in the build.

2. Build the installer:

   ```powershell
   npm run tauri build
   ```

   The installer is written to `src-tauri\target\release\bundle\nsis\`.

Licence texts for everything redistributed are installed in the app's `licenses` folder.

## Privacy

Screen capture, OCR, filtering, and speech generation are local. Nicole Screen Reader itself contains no remote service calls. The Kokoro model and voices ship with the app, so nothing is downloaded.
