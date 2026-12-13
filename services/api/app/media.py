"""Decode local files only, produce browser-compatible playback and review candidates."""

import math
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image

from .hud import health_drops, measure_bars

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
MAX_SECONDS = 1800
SAMPLES_PER_SECOND = 4


def inspect_video(path: Path):
    run = subprocess.run(
        [
            FFMPEG,
            "-hide_banner",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-f",
            "null",
            "-",
        ],
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=25,
    )
    details = run.stderr.split("Output #")[0]
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", details)
    video = next(
        (line for line in details.splitlines() if "Video:" in line and "attached pic" not in line), ""
    )
    rate = re.search(r"(\d+(?:\.\d+)?) fps", video)
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video)
    if run.returncode or not (duration and size and rate):
        raise ValueError("无法读取视频。请上传有画面和时长的 MP4、MOV、MKV 或 WebM。")
    h, m, s = map(float, duration.groups())
    seconds = h * 3600 + m * 60 + s
    width, height = map(int, size.groups())
    fps = float(rate.group(1))
    if not 0.25 <= seconds <= MAX_SECONDS or not 1 <= fps <= 240 or width * height > 4096 * 2304:
        raise ValueError("请使用 0.25 秒至 30 分钟、最高 4K 和 240 fps 的录像。")
    return {
        "duration": seconds,
        "fps": fps,
        "width": width,
        "height": height,
        "frames": max(1, round(seconds * fps)),
        "browser_pixel_format": bool(re.search(r"\byuvj?420p\b", video)),
        "codec": video.split("Video: ")[1].split()[0],
    }


def prepare_playback(source, dest, meta):
    common = [
        FFMPEG,
        "-y",
        "-nostdin",
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-t",
        str(MAX_SECONDS),
    ]
    if meta["codec"] == "h264" and meta["browser_pixel_format"]:
        video = ["-c:v", "copy"]
    else:
        video = [
            "-vf",
            "scale='min(1920,iw)':-2:force_divisible_by=2:force_original_aspect_ratio=decrease",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "3",
        ]
    subprocess.run(
        [*common, *video, "-c:a", "aac", "-movflags", "+faststart", str(dest)],
        timeout=2400,
        check=True,
        capture_output=True,
    )


def extract_events(path, meta, poster, side="P1"):
    reader = imageio_ffmpeg.read_frames(
        str(path),
        pix_fmt="rgb24",
        output_params=["-vf", f"fps={SAMPLES_PER_SECOND},scale=192:108", "-threads", "2"],
    )
    next(reader)
    last = None
    changes = []
    hud = []
    try:
        for index, raw in enumerate(reader):
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(108, 192, 3)
            hud.append(measure_bars(frame))
            luminance = frame[20:99, 8:184].mean(axis=2, dtype=np.float32)
            if index == 0 or index == min(8, int(meta["duration"] * 1.5)):
                Image.fromarray(frame).save(poster, quality=92)
            if last is not None:
                changes.append(float(np.abs(luminance - last).mean()))
            last = luminance
    finally:
        reader.close()
    if last is None:
        raise ValueError("没有可解码的画面，请换一段录像。")
    # Match wide visual changes to timestamps only. Game decisions require human labels.
    limit = min(24, max(3, math.ceil(meta["duration"] / 6)))
    drops = health_drops(hud, SAMPLES_PER_SECOND)
    events = []
    for sample, injured, amount in sorted(drops, key=lambda d: -d[2])[:limit]:
        own = injured == side
        events.append(
            {
                "frame": min(meta["frames"] - 1, round(sample * meta["fps"] / SAMPLES_PER_SECOND)),
                "rule_id": "defense" if own else "offense",
                "decision": "unknown",
                "outcome": "unknown",
                "source": "hud",
                "bar_drop": round(amount, 4),
                "note": f"疑似{'我方' if own else '对方'}血条下降，请回看前后动作。",
            }
        )
    points = []
    for i in sorted(range(len(changes)), key=changes.__getitem__, reverse=True):
        if len(points) + len(events) >= limit:
            break
        if any(abs(e["frame"] / meta["fps"] - (i + 1) / SAMPLES_PER_SECOND) < 1.25 for e in events):
            continue
        if changes[i] < 3 or any(abs(i - other) < 6 for other in points):
            continue
        points.append(i)
    for i in sorted(points):
        at = (i + 1) / SAMPLES_PER_SECOND
        rule = "pressure" if min(changes[max(0, i - 2) : i + 1]) > 9 else "exchange"
        events.append(
            {
                "frame": min(meta["frames"] - 1, round(at * meta["fps"])),
                "rule_id": rule,
                "decision": "unknown",
                "outcome": "unknown",
                "source": "motion",
                "note": "",
                "motion": round(changes[i], 1),
            }
        )
    return sorted(events, key=lambda e: e["frame"])
