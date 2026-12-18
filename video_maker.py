"""
video_maker.py
--------------
High-speed, scalable YouTube Shorts (1080x1920, 9:16) creation engine.

Features:
- Fast `os.scandir` indexing capable of handling 300 to 5,000+ images
- Selects 5-6 random images per video (never repeats within the same clip)
- EXIF-safe Pillow smart cover-crop to 9:16 so faces/subjects never stretch
- Smooth Ken Burns dynamic zoom/pan + crossfade transitions via FFmpeg
- Random background music selection from assets/audio/ with clean fade-in/out
- Unique video variation per channel (image order, motion, transition, subtle
  color grade, micro-duration jitter, and unique metadata comment) so no two
  channels upload identical video hashes
- Automatic MoviePy fallback if FFmpeg CLI is not directly installed
"""

from __future__ import annotations

import argparse
import hashlib
import os
import random
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageOps

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_IMAGES_DIR = ROOT_DIR / "assets" / "images"
DEFAULT_AUDIO_DIR = ROOT_DIR / "assets" / "audio"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "videos"

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg")

TARGET_W = 1080
TARGET_H = 1920
# Slightly oversampled source canvas so Ken Burns zoom stays crisp
CANVAS_W = 1260
CANVAS_H = 2240
FPS = 30

XFADE_TRANSITIONS = [
    "fade",
    "dissolve",
    "smoothleft",
    "smoothright",
    "smoothup",
    "circleopen",
    "wipeleft",
    "wiperight",
]


def scan_media_files(directory: Path, extensions: Tuple[str, ...]) -> List[Path]:
    """Fast non-recursive scan for large folders (5,000+ files in milliseconds)."""
    if not directory.exists():
        return []
    found: List[Path] = []
    ext_lower = tuple(e.lower() for e in extensions)
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_file() and not entry.name.startswith("."):
                if entry.name.lower().endswith(ext_lower):
                    found.append(Path(entry.path))
    return found


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _prepare_canvas_image(src_path: Path, dst_path: Path, size: Tuple[int, int]) -> None:
    """EXIF-orient and center-crop image to exact 9:16 oversampled JPEG."""
    with Image.open(src_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        fitted = ImageOps.fit(
            img,
            size,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        fitted.save(dst_path, format="JPEG", quality=92, optimize=True)


def _ken_burns_expr(mode: str, frames: int) -> Tuple[str, str, str]:
    """Return FFmpeg zoompan (z, x, y) expressions for smooth dynamic motion."""
    step_z = f"0.14/{max(frames, 1)}"
    if mode == "zoom_in_center":
        return (
            f"min(1.0+on*{step_z},1.14)",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        )
    if mode == "zoom_out_center":
        return (
            f"max(1.14-on*{step_z},1.0)",
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        )
    if mode == "pan_right":
        return (
            "1.12",
            f"(iw-iw/zoom)*(on/{max(frames, 1)})",
            "ih/2-(ih/zoom/2)",
        )
    if mode == "pan_left":
        return (
            "1.12",
            f"(iw-iw/zoom)*(1-on/{max(frames, 1)})",
            "ih/2-(ih/zoom/2)",
        )
    if mode == "pan_up":
        return (
            "1.12",
            "iw/2-(iw/zoom/2)",
            f"(ih-ih/zoom)*(1-on/{max(frames, 1)})",
        )
    # Default: zoom_in_top
    return (
        f"min(1.0+on*{step_z},1.14)",
        "iw/2-(iw/zoom/2)",
        "ih/3-(ih/zoom/3)",
    )


def _build_with_ffmpeg(
    prepared_images: List[Path],
    audio_path: Optional[Path],
    output_path: Path,
    total_duration: float,
    transition_dur: float,
    rng: random.Random,
    unique_tag: str,
) -> None:
    """Render 1080x1920 Shorts video using FFmpeg zoompan + xfade + subtle hash variation."""
    n = len(prepared_images)
    clip_dur = (total_duration + transition_dur * (n - 1)) / n
    clip_frames = max(int(round(clip_dur * FPS)), FPS)

    modes = [
        "zoom_in_center",
        "zoom_out_center",
        "pan_right",
        "pan_left",
        "pan_up",
        "zoom_in_top",
    ]
    rng.shuffle(modes)

    cmd: List[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for img_path in prepared_images:
        cmd.extend(["-loop", "1", "-t", f"{clip_dur:.3f}", "-i", str(img_path)])

    if audio_path and audio_path.exists():
        # Loop short tracks cleanly, trim to exact video duration later
        cmd.extend(["-stream_loop", "-1", "-i", str(audio_path)])
    else:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        )

    filters: List[str] = []
    # Subtle per-channel micro color grade so video hashes & visual signature stay unique
    brightness = rng.uniform(-0.02, 0.02)
    contrast = rng.uniform(0.98, 1.03)
    saturation = rng.uniform(0.98, 1.04)

    for idx in range(n):
        mode = modes[idx % len(modes)]
        z_expr, x_expr, y_expr = _ken_burns_expr(mode, clip_frames)
        filters.append(
            f"[{idx}:v]scale={CANVAS_W}:{CANVAS_H},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
            f"d={clip_frames}:s={TARGET_W}x{TARGET_H}:fps={FPS},"
            f"trim=duration={clip_dur:.3f},setpts=PTS-STARTPTS,"
            f"format=yuv420p[v{idx}]"
        )

    # Chain crossfades (xfade) between clips
    if n == 1:
        last_v = "v0"
    else:
        last_v = "v0"
        current_offset = clip_dur - transition_dur
        for idx in range(1, n):
            trans = rng.choice(XFADE_TRANSITIONS)
            out_label = f"xf{idx}"
            filters.append(
                f"[{last_v}][v{idx}]xfade=transition={trans}:"
                f"duration={transition_dur:.3f}:offset={current_offset:.3f}[{out_label}]"
            )
            last_v = out_label
            current_offset += clip_dur - transition_dur

    # Final polish: subtle color variation + fade out tail
    fade_out_start = max(total_duration - 0.5, 0.1)
    filters.append(
        f"[{last_v}]eq=brightness={brightness:.4f}:contrast={contrast:.4f}:"
        f"saturation={saturation:.4f},"
        f"fade=t=in:st=0:d=0.3,fade=t=out:st={fade_out_start:.3f}:d=0.5,"
        f"setsar=1[vout]"
    )

    # Audio trim + smooth fade-in / fade-out
    audio_idx = n
    afade_out_start = max(total_duration - 1.0, 0.1)
    filters.append(
        f"[{audio_idx}:a]atrim=duration={total_duration:.3f},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d=0.4,afade=t=out:st={afade_out_start:.3f}:d=1.0,"
        f"aresample=44100[aout]"
    )

    filter_complex = ";".join(filters)

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-t",
            f"{total_duration:.3f}",
            "-r",
            str(FPS),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "-metadata",
            f"comment={unique_tag}",
            str(output_path),
        ]
    )

    subprocess.run(cmd, check=True)


