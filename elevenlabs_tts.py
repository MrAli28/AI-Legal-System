"""Simple ElevenLabs TTS helper using the `requests` library.

Provides:
- `get_voices(api_key)` to list available voices (helpful to pick a voice_id)
- `speak_urdu(text, output_path='output.mp3', ...)` to synthesize Roman Urdu/Urdu

Notes:
- This uses the ElevenLabs REST API. You should set `api_key` to your ElevenLabs
  key (placeholder below). For best results pick a `voice_id` from your account via
  `get_voices()` and pass it to `speak_urdu()`.
"""
from __future__ import annotations

import json
from typing import Any, Optional, List, Union
import re
import os
import tempfile

import requests

# Placeholder API key (as requested)
api_key = "sk_1fc653a3f86d1f44887c8bcca03dde17161016715ff6cac3"


def get_voices(key: str) -> Any:
    """Return the JSON response for available voices in the ElevenLabs account.

    Calls GET /v1/voices and returns the parsed JSON. This can help you choose
    a `voice_id` to pass to `speak_urdu()`.
    """
    url = "https://api.elevenlabs.io/v1/voices"
    headers = {"xi-api-key": key}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def speak_urdu(
    text: str,
    output_path: str = "output.mp3",
    api_key: str = api_key,
    voice_id: Optional[str] = None,
    model: str = "eleven_multilingual_v2",
    stability: float = 0.5,
    similarity_boost: float = 0.75,
    max_chars: int = 3500,
    return_parts: bool = True,
) -> Union[str, List[str]]:
    """Synthesize `text` (Roman Urdu or Urdu) and save to `output_path`.

    Parameters:
    - text: Roman Urdu string (e.g., "Assalam-o-Alaikum, kaise hain aap?")
    - output_path: path to write the MP3 audio
    - api_key: ElevenLabs API key (defaults to the placeholder above)
    - voice_id: optional voice identifier. If omitted, this function will try to
      auto-select the first available voice from your account.
    - model: model name to request (use `eleven_multilingual_v2` for Urdu/Roman Urdu)
    - stability / similarity_boost: ElevenLabs voice settings for quality control

    Returns the `output_path` on success. Raises `RuntimeError` on API failure.
    """
    if not api_key:
        raise RuntimeError("ElevenLabs API key is required")

    def contains_urdu(s: str) -> bool:
        # Broad Arabic-script ranges (covers Urdu/Persian/Arabic variants)
        return bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]", s))

    def clean_text_preserve_unicode(s: str) -> str:
        # Remove C0 control chars but keep all Unicode characters (including Urdu)
        # Keep common whitespace and punctuation.
        return re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", s)

    def split_into_chunks(s: str, max_len: int) -> List[str]:
        # Split by sentence-ending punctuation but keep punctuation attached.
        # Urdu full stop: '۔' (U+06D4), Urdu question: '؟' (U+061F)
        pieces = re.split(r"(?<=[\.\!\?\u06D4\u061F])\s+", s)
        out: List[str] = []
        cur = []
        cur_len = 0
        for p in pieces:
            p = p.strip()
            if not p:
                continue
            plen = len(p)
            if cur_len + plen + (1 if cur else 0) <= max_len:
                cur.append(p)
                cur_len += plen + (1 if cur else 0)
            else:
                if cur:
                    out.append(" ".join(cur))
                # If single piece longer than max_len, force-split
                if plen > max_len:
                    # naive chunking on characters while preserving approximate sentence boundaries
                    start = 0
                    while start < plen:
                        out.append(p[start : start + max_len])
                        start += max_len
                    cur = []
                    cur_len = 0
                else:
                    cur = [p]
                    cur_len = plen
        if cur:
            out.append(" ".join(cur))
        return out

    # Auto-select a voice if none supplied
    if not voice_id:
        try:
            voices_json = get_voices(api_key)
            # The API may return a dict with a 'voices' list or a direct list.
            candidates = None
            if isinstance(voices_json, dict):
                candidates = voices_json.get("voices") or voices_json.get("data")
            if candidates is None and isinstance(voices_json, list):
                candidates = voices_json

            if not candidates:
                raise RuntimeError("No voices found in ElevenLabs account; please set voice_id explicitly.")

            # Try common keys to find an id
            first = candidates[0]
            voice_id = first.get("voice_id") or first.get("id") or first.get("voice") or first.get("name")
            if not voice_id:
                raise RuntimeError("Unable to determine a voice_id from voices response; set voice_id explicitly.")
        except requests.HTTPError as e:
            raise RuntimeError(f"Failed to list voices: {e} - {getattr(e.response, 'text', '')}")
        except Exception as e:
            raise RuntimeError(f"Failed to auto-select voice_id: {e}")

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"

    # Prepare text, keep Unicode (Urdu) characters intact
    text_clean = clean_text_preserve_unicode(text or "").strip()
    if not text_clean:
        raise RuntimeError("No text provided for TTS")

    is_urdu = contains_urdu(text_clean)

    # Split into safe chunks that keep sentences together where possible
    chunks = split_into_chunks(text_clean, max_chars)

    # Prepare file naming
    base, ext = os.path.splitext(output_path)
    if not ext:
        ext = ".mp3"

    out_files: List[str] = []

    for idx, chunk in enumerate(chunks, start=1):
        headers = {
            "xi-api-key": api_key,
            # ensure server sees UTF-8 JSON bytes
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "audio/mpeg",
        }
        if is_urdu:
            # Hint language for multilingual model; some APIs may accept this.
            # Also set Accept-Language header as a hint for upstream processing.
            headers["Accept-Language"] = "ur"

        payload = {
            "text": chunk,
            "model_id": model,
            "voice_settings": {"stability": float(stability), "similarity_boost": float(similarity_boost)},
        }

        # Add language hint inside voice_settings where supported
        if is_urdu:
            payload["voice_settings"]["language"] = "ur"

        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        resp = requests.post(url, headers=headers, data=data_bytes, stream=True, timeout=120)

        if not resp.ok:
            body = resp.text
            raise RuntimeError(f"ElevenLabs TTS request failed ({resp.status_code}): {body}")

        # Write streamed audio to a chunk file
        out_path = f"{base}.part{idx}{ext}"
        with open(out_path, "wb") as fh:
            for part in resp.iter_content(chunk_size=8192):
                if part:
                    fh.write(part)

        out_files.append(out_path)

    # If single chunk and caller prefers simple path, return single file
    if len(out_files) == 1:
        single = out_files[0]
        # Optionally rename/move to requested output_path if names differ
        if single != output_path and not return_parts:
            try:
                os.replace(single, output_path)
                return output_path
            except Exception:
                return single
        return single if return_parts else output_path

    # Multiple chunk files - return list (or optionally implement concatenation externally)
    return out_files


if __name__ == "__main__":
    # Simple CLI usage: python elevenlabs_tts.py "Assalam-o-Alaikum"
    import sys

    if len(sys.argv) < 2:
        print("Usage: python elevenlabs_tts.py 'Roman Urdu text here'")
        raise SystemExit(1)

    txt = sys.argv[1]
    out = "output.mp3"
    try:
        result = speak_urdu(txt, output_path=out)
        if isinstance(result, list):
            print("Saved synthesized speech parts:")
            for p in result:
                print(" - ", p)
        else:
            print(f"Saved synthesized speech to: {result}")
    except Exception as e:
        print(f"Error: {e}")
