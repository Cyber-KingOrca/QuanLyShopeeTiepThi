"""Vietnamese Text-to-Speech engine (Edge-TTS primary, ElevenLabs optional, Windows SAPI fallback) + SRT builder."""

from __future__ import annotations

import asyncio
import math
import struct
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import httpx

from core.config import get_settings
from core.logger import get_logger
from core.schemas import CaptionCue


@dataclass
class TTSOutput:
    audio_path: Path
    subtitle_path: Path
    duration_seconds: float
    cues: List[CaptionCue]
    engine_used: str


def _format_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def write_srt(cues: List[CaptionCue], output_path: Path) -> None:
    lines: List[str] = []
    for cue in cues:
        lines.append(str(cue.index))
        lines.append(f"{_format_srt_ts(cue.start_sec)} --> {_format_srt_ts(cue.end_sec)}")
        lines.append(cue.text)
        lines.append("")
    output_path.write_text("\n".join(lines), encoding="utf-8")


def build_proportional_cues(
    text: str, total_duration: float, words_per_cue: int = 6
) -> List[CaptionCue]:
    """Split Vietnamese text into readable caption chunks proportioned across `total_duration`."""
    words = [w for w in text.strip().split() if w]
    if not words:
        return [CaptionCue(index=1, start_sec=0.0, end_sec=max(1.0, total_duration), text="")]

    chunks: List[List[str]] = []
    for i in range(0, len(words), words_per_cue):
        chunks.append(words[i : i + words_per_cue])

    total_chars = sum(sum(len(w) + 1 for w in chunk) for chunk in chunks) or 1
    cues: List[CaptionCue] = []
    cursor = 0.0
    for idx, chunk in enumerate(chunks, start=1):
        chunk_chars = sum(len(w) + 1 for w in chunk)
        seg_dur = total_duration * (chunk_chars / total_chars)
        end_t = total_duration if idx == len(chunks) else min(total_duration, cursor + seg_dur)
        cues.append(
            CaptionCue(
                index=idx,
                start_sec=round(cursor, 3),
                end_sec=round(max(cursor + 0.35, end_t), 3),
                text=" ".join(chunk),
            )
        )
        cursor = end_t
    return cues


def _group_word_events_to_cues(
    word_events: List[Tuple[float, float, str]],
    words_per_cue: int = 6,
) -> List[CaptionCue]:
    """Group fine-grained Edge-TTS WordBoundary events into readable subtitle pills."""
    if not word_events:
        return []
    cues: List[CaptionCue] = []
    idx = 1
    for i in range(0, len(word_events), words_per_cue):
        group = word_events[i : i + words_per_cue]
        start_s = group[0][0]
        end_s = max(start_s + 0.35, group[-1][1])
        text = " ".join(w[2] for w in group).strip()
        if text:
            cues.append(
                CaptionCue(
                    index=idx,
                    start_sec=round(start_s, 3),
                    end_sec=round(end_s, 3),
                    text=text,
                )
            )
            idx += 1
    return cues


