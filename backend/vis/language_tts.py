"""
DR-VIS Multilingual Detection, Speech-to-Text (STT), & Text-to-Speech (TTS)
===========================================================================
Supports English (`en`), Hindi (`hi`), and Hinglish (`hi-Latn`) cleanly via an
extensible locale registry. Reuses `WhisperAgent` cleanly for server-side audio STT.
"""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Optional, Tuple

from domain.agents.whisper_agent import WhisperAgent
from vis.security import check_voice_prompt_injection, mask_sensitive_for_speech

MAX_VOICE_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB cap
ALLOWED_AUDIO_EXTENSIONS: FrozenSet[str] = frozenset({".wav", ".mp3", ".webm", ".m4a", ".ogg", ".flac"})

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_WORD_RE = re.compile(r"[a-zA-Z]+")

_HINGLISH_LEXICON: FrozenSet[str] = frozenset({
    "mera",
    "mere",
    "meri",
    "paisa",
    "paise",
    "kat",
    "gaya",
    "gaye",
    "hua",
    "hui",
    "dhokha",
    "thagi",
    "madad",
    "madat",
    "shikayat",
    "darj",
    "karna",
    "karo",
    "kijiye",
    "batao",
    "bataiye",
    "chahiye",
    "khata",
    "rukhao",
    "rukwao",
    "kholdo",
    "dikhao",
    "bhejo",
    "kahan",
    "kaise",
    "jaldi",
    "bachao",
    "turant",
    "hain",
    "hai",
    "nahi",
    "kripya",
    "samjhao",
})


@dataclass(frozen=True)
class LanguageProfile:
    code: str
    display_name: str
    voice_id: str
    bcp47_locale: str


SUPPORTED_LANGUAGES: Dict[str, LanguageProfile] = {
    "en": LanguageProfile(
        code="en",
        display_name="English",
        voice_id="dr-en-IN-neutral",
        bcp47_locale="en-IN",
    ),
    "hi": LanguageProfile(
        code="hi",
        display_name="Hindi",
        voice_id="dr-hi-IN-swara",
        bcp47_locale="hi-IN",
    ),
    "hi-Latn": LanguageProfile(
        code="hi-Latn",
        display_name="Hinglish",
        voice_id="dr-hinglish-IN-neutral",
        bcp47_locale="hi-IN",
    ),
}


def register_language_profile(profile: LanguageProfile) -> None:
    """Extensible hook to register additional multilingual language packs."""
    SUPPORTED_LANGUAGES[profile.code] = profile


def normalize_language_code(code: Optional[str]) -> str:
    raw = str(code or "").strip()
    if raw in SUPPORTED_LANGUAGES:
        return raw
    low = raw.lower()
    if low in {"hi", "hindi", "hi-in"}:
        return "hi"
    if low in {"hi-latn", "hinglish"}:
        return "hi-Latn"
    return "en"


def detect_language(text: str, preferred_language: Optional[str] = None) -> Tuple[str, float]:
    """
    Deterministic language detector for English (`en`), Hindi Devanagari (`hi`),
    and Hinglish (`hi-Latn`), falling back gracefully to valid `preferred_language`.
    """
    sample = str(text or "").strip()
    if not sample:
        return normalize_language_code(preferred_language), 0.70

    dev_chars = len(_DEVANAGARI_RE.findall(sample))
    if dev_chars >= 2:
        return "hi", 0.96

    words = {w.lower() for w in _WORD_RE.findall(sample)}
    hinglish_hits = len(words.intersection(_HINGLISH_LEXICON))
    if hinglish_hits >= 2:
        return "hi-Latn", 0.92
    if hinglish_hits == 1 and (
        len(words) <= 6 or normalize_language_code(preferred_language) == "hi-Latn"
    ):
        return "hi-Latn", 0.84

    if preferred_language and normalize_language_code(preferred_language) in SUPPORTED_LANGUAGES:
        pref = normalize_language_code(preferred_language)
        if not words:
            return pref, 0.75

    return "en", 0.91


class STTService:
    """Speech-to-Text adapter delegating to existing `WhisperAgent` safely."""

    @classmethod
    async def transcribe_audio_bytes(
        cls,
        *,
        filename: str,
        audio_bytes: bytes,
    ) -> Dict[str, Any]:
        ext = os.path.splitext(str(filename or "audio.webm"))[1].lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            raise ValueError(f"Unsupported audio format '{ext}'. Allowed: {sorted(ALLOWED_AUDIO_EXTENSIONS)}")
        if not audio_bytes:
            raise ValueError("Uploaded audio payload is empty.")
        if len(audio_bytes) > MAX_VOICE_AUDIO_BYTES:
            raise ValueError(f"Audio payload exceeds maximum allowed size ({MAX_VOICE_AUDIO_BYTES} bytes).")

        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name

            result = await WhisperAgent().execute({"text": tmp_path})
            if "error" in result and not result.get("transcript"):
                raise RuntimeError(str(result["error"]))

            raw_transcript = str(result.get("transcript") or "").strip()
            flagged, reason, sanitized = check_voice_prompt_injection(raw_transcript)
            lang, lang_conf = detect_language(sanitized)

            return {
                "transcript_masked": mask_sensitive_for_speech(sanitized),
                "sanitized_transcript": sanitized,
                "detected_language": lang,
                "language_confidence": lang_conf,
                "prompt_injection_flagged": flagged,
                "injection_reason": reason,
                "stt_source": result.get("source", "whisper"),
            }
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass


class TTSService:
    """Text-to-Speech preparation adapter enforcing spoken PII masking."""

    @classmethod
    def prepare_speech_payload(cls, *, text: str, language: str) -> Dict[str, Any]:
        norm_lang = normalize_language_code(language)
        profile = SUPPORTED_LANGUAGES.get(norm_lang, SUPPORTED_LANGUAGES["en"])
        spoken_safe = mask_sensitive_for_speech(text)
        return {
            "text_for_speech": spoken_safe,
            "language": profile.code,
            "bcp47_locale": profile.bcp47_locale,
            "voice_profile": profile.voice_id,
            "masked": True,
            "synthesis_mode": "web_speech_or_client_tts",
        }