def _build_with_moviepy(
    prepared_images: List[Path],
    audio_path: Optional[Path],
    output_path: Path,
    total_duration: float,
    transition_dur: float,
) -> None:
    """Fallback renderer using MoviePy when FFmpeg binary is not on PATH."""
    from moviepy.editor import (
        AudioFileClip,
        CompositeVideoClip,
        ImageClip,
        afx,
        concatenate_videoclips,
    )

    n = len(prepared_images)
    clip_dur = (total_duration + transition_dur * (n - 1)) / n

    clips = []
    for img_path in prepared_images:
        clip = ImageClip(str(img_path)).resize((TARGET_W, TARGET_H)).set_duration(clip_dur)
        if n > 1:
            clip = clip.crossfadein(transition_dur)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose", padding=-transition_dur)
    video = CompositeVideoClip([video]).set_duration(total_duration)

    if audio_path and audio_path.exists():
        audio = AudioFileClip(str(audio_path))
        if audio.duration < total_duration:
            audio = afx.audio_loop(audio, duration=total_duration)
        else:
            audio = audio.subclip(0, total_duration)
        audio = audio.audio_fadein(0.4).audio_fadeout(1.0)
        video = video.set_audio(audio)

    video.write_videofile(
        str(output_path),
        fps=FPS,
        codec="libx264",
        audio_codec="aac",
        preset="veryfast",
        logger=None,
    )
    video.close()


