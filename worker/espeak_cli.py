"""Optional eSpeak NG pronunciation fallback without bundling GPL code.

Kokoro's English pipeline imports ``misaki.espeak``, which binds the GPL-3.0
``phonemizer`` package and ``espeak-ng.dll`` in-process. Nicole's distributed
build leaves both out. This module stands in for ``misaki.espeak``: when the
user has installed eSpeak NG themselves, unknown words are phonemised by
running ``espeak-ng.exe`` as a separate program. Without it, Kokoro logs a
warning and skips words that are missing from its dictionary.

The phoneme mapping below is adapted from misaki (Apache-2.0, hexgrad).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import types

ESPEAK_CANDIDATES = (
    r"C:\Program Files\eSpeak NG\espeak-ng.exe",
    r"C:\Program Files (x86)\eSpeak NG\espeak-ng.exe",
)


def find_espeak() -> str | None:
    found = next((path for path in ESPEAK_CANDIDATES if os.path.isfile(path)), None)
    return found or shutil.which("espeak-ng")


class EspeakFallback:
    E2M = sorted({
        'ʔˌn\u0329': 'ʔn', 'ʔn\u0329': 'ʔn',
        'a^ɪ': 'I', 'a^ʊ': 'W',
        'd^ʒ': 'ʤ',
        'e^ɪ': 'A', 'e': 'A',
        't^ʃ': 'ʧ',
        'ɔ^ɪ': 'Y',
        'ə^l': 'ᵊl',
        'ʲo': 'jo', 'ʲə': 'jə', 'ʲ': '',
        'ɚ': 'əɹ',
        'r': 'ɹ',
        'x': 'k', 'ç': 'k',
        'ɐ': 'ə',
        'ɬ': 'l',
        '\u0303': '',
    }.items(), key=lambda kv: -len(kv[0]))

    def __init__(self, british, version=None):
        self.exe = find_espeak()
        if not self.exe:
            raise RuntimeError("eSpeak NG is not installed")
        self.british = british
        self.version = version
        self.voice = "en-gb" if british else "en-us"

    def phonemize(self, text: str) -> str:
        result = subprocess.run(
            [self.exe, "-q", "--ipa", "--tie=^", "-v", self.voice, text],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        return re.sub(r"\s+", " ", result.stdout).strip()

    def __call__(self, token):
        try:
            ps = self.phonemize(token.text)
        except (OSError, subprocess.SubprocessError):
            return None, None
        if not ps:
            return None, None
        for old, new in type(self).E2M:
            ps = ps.replace(old, new)
        ps = re.sub(r'(\S)\u0329', r'ᵊ\1', ps).replace(chr(809), '')
        if self.british:
            ps = ps.replace('e^ə', 'ɛː')
            ps = ps.replace('iə', 'ɪə')
            ps = ps.replace('ə^ʊ', 'Q')
        else:
            ps = ps.replace('o^ʊ', 'O')
            ps = ps.replace('ɜːɹ', 'ɜɹ')
            ps = ps.replace('ɜː', 'ɜɹ')
            ps = ps.replace('ɪə', 'iə')
            ps = ps.replace('ː', '')
        ps = ps.replace('o', 'ɔ')
        if self.version != '2.0':
            ps = ps.replace('ɾ', 'T').replace('ʔ', 't')
        return ps.replace('^', ''), 2


class EspeakG2P:
    """Non-English languages need the bundled phonemizer, which Nicole omits."""

    def __init__(self, *args, **kwargs):
        raise RuntimeError("Only English voices are available in this build of Nicole")


def install_if_needed():
    """Register this module as ``misaki.espeak`` when phonemizer is absent."""
    if "misaki.espeak" in sys.modules:
        return
    try:
        import espeakng_loader  # noqa: F401
        import phonemizer  # noqa: F401
        return
    except ImportError:
        pass
    module = types.ModuleType("misaki.espeak")
    module.EspeakFallback = EspeakFallback
    module.EspeakG2P = EspeakG2P
    sys.modules["misaki.espeak"] = module
    import misaki

    misaki.espeak = module
