"""Automated 9:16 vertical short-video producer using Pillow + FFmpeg filter_complex + MoviePy."""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import struct
import subprocess
import textwrap
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import httpx
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from core.logger import get_logger
from core.schemas import CaptionCue, ContentScriptResult, ProductScoutPayload

# Ensure MoviePy & subprocess always find FFmpeg binary even when not on system PATH
_FFMPEG_EXE = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
os.environ.setdefault("IMAGEIO_FFMPEG_EXE", _FFMPEG_EXE)

from moviepy import AudioFileClip  # noqa: E402


VIDEO_W = 1080
VIDEO_H = 1920
FPS = 30


@dataclass(frozen=True)
class TemplatePreset:
    name: str
    motion_mode: str  # zoom_in | pan_right | zoom_out
    accent_rgb: Tuple[int, int, int]
    bg_top_rgb: Tuple[int, int, int]
    bg_bottom_rgb: Tuple[int, int, int]
    speed_factor: float
    color_warmth: float


TEMPLATE_PRESETS: List[TemplatePreset] = [
    TemplatePreset(
        name="warm_zoom_in",
        motion_mode="zoom_in",
        accent_rgb=(238, 77, 45),  # Shopee Orange
        bg_top_rgb=(24, 24, 38),
        bg_bottom_rgb=(68, 28, 22),
        speed_factor=1.02,
        color_warmth=1.05,
    ),
    TemplatePreset(
        name="cool_pan_right",
        motion_mode="pan_right",
        accent_rgb=(0, 184, 148),
        bg_top_rgb=(15, 32, 48),
        bg_bottom_rgb=(22, 58, 74),
        speed_factor=1.03,
        color_warmth=0.98,
    ),
    TemplatePreset(
        name="vibrant_zoom_out",
        motion_mode="zoom_out",
        accent_rgb=(243, 156, 18),
        bg_top_rgb=(36, 18, 54),
        bg_bottom_rgb=(76, 26, 62),
        speed_factor=1.01,
        color_warmth=1.03,
    ),
]