def create_short_video(
    output_path: Optional[Path] = None,
    images_dir: Path = DEFAULT_IMAGES_DIR,
    audio_dir: Path = DEFAULT_AUDIO_DIR,
    num_images: int = 5,
    duration: float = 18.0,
    transition_dur: float = 0.6,
    channel_tag: str = "default",
    seed: Optional[int] = None,
) -> Dict[str, object]:
    """
    Generate a unique 1080x1920 MP4 YouTube Short.

    Returns a metadata dictionary with output path, sha256 hash, used images,
    audio track, and final duration.
    """
    images_dir = Path(images_dir)
    audio_dir = Path(audio_dir)

    all_images = scan_media_files(images_dir, IMAGE_EXTS)
    if not all_images:
        raise FileNotFoundError(
            f"No images found in '{images_dir}'. Upload JPG/PNG/WEBP images first."
        )

    all_audio = scan_media_files(audio_dir, AUDIO_EXTS)
    rng = random.Random(seed) if seed is not None else random.SystemRandom()

    pick_count = max(1, min(int(num_images), 6, len(all_images)))
    if len(all_images) >= pick_count:
        selected_images = rng.sample(all_images, pick_count)
    else:
        selected_images = [rng.choice(all_images) for _ in range(pick_count)]

    selected_audio: Optional[Path] = rng.choice(all_audio) if all_audio else None

    # Micro duration jitter per channel to guarantee distinct stream length & hash
    final_duration = max(6.0, float(duration) + rng.uniform(-0.35, 0.35))
    unique_tag = f"ytshort-{channel_tag}-{uuid.uuid4().hex[:10]}"

    if output_path is None:
        DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        safe_tag = "".join(c if c.isalnum() or c in "-_" else "_" for c in channel_tag)
        output_path = DEFAULT_OUTPUT_DIR / f"short_{safe_tag}_{uuid.uuid4().hex[:8]}.mp4"
    else:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ytshort_") as tmpdir:
        tmp = Path(tmpdir)
        prepared: List[Path] = []
        for idx, src in enumerate(selected_images):
            dst = tmp / f"img_{idx:02d}.jpg"
            _prepare_canvas_image(src, dst, (CANVAS_W, CANVAS_H))
            prepared.append(dst)

        if shutil.which("ffmpeg"):
            _build_with_ffmpeg(
                prepared_images=prepared,
                audio_path=selected_audio,
                output_path=output_path,
                total_duration=final_duration,
                transition_dur=min(transition_dur, final_duration / (len(prepared) + 2)),
                rng=rng,
                unique_tag=unique_tag,
            )
        else:
            _build_with_moviepy(
                prepared_images=prepared,
                audio_path=selected_audio,
                output_path=output_path,
                total_duration=final_duration,
                transition_dur=min(transition_dur, final_duration / (len(prepared) + 2)),
            )

    file_size = output_path.stat().st_size
    file_hash = compute_sha256(output_path)
    return {
        "output_path": str(output_path),
        "sha256": file_hash,
        "size_bytes": file_size,
        "duration_sec": round(final_duration, 2),
        "images_used": [p.name for p in selected_images],
        "audio_used": selected_audio.name if selected_audio else None,
        "unique_tag": unique_tag,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a 1080x1920 YouTube Short MP4.")
    parser.add_argument("--images-dir", default=str(DEFAULT_IMAGES_DIR))
    parser.add_argument("--audio-dir", default=str(DEFAULT_AUDIO_DIR))
    parser.add_argument("--output", default="")
    parser.add_argument("--num-images", type=int, default=5)
    parser.add_argument("--duration", type=float, default=18.0)
    parser.add_argument("--transition", type=float, default=0.6)
    parser.add_argument("--channel-tag", default="cli")
    args = parser.parse_args()

    out = Path(args.output) if args.output else None
    result = create_short_video(
        output_path=out,
        images_dir=Path(args.images_dir),
        audio_dir=Path(args.audio_dir),
        num_images=args.num_images,
        duration=args.duration,
        transition_dur=args.transition,
        channel_tag=args.channel_tag,
    )
    print(f"[OK] Short generated: {result['output_path']}")
    print(f"     Size: {result['size_bytes'] / (1024 * 1024):.2f} MB | Duration: {result['duration_sec']}s")
    print(f"     SHA256: {result['sha256'][:16]}...")
    print(f"     Images: {', '.join(result['images_used'])}")
    print(f"     Audio: {result['audio_used'] or 'Silent fallback'}")


if __name__ == "__main__":
    main()

