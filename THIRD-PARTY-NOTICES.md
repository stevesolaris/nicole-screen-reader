# Third-party notices

Nicole Screen Reader is an independent project. It is not affiliated with,
endorsed by, or sponsored by the maintainers of the software and models listed
below.

The Nicole Screen Reader source code is distributed under the MIT License. Its
dependencies and any separately downloaded model files remain subject to their
own licences. The dependency manifests and lockfiles in this repository record
the components used by a particular build.

## Kokoro

Nicole uses the `kokoro` inference library and the Kokoro-82M model. The
library and model weights are made available under the Apache License 2.0.

- Inference library: <https://github.com/hexgrad/kokoro>
- Model and model card: <https://huggingface.co/hexgrad/Kokoro-82M>
- Apache License 2.0: <https://www.apache.org/licenses/LICENSE-2.0>

The model may be downloaded separately when speech is first used. Kokoro and
Kokoro-82M are names of their respective upstream projects; their appearance
here is descriptive and does not imply endorsement.

## Tesseract OCR

Tesseract OCR is installed separately by the user and is distributed under the
Apache License 2.0.

- Project: <https://github.com/tesseract-ocr/tesseract>
- Licence: <https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE>

## Other dependencies

Nicole also uses Tauri and the Python and JavaScript packages declared in
`src-tauri/Cargo.toml`, `worker/requirements.txt`, and `package.json`. These
components retain their respective copyright notices and licences. In
particular, Kokoro's language-processing dependency chain may install eSpeak NG
components distributed under GPL terms. Anyone redistributing a bundled runtime
or installer is responsible for reviewing and satisfying the licences of the
exact dependency versions they distribute.

This notice is provided for practical attribution and is not legal advice.