def _load_vn_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\tahoma.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _create_gradient_canvas(
    width: int, height: int, top_rgb: Tuple[int, int, int], bottom_rgb: Tuple[int, int, int]
) -> Image.Image:
    base = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(base)
    for y in range(height):
        ratio = y / max(1, height - 1)
        r = int(top_rgb[0] + (bottom_rgb[0] - top_rgb[0]) * ratio)
        g = int(top_rgb[1] + (bottom_rgb[1] - top_rgb[1]) * ratio)
        b = int(top_rgb[2] + (bottom_rgb[2] - top_rgb[2]) * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    return base


def _generate_royalty_free_bgm(bgm_path: Path, duration_sec: float) -> Path:
    """Procedurally generate a gentle stereo ambient chord bed (no copyright risk)."""
    sample_rate = 44100
    total_frames = int((duration_sec + 0.5) * sample_rate)
    # Warm lo-fi progression: Cmaj7 -> Am7 -> Fmaj7 -> G6
    chords = [
        (261.63, 329.63, 392.00, 493.88),
        (220.00, 261.63, 329.63, 392.00),
        (174.61, 220.00, 261.63, 329.63),
        (196.00, 246.94, 293.66, 329.63),
    ]
    chord_len = max(2.0, duration_sec / 4.0)

    with wave.open(str(bgm_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        chunk_size = 44100
        for start in range(0, total_frames, chunk_size):
            end = min(total_frames, start + chunk_size)
            buf = bytearray()
            for idx in range(start, end):
                t = idx / sample_rate
                chord_idx = int(t / chord_len) % len(chords)
                local_t = t % chord_len
                env = min(1.0, local_t / 0.25) * min(1.0, (chord_len - local_t) / 0.25 + 0.35)
                fade_global = min(1.0, t / 0.6) * min(1.0, max(0.0, (duration_sec - t) / 0.8))

                notes = chords[chord_idx]
                val_l = sum(math.sin(2.0 * math.pi * f * t) for f in notes) / len(notes)
                val_r = sum(math.sin(2.0 * math.pi * f * t + 0.12) for f in notes) / len(notes)
                amp = 32767 * 0.22 * env * max(0.15, fade_global)
                buf.extend(struct.pack("<hh", int(amp * val_l), int(amp * val_r)))
            wf.writeframes(bytes(buf))

    return bgm_path


class VideoEditor:
    """Builds anti-duplicate 9:16 Shopee Affiliate videos with dynamic captions and BGM."""

    def __init__(self) -> None:
        self.logger = get_logger("VideoEditor")

    def select_template_variant(self, product_id: str, variant_seed: int = 0) -> TemplatePreset:
        digest = int(hashlib.md5(f"{product_id}:{variant_seed}".encode("utf-8")).hexdigest(), 16)
        return TEMPLATE_PRESETS[digest % len(TEMPLATE_PRESETS)]

    def render_short_video(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
        audio_path: Path,
        cues: List[CaptionCue],
        output_dir: Path,
        variant_seed: int = 0,
    ) -> Dict[str, str | float]:
        output_dir.mkdir(parents=True, exist_ok=True)
        slides_dir = output_dir / "slides"
        overlays_dir = output_dir / "overlays"
        slides_dir.mkdir(parents=True, exist_ok=True)
        overlays_dir.mkdir(parents=True, exist_ok=True)

        preset = self.select_template_variant(product.product_id, variant_seed)
        self.logger.info(
            "Dựng video 9:16 cho [%s] với template [%s]...",
            product.showcase_code,
            preset.name,
        )

        # 1. Probe voiceover duration & ensure total duration stays in 14s - 45s window (15s target for Google Flow)
        voice_clip = AudioFileClip(str(audio_path))
        raw_dur = float(voice_clip.duration)
        voice_clip.close()
        target_dur = max(14.5, min(44.5, raw_dur + 0.6))

        # 2. Load local/remote product photos (auto-fetching Openverse photos if < 4), then compose 4 full-bleed 9:16 scenes
        downloaded_imgs = self._load_product_images(product, slides_dir)
        slide_paths = self._build_showcase_slides(
            product=product,
            script=script,
            preset=preset,
            downloaded_imgs=downloaded_imgs,
            slides_dir=slides_dir,
        )

        # 3. Render cropped Vietnamese RGBA overlays (Header Hook, Showcase Badge, Dynamic Captions)
        badge_png = overlays_dir / "badge.png"
        badge_pos = self._render_persistent_badge(product, preset, badge_png)

        hook_png = overlays_dir / "hook_banner.png"
        hook_pos = self._render_hook_banner(script.hook_text, preset, hook_png)
        hook_dur = min(3.8, target_dur * 0.25)

        caption_entries: List[Tuple[Path, Tuple[int, int], float, float]] = []
        for cue in cues:
            cue_start = max(0.0, min(target_dur - 0.3, cue.start_sec))
            cue_end = min(target_dur, max(cue_start + 0.3, cue.end_sec))
            if (cue_end - cue_start) <= 0.1 or not cue.text.strip():
                continue
            cap_png = overlays_dir / f"caption_{cue.index:03d}.png"
            cap_pos = self._render_caption_pill(cue.text, preset, cap_png)
            caption_entries.append((cap_png, cap_pos, cue_start, cue_end))

        # 4. Generate royalty-free procedural BGM WAV
        bgm_path = _generate_royalty_free_bgm(output_dir / "bgm_ambient.wav", target_dur)

        # 5. Build native FFmpeg filter_complex_script for fast 1080x1920 30fps H.264/AAC encoding
        video_out = output_dir / "output_9x16.mp4"
        thumb_out = output_dir / "thumbnail.jpg"
        Image.open(slide_paths[0]).convert("RGB").save(thumb_out, quality=92)

        n_slides = len(slide_paths)
        slide_dur = target_dur / n_slides
        slide_frames = max(1, int(round(slide_dur * FPS)))

        cmd: List[str] = [_FFMPEG_EXE, "-y"]
        filter_lines: List[str] = []

        for idx, s_path in enumerate(slide_paths):
            if preset.motion_mode == "pan_right":
                cmd.extend(["-loop", "1", "-framerate", str(FPS), "-t", f"{slide_dur:.3f}", "-i", str(s_path)])
                if idx % 2 == 0:
                    x_expr = f"(in_w-out_w)*min(1,t/{slide_dur:.3f})"
                else:
                    x_expr = f"(in_w-out_w)*max(0,1-t/{slide_dur:.3f})"
                filter_lines.append(
                    f"[{idx}:v]scale=1188:2112,crop={VIDEO_W}:{VIDEO_H}:x='{x_expr}':y='(in_h-out_h)/2',setsar=1,format=rgba[s{idx}];"
                )
            elif preset.motion_mode == "zoom_out":
                cmd.extend(["-i", str(s_path)])
                filter_lines.append(
                    f"[{idx}:v]scale=1200:2134,zoompan=z='1.08-0.08*on/{slide_frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={slide_frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS},setsar=1,format=rgba[s{idx}];"
                )
            else:
                cmd.extend(["-i", str(s_path)])
                filter_lines.append(
                    f"[{idx}:v]scale=1200:2134,zoompan=z='1.0+0.08*on/{slide_frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={slide_frames}:s={VIDEO_W}x{VIDEO_H}:fps={FPS},setsar=1,format=rgba[s{idx}];"
                )

        # Input indices for overlays & audio
        badge_idx = n_slides
        cmd.extend(["-i", str(badge_png)])
        hook_idx = n_slides + 1
        cmd.extend(["-i", str(hook_png)])

        cap_start_idx = n_slides + 2
        for cap_png, _pos, _s, _e in caption_entries:
            cmd.extend(["-i", str(cap_png)])

        voice_idx = cap_start_idx + len(caption_entries)
        cmd.extend(["-i", str(audio_path)])
        bgm_idx = voice_idx + 1
        cmd.extend(["-i", str(bgm_path)])

        concat_inputs = "".join(f"[s{i}]" for i in range(n_slides))
        filter_lines.append(f"{concat_inputs}concat=n={n_slides}:v=1:a=0[base];")
        filter_lines.append(f"[base][{badge_idx}:v]overlay={badge_pos[0]}:{badge_pos[1]}[v_b];")
        filter_lines.append(
            f"[v_b][{hook_idx}:v]overlay={hook_pos[0]}:{hook_pos[1]}:enable='between(t,0,{hook_dur:.3f})'[v_h];"
        )

        prev_label = "v_h"
        for k, (_cap_png, cap_pos, c_start, c_end) in enumerate(caption_entries):
            in_idx = cap_start_idx + k
            next_label = f"v_c{k}"
            filter_lines.append(
                f"[{prev_label}][{in_idx}:v]overlay={cap_pos[0]}:{cap_pos[1]}:enable='between(t,{c_start:.3f},{c_end:.3f})'[{next_label}];"
            )
            prev_label = next_label

        filter_lines.append(f"[{prev_label}]format=yuv420p[vout];")
        filter_lines.append(
            f"[{voice_idx}:a]adelay=150:all=1,volume=1.0[va];"
            f"[{bgm_idx}:a]volume=0.12[ba];"
            f"[va][ba]amix=inputs=2:duration=longest:dropout_transition=2[aout]"
        )

        filter_script_text = "\n".join(filter_lines)
        filter_script_path = output_dir / "ffmpeg_filter.txt"
        filter_script_path.write_text(filter_script_text, encoding="utf-8")

        cmd.extend(
            [
                "-filter_complex",
                filter_script_text,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                f"{target_dur:.3f}",
                "-r",
                str(FPS),
                "-c:v",
                "libx264",
                "-profile:v",
                "main",
                "-level",
                "4.0",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                str(video_out),
            ]
        )

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            err_tail = (proc.stderr or "")[-1200:]
            raise RuntimeError(f"FFmpeg render thất bại (code={proc.returncode}): {err_tail}")

        content_hash = hashlib.sha256(video_out.read_bytes()).hexdigest()[:16]
        self.logger.info(
            "Render hoàn tất: %s (%.2fs, 1080x1920, hash=%s)",
            video_out.name,
            target_dur,
            content_hash,
        )

        return {
            "video_path": str(video_out),
            "thumbnail_path": str(thumb_out),
            "duration_seconds": round(target_dur, 2),
            "template_variant": preset.name,
            "content_hash": content_hash,
        }

    def assemble_flow_clip_video(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
        flow_clip_path: Path,
        audio_path: Path,
        cues: List[CaptionCue],
        output_dir: Path,
        variant_seed: int = 0,
    ) -> Dict[str, str | float]:
        """Stitch a Google Flow AI MP4 clip with Vietnamese voiceover, synced captions & BGM into 9:16 MP4."""
        output_dir.mkdir(parents=True, exist_ok=True)
        overlays_dir = output_dir / "overlays"
        overlays_dir.mkdir(parents=True, exist_ok=True)

        preset = self.select_template_variant(product.product_id, variant_seed)
        voice_clip = AudioFileClip(str(audio_path))
        raw_dur = float(voice_clip.duration)
        voice_clip.close()
        target_dur = max(14.5, min(44.5, raw_dur + 0.6))

        badge_png = overlays_dir / "badge.png"
        badge_pos = self._render_persistent_badge(product, preset, badge_png)
        hook_png = overlays_dir / "hook_banner.png"
        hook_pos = self._render_hook_banner(script.hook_text, preset, hook_png)
        hook_dur = min(3.5, target_dur * 0.25)

        caption_entries: List[Tuple[Path, Tuple[int, int], float, float]] = []
        for cue in cues:
            cue_start = max(0.0, min(target_dur - 0.3, cue.start_sec))
            cue_end = min(target_dur, max(cue_start + 0.3, cue.end_sec))
            if (cue_end - cue_start) <= 0.1 or not cue.text.strip():
                continue
            cap_png = overlays_dir / f"caption_{cue.index:03d}.png"
            cap_pos = self._render_caption_pill(cue.text, preset, cap_png)
            caption_entries.append((cap_png, cap_pos, cue_start, cue_end))

        bgm_path = _generate_royalty_free_bgm(output_dir / "bgm_ambient.wav", target_dur)

        video_out = output_dir / "output_9x16.mp4"
        thumb_out = output_dir / "thumbnail.jpg"

        cmd: List[str] = [_FFMPEG_EXE, "-y", "-stream_loop", "-1", "-i", str(flow_clip_path)]
        badge_idx = 1
        cmd.extend(["-i", str(badge_png)])
        hook_idx = 2
        cmd.extend(["-i", str(hook_png)])

        cap_start_idx = 3
        for cap_png, _p, _s, _e in caption_entries:
            cmd.extend(["-i", str(cap_png)])

        voice_idx = cap_start_idx + len(caption_entries)
        cmd.extend(["-i", str(audio_path)])
        bgm_idx = voice_idx + 1
        cmd.extend(["-i", str(bgm_path)])

        filter_lines = [
            f"[0:v]scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase,crop={VIDEO_W}:{VIDEO_H},fps={FPS},setsar=1,format=rgba[base];",
            f"[base][{badge_idx}:v]overlay={badge_pos[0]}:{badge_pos[1]}[v_b];",
            f"[v_b][{hook_idx}:v]overlay={hook_pos[0]}:{hook_pos[1]}:enable='between(t,0,{hook_dur:.3f})'[v_h];",
        ]
        prev_label = "v_h"
        for k, (_cap_png, cap_pos, c_start, c_end) in enumerate(caption_entries):
            in_idx = cap_start_idx + k
            next_label = f"v_c{k}"
            filter_lines.append(
                f"[{prev_label}][{in_idx}:v]overlay={cap_pos[0]}:{cap_pos[1]}:enable='between(t,{c_start:.3f},{c_end:.3f})'[{next_label}];"
            )
            prev_label = next_label

        filter_lines.append(f"[{prev_label}]format=yuv420p[vout];")
        filter_lines.append(
            f"[{voice_idx}:a]adelay=150:all=1,volume=1.0[va];"
            f"[{bgm_idx}:a]volume=0.12[ba];"
            f"[va][ba]amix=inputs=2:duration=longest:dropout_transition=2[aout]"
        )

        filter_script_text = "\n".join(filter_lines)
        (output_dir / "ffmpeg_flow_filter.txt").write_text(filter_script_text, encoding="utf-8")

        cmd.extend(
            [
                "-filter_complex",
                filter_script_text,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                f"{target_dur:.3f}",
                "-r",
                str(FPS),
                "-c:v",
                "libx264",
                "-profile:v",
                "main",
                "-level",
                "4.0",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-movflags",
                "+faststart",
                str(video_out),
            ]
        )

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg Flow assembly thất bại: {(proc.stderr or '')[-1000:]}")

        # Extract sharp thumbnail from assembled Google Flow video
        subprocess.run(
            [_FFMPEG_EXE, "-y", "-ss", "1.0", "-i", str(video_out), "-frames:v", "1", str(thumb_out)],
            capture_output=True,
            check=False,
        )

        content_hash = hashlib.sha256(video_out.read_bytes()).hexdigest()[:16]
        self.logger.info("Đã ghép xong Google Flow AI clip -> %s (%.2fs)", video_out.name, target_dur)
        return {
            "video_path": str(video_out),
            "thumbnail_path": str(thumb_out),
            "duration_seconds": round(target_dur, 2),
            "template_variant": f"google_flow_{preset.name}",
            "content_hash": content_hash,
        }

    def _map_openverse_query(self, product: ProductScoutPayload) -> str:
        text = f"{product.name} {product.category}".lower()
        if any(k in text for k in ("xay", "sinh tố", "ép", "bếp")):
            return "blender smoothie"
        if any(k in text for k in ("cáp", "sạc", "usb", "pin", "điện thoại")):
            return "usb cable smartphone charging"
        if any(k in text for k in ("đèn", "bàn học", "led")):
            return "desk lamp workspace"
        return "modern product lifestyle"

    def _load_product_images(
        self, product: ProductScoutPayload, slides_dir: Path
    ) -> List[Path]:
        """Load local files, download HTTP URLs, and top up to 4 real photos via Openverse if needed."""
        saved: List[Path] = []
        for idx, raw_src in enumerate(product.image_urls[:4]):
            src = str(raw_src).strip()
            if not src:
                continue
            local_p = Path(src)
            if local_p.exists() and local_p.is_file():
                try:
                    with Image.open(local_p) as im:
                        im.verify()
                    saved.append(local_p)
                    continue
                except Exception as exc:
                    self.logger.warning("Ảnh cục bộ lỗi %s (%s)", local_p, exc)
            if src.startswith("http://") or src.startswith("https://"):
                try:
                    with httpx.Client(
                        timeout=12.0,
                        follow_redirects=True,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                            "Referer": "https://shopee.vn/",
                        },
                    ) as client:
                        resp = client.get(src)
                        resp.raise_for_status()
                    img_file = slides_dir / f"raw_{idx}.jpg"
                    img_file.write_bytes(resp.content)
                    with Image.open(img_file) as im:
                        im.verify()
                    saved.append(img_file)
                except Exception as exc:
                    self.logger.warning("Bỏ qua ảnh %s (%s)", src, exc)

        if len(saved) == 0:
            query = self._map_openverse_query(product)
            try:
                with httpx.Client(
                    timeout=12.0,
                    follow_redirects=True,
                    headers={"User-Agent": "ShopeeAffiliateAgent/1.0"},
                ) as client:
                    api_res = client.get(
                        "https://api.openverse.org/v1/images/",
                        params={"q": query, "page_size": 8},
                    )
                    api_res.raise_for_status()
                    results = api_res.json().get("results", [])
                    for item in results:
                        if len(saved) >= 4:
                            break
                        if (item.get("width") or 0) < 500 or (item.get("height") or 0) < 500:
                            continue
                        u = item.get("url")
                        if not u:
                            continue
                        try:
                            img_resp = client.get(u)
                            img_resp.raise_for_status()
                            img_file = slides_dir / f"ov_{len(saved)}.jpg"
                            img_file.write_bytes(img_resp.content)
                            with Image.open(img_file) as im:
                                im.verify()
                            saved.append(img_file)
                        except Exception:
                            continue
            except Exception as exc:
                self.logger.warning("Không lấy thêm được ảnh Openverse (%s)", exc)
        return saved

    @staticmethod
    def _draw_star(
        draw: ImageDraw.ImageDraw,
        cx: float,
        cy: float,
        r_outer: float = 15.0,
        r_inner: float = 6.5,
        fill: Tuple[int, int, int, int] = (250, 204, 21, 255),
    ) -> None:
        pts: List[Tuple[float, float]] = []
        for i in range(10):
            angle = math.radians(-90 + i * 36)
            r = r_outer if i % 2 == 0 else r_inner
            pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
        draw.polygon(pts, fill=fill)

    @staticmethod
    def _apply_vertical_scrims(canvas: Image.Image) -> Image.Image:
        """Apply smooth dark gradient scrims at top and bottom so text stays readable over real photos."""
        scrim = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(scrim)
        for y in range(420):
            alpha = int(170 * (1.0 - y / 420.0))
            sdraw.line([(0, y), (VIDEO_W, y)], fill=(10, 12, 20, alpha))
        for y in range(1180, VIDEO_H):
            ratio = (y - 1180) / float(VIDEO_H - 1180)
            alpha = int(225 * (ratio ** 0.85))
            sdraw.line([(0, y), (VIDEO_W, y)], fill=(10, 12, 20, alpha))
        return Image.alpha_composite(canvas.convert("RGBA"), scrim).convert("RGB")

    def _build_showcase_slides(
        self,
        product: ProductScoutPayload,
        script: ContentScriptResult,
        preset: TemplatePreset,
        downloaded_imgs: List[Path],
        slides_dir: Path,
    ) -> List[Path]:
        """Generate 4 full-bleed 1080x1920 commercial scenes using real product photography."""
        def _clean(txt: str) -> str:
            return txt.replace("★", " SAO")

        font_tag = _load_vn_font(32, bold=True)
        font_title = _load_vn_font(48, bold=True)
        font_body = _load_vn_font(38, bold=False)
        font_price = _load_vn_font(56, bold=True)
        font_small = _load_vn_font(30, bold=True)

        short_name = product.name if len(product.name) <= 64 else product.name[:61].rsplit(" ", 1)[0] + "..."
        discount_txt = f"GIẢM {product.discount_percent}%" if product.discount_percent > 0 else "DEAL CHÍNH HÃNG"
        sales_txt = f"{product.monthly_sales:,}+ ĐÃ BÁN" if product.monthly_sales > 0 else "CHÍNH HÃNG SHOPEE"
        scene_titles = [
            f"TOP DEAL {product.category.upper()} • {discount_txt}",
            _clean(script.body_scenes[0].on_screen_text if len(script.body_scenes) > 0 else script.usps[0])[:42],
            f"REVIEW THẬT {product.rating:.1f}/5 SAO • {sales_txt}",
            f"CHỐT DEAL NGAY • MÃ {product.showcase_code}",
        ]
        price_line = (
            f"Giá gốc {product.original_price_vnd:,}đ  ->  SALE {product.price_vnd:,}đ\nTìm mã {product.showcase_code} ở Giỏ hàng!"
            if product.discount_percent > 0
            else f"Giá Shopee: {product.price_vnd:,}đ\nTìm mã {product.showcase_code} ở Giỏ hàng!"
        )
        scene_bodies = [
            short_name,
            _clean(script.usps[0]),
            (
                f"\"{product.reviews[0].comment}\"\n— @{product.reviews[0].author}"
                if product.reviews
                else _clean(script.usps[1])
            ),
            price_line,
        ]

        slide_paths: List[Path] = []
        for idx in range(4):
            if downloaded_imgs:
                photo_path = downloaded_imgs[idx % len(downloaded_imgs)]
                with Image.open(photo_path) as raw_im:
                    src_rgb = raw_im.convert("RGB")
                    # Soft ambient blurred background + crisp uncropped sharpened HD product centerpiece
                    canvas = ImageOps.fit(
                        src_rgb,
                        (VIDEO_W, VIDEO_H),
                        method=Image.Resampling.LANCZOS,
                    ).filter(ImageFilter.GaussianBlur(radius=28))
                    canvas = ImageEnhance.Brightness(canvas).enhance(0.55)

                    sharp_prod = ImageOps.contain(
                        src_rgb,
                        (940, 720),
                        method=Image.Resampling.LANCZOS,
                    )
                    sharp_prod = ImageEnhance.Sharpness(sharp_prod).enhance(1.25)
                    px = (VIDEO_W - sharp_prod.width) // 2
                    py = 385 + (720 - sharp_prod.height) // 2

                    frame_layer = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
                    fdraw = ImageDraw.Draw(frame_layer)
                    fdraw.rounded_rectangle(
                        (px - 10, py - 10, px + sharp_prod.width + 10, py + sharp_prod.height + 10),
                        radius=28,
                        fill=(255, 255, 255, 240),
                        outline=(*preset.accent_rgb, 240),
                        width=4,
                    )
                    canvas = Image.alpha_composite(canvas.convert("RGBA"), frame_layer).convert("RGB")
                    canvas.paste(sharp_prod, (px, py))
            else:
                canvas = _create_gradient_canvas(
                    VIDEO_W, VIDEO_H, preset.bg_top_rgb, preset.bg_bottom_rgb
                )

            if preset.color_warmth != 1.0:
                canvas = ImageEnhance.Color(canvas).enhance(preset.color_warmth)
            canvas = self._apply_vertical_scrims(canvas)

            overlay = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)

            # Upper scene callout pill (only on scenes 2..4 so scene 1 leaves room for hook_banner)
            if idx >= 1:
                pill_y = 210
                draw.rounded_rectangle(
                    (70, pill_y, VIDEO_W - 70, pill_y + 72),
                    radius=24,
                    fill=(*preset.accent_rgb, 235),
                )
                draw.text(
                    (VIDEO_W // 2, pill_y + 36),
                    scene_titles[idx],
                    font=font_tag,
                    fill=(255, 255, 255, 255),
                    anchor="mm",
                )

            # Lower glass showcase card positioned cleanly above dynamic captions (y=1140..1345)
            card_top, card_bot = 1125, 1340
            draw.rounded_rectangle(
                (56, card_top, VIDEO_W - 56, card_bot),
                radius=28,
                fill=(14, 18, 28, 215),
                outline=(*preset.accent_rgb, 230),
                width=3,
            )

            if idx == 2:
                # Vector 5-star rating strip inside Review card
                star_start_x = VIDEO_W // 2 - 80
                for s_i in range(5):
                    self._draw_star(draw, star_start_x + s_i * 40, card_top + 32, r_outer=14, r_inner=6)
                wrapped = textwrap.fill(scene_bodies[idx], width=36)
                draw.multiline_text(
                    (VIDEO_W // 2, card_top + 128),
                    wrapped,
                    font=font_small,
                    fill=(248, 250, 252, 255),
                    anchor="mm",
                    align="center",
                    spacing=8,
                )
            elif idx == 3:
                price_callout = (
                    f"CHỈ {product.price_vnd:,}đ  (GIẢM {product.discount_percent}%)"
                    if product.discount_percent > 0
                    else f"GIÁ CHỈ {product.price_vnd:,}đ"
                )
                draw.text(
                    (VIDEO_W // 2, card_top + 54),
                    price_callout,
                    font=font_price,
                    fill=(253, 224, 71, 255),
                    anchor="mm",
                )
                draw.text(
                    (VIDEO_W // 2, card_top + 148),
                    f"Bấm Giỏ hàng / Bình luận ghim • Mã {product.showcase_code}",
                    font=font_small,
                    fill=(255, 255, 255, 255),
                    anchor="mm",
                )
            else:
                wrapped = textwrap.fill(scene_bodies[idx], width=31)
                draw.multiline_text(
                    (VIDEO_W // 2, (card_top + card_bot) // 2),
                    wrapped,
                    font=font_title if idx == 0 else font_body,
                    fill=(255, 255, 255, 255),
                    anchor="mm",
                    align="center",
                    spacing=10,
                )

            # Bottom subtle deal ticker below captions (y=1700..1770)
            draw.rounded_rectangle(
                (150, 1715, VIDEO_W - 150, 1785),
                radius=22,
                fill=(15, 23, 42, 200),
                outline=(255, 255, 255, 80),
                width=2,
            )
            ticker_text = (
                f"{product.price_vnd:,}đ  •  -{product.discount_percent}%  •  {product.rating:.1f}/5 SAO"
                if product.discount_percent > 0
                else f"{product.price_vnd:,}đ  •  CHÍNH HÃNG  •  {product.rating:.1f}/5 SAO"
            )
            draw.text(
                (VIDEO_W // 2, 1750),
                ticker_text,
                font=font_small,
                fill=(255, 255, 255, 255),
                anchor="mm",
            )

            composed = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
            out_file = slides_dir / f"slide_{idx + 1}.png"
            composed.save(out_file)
            slide_paths.append(out_file)

        return slide_paths

    def _render_persistent_badge(
        self, product: ProductScoutPayload, preset: TemplatePreset, out_path: Path
    ) -> Tuple[int, int]:
        w, h = 610, 76
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = _load_vn_font(34, bold=True)
        draw.rounded_rectangle(
            (0, 0, w - 1, h - 1),
            radius=28,
            fill=(*preset.accent_rgb, 235),
        )
        draw.text(
            (w // 2, h // 2),
            f"GIỎ HÀNG MÃ {product.showcase_code}  •  SHOPEE",
            font=font,
            fill=(255, 255, 255, 255),
            anchor="mm",
        )
        img.save(out_path)
        return (55, 85)

    def _render_hook_banner(
        self, hook_text: str, preset: TemplatePreset, out_path: Path
    ) -> Tuple[int, int]:
        w, h = 960, 174
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = _load_vn_font(40, bold=True)
        wrapped = textwrap.fill(hook_text, width=32)
        draw.rounded_rectangle(
            (0, 0, w - 1, h - 1),
            radius=28,
            fill=(18, 20, 30, 225),
            outline=(*preset.accent_rgb, 255),
            width=4,
        )
        draw.multiline_text(
            (w // 2, h // 2),
            wrapped,
            font=font,
            fill=(255, 230, 109, 255),
            anchor="mm",
            align="center",
            spacing=8,
        )
        img.save(out_path)
        return (60, 185)

    def _render_caption_pill(
        self, caption_text: str, preset: TemplatePreset, out_path: Path
    ) -> Tuple[int, int]:
        probe = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(probe)
        font = _load_vn_font(46, bold=True)
        wrapped = textwrap.fill(caption_text, width=28)
        bbox = pdraw.multiline_textbbox((0, 0), wrapped, font=font, spacing=10, align="center")
        tw = int(math.ceil(bbox[2] - bbox[0]))
        th = int(math.ceil(bbox[3] - bbox[1]))
        pad_x, pad_y = 44, 24
        box_w = int(min(VIDEO_W - 80, tw + pad_x * 2))
        box_h = int(th + pad_y * 2)

        img = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            (0, 0, box_w - 1, box_h - 1),
            radius=28,
            fill=(12, 14, 20, 215),
            outline=(*preset.accent_rgb, 220),
            width=3,
        )
        draw.multiline_text(
            (box_w // 2, box_h // 2),
            wrapped,
            font=font,
            fill=(255, 255, 255, 255),
            anchor="mm",
            align="center",
            spacing=10,
        )
        img.save(out_path)
        return ((VIDEO_W - box_w) // 2, 1440 - box_h // 2)