class VietnameseTTSEngine:
    """Synthesizes natural Vietnamese voiceover and synchronized SRT captions."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = get_logger("VietnameseTTS")

    def synthesize(self, text: str, output_dir: Path) -> TTSOutput:
        output_dir.mkdir(parents=True, exist_ok=True)
        provider = self.settings.tts_provider
        srt_path = output_dir / "captions.srt"

        if provider == "elevenlabs" and self.settings.elevenlabs_api_key:
            try:
                mp3_path = output_dir / "voiceover.mp3"
                dur = self._synthesize_elevenlabs(text, mp3_path)
                cues = build_proportional_cues(text, dur)
                write_srt(cues, srt_path)
                return TTSOutput(mp3_path, srt_path, dur, cues, "elevenlabs")
            except Exception as exc:
                self.logger.warning("ElevenLabs lỗi (%s) -> chuyển sang Edge-TTS.", exc)

        if provider in {"edge", "elevenlabs"}:
            try:
                mp3_path = output_dir / "voiceover.mp3"
                dur, word_events = asyncio.run(self._synthesize_edge_tts(text, mp3_path))
                cues = _group_word_events_to_cues(word_events)
                if not cues:
                    cues = build_proportional_cues(text, dur)
                write_srt(cues, srt_path)
                self.logger.info(
                    "Edge-TTS thành công (%s, %.2fs, %d cues).",
                    self.settings.edge_tts_voice,
                    dur,
                    len(cues),
                )
                return TTSOutput(mp3_path, srt_path, dur, cues, "edge-tts")
            except Exception as exc:
                self.logger.warning("Edge-TTS không khả dụng (%s) -> chuyển sang Windows SAPI.", exc)

        wav_path = output_dir / "voiceover.wav"
        dur, engine_name = self._synthesize_sapi_or_cadence(text, wav_path)
        cues = build_proportional_cues(text, dur)
        write_srt(cues, srt_path)
        return TTSOutput(wav_path, srt_path, dur, cues, engine_name)

    async def _synthesize_edge_tts(
        self, text: str, mp3_path: Path
    ) -> Tuple[float, List[Tuple[float, float, str]]]:
        import edge_tts
        from moviepy import AudioFileClip

        communicate = edge_tts.Communicate(
            text=text,
            voice=self.settings.edge_tts_voice,
            rate=self.settings.edge_tts_rate,
        )
        word_events: List[Tuple[float, float, str]] = []
        audio_bytes = bytearray()

        async for chunk in communicate.stream():
            chunk_type = chunk.get("type")
            if chunk_type == "audio":
                audio_bytes.extend(chunk["data"])
            elif chunk_type in {"WordBoundary", "SentenceBoundary"}:
                offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                dur_sec = float(chunk.get("duration", 0)) / 10_000_000.0
                word_text = str(chunk.get("text", "")).strip()
                if word_text:
                    if chunk_type == "WordBoundary":
                        word_events.append((offset_sec, offset_sec + max(0.12, dur_sec), word_text))
                    else:
                        sub_words = word_text.split()
                        if sub_words:
                            step = max(0.15, dur_sec / len(sub_words))
                            for i, sw in enumerate(sub_words):
                                s_t = offset_sec + i * step
                                word_events.append((s_t, s_t + step, sw))

        if not audio_bytes:
            raise RuntimeError("Edge-TTS không trả về dữ liệu audio")

        mp3_path.write_bytes(bytes(audio_bytes))

        clip = AudioFileClip(str(mp3_path))
        duration = float(clip.duration)
        clip.close()
        return duration, word_events

    def _synthesize_elevenlabs(self, text: str, mp3_path: Path) -> float:
        from moviepy import AudioFileClip

        voice_id = self.settings.elevenlabs_voice_id or "21m00Tcm4TlvDq8ikWAM"
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                url,
                headers={
                    "xi-api-key": self.settings.elevenlabs_api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "text": text,
                    "model_id": "eleven_multilingual_v2",
                    "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
                },
            )
            resp.raise_for_status()
            mp3_path.write_bytes(resp.content)

        clip = AudioFileClip(str(mp3_path))
        duration = float(clip.duration)
        clip.close()
        return duration

    def _synthesize_sapi_or_cadence(self, text: str, wav_path: Path) -> Tuple[float, str]:
        """Use Windows System.Speech offline TTS if available; otherwise synthesize clean cadence WAV."""
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$synth.SetOutputToWaveFile('{str(wav_path).replace(chr(39), chr(39)*2)}'); "
            f"$synth.Speak('{text.replace(chr(39), chr(39)*2)}'); "
            "$synth.Dispose()"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 2048:
                with wave.open(str(wav_path), "rb") as wf:
                    dur = wf.getnframes() / float(wf.getframerate() or 22050)
                if dur >= 4.0:
                    return dur, "windows-sapi"
        except Exception as exc:
            self.logger.warning("Windows SAPI fallback không chạy được: %s", exc)

        # Pure-Python fallback cadence WAV matching ~4 words/sec speaking duration
        word_count = max(18, len(text.split()))
        duration = max(16.0, min(38.0, word_count / 3.4))
        sample_rate = 22050
        total_frames = int(duration * sample_rate)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = bytearray()
            for i in range(total_frames):
                t = i / sample_rate
                envelope = 0.25 * (0.5 + 0.5 * math.sin(2.0 * math.pi * 2.5 * t))
                sample = int(32767 * envelope * 0.12 * math.sin(2.0 * math.pi * 220.0 * t))
                frames.extend(struct.pack("<h", sample))
            wf.writeframes(bytes(frames))
        return duration, "offline-cadence"
