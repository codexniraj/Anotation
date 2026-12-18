"""
01_inventory.py — Scan all .mp4 recordings and generate Week-1 Video Inventory (.csv + .xlsx).

Uses ffprobe if installed, otherwise falls back to Windows WinRT MediaClip metadata
so it works immediately on laptops without ffmpeg installed.

Usage:
    python 01_inventory.py
    python 01_inventory.py --videos "D:\\DINEX_POC\\01_raw_videos"
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd

from poc2_config import (
    DIRS,
    ensure_dirs,
    has_cv2,
    has_tool,
    infer_shift_from_hour,
)


def parse_date_shift_from_name(name: str, mtime: float) -> tuple[str, str]:
    """Extract recording date & shift from filenames like raw_2026-12-04_09-00-00.mp4 or 20261202_144018.mp4."""
    m1 = re.search(r"(\d{4})-(\d{2})-(\d{2})[_-](\d{2})-(\d{2})-(\d{2})", name)
    if m1:
        y, mo, d, hh, mm, _ = m1.groups()
        return f"{y}-{mo}-{d}", infer_shift_from_hour(int(hh), int(mm))

    m2 = re.search(r"(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})", name)
    if m2:
        y, mo, d, hh, mm, _ = m2.groups()
        return f"{y}-{mo}-{d}", infer_shift_from_hour(int(hh), int(mm))

    dt = datetime.fromtimestamp(mtime)
    return dt.strftime("%Y-%m-%d"), infer_shift_from_hour(dt.hour, dt.minute)


def probe_with_ffprobe(video_path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "format=duration,size:stream=codec_name,width,height,r_frame_rate,avg_frame_rate",
        "-of", "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        return {"status": "ERROR", "error": res.stderr.strip()[:120]}

    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    if not streams:
        return {"status": "ERROR", "error": "No video stream"}

    s = streams[0]
    fps_raw = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
    num, den = (fps_raw.split("/") + ["1"])[:2]
    fps = round(float(num) / max(1.0, float(den)), 2)
    return {
        "status": "OK",
        "codec": s.get("codec_name", "unknown"),
        "width": int(s.get("width", 0)),
        "height": int(s.get("height", 0)),
        "fps": fps,
        "duration_sec": round(float(fmt.get("duration", 0.0)), 1),
        "probe_method": "ffprobe",
    }


def probe_with_cv2(video_path: Path) -> dict:
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"status": "ERROR", "error": "cv2 cannot open video"}
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = round(float(cap.get(cv2.CAP_PROP_FPS) or 0.0), 2)
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    dur = round(frames / fps, 1) if fps > 0 else 0.0
    return {
        "status": "OK" if w > 0 and h > 0 else "ERROR",
        "codec": "h264/mp4",
        "width": w,
        "height": h,
        "fps": fps,
        "duration_sec": dur,
        "probe_method": "opencv",
    }


def probe_with_winrt(video_path: Path) -> dict:
    ps = f"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Media.Editing.MediaClip, Windows.Media.Editing, ContentType=WindowsRuntime]
$sf = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(video_path).replace("'", "''")}')) ([Windows.Storage.StorageFile])
$clip = Await ([Windows.Media.Editing.MediaClip]::CreateFromFileAsync($sf)) ([Windows.Media.Editing.MediaClip])
$p = $clip.GetVideoEncodingProperties()
$fps = if ($p.FrameRate.Denominator -gt 0) {{ [math]::Round($p.FrameRate.Numerator / $p.FrameRate.Denominator, 2) }} else {{ 0 }}
$dur = [math]::Round($clip.OriginalDuration.TotalSeconds, 1)
Write-Output "$($p.Subtype)|$($p.Width)|$($p.Height)|$fps|$dur"
"""
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or "|" not in res.stdout:
        return {"status": "ERROR", "error": res.stderr.strip()[:120] or "WinRT probe failed"}
    line = [ln.strip() for ln in res.stdout.splitlines() if "|" in ln][-1]
    codec, w, h, fps, dur = line.split("|")[:5]
    return {
        "status": "OK",
        "codec": codec,
        "width": int(w),
        "height": int(h),
        "fps": float(fps),
        "duration_sec": float(dur),
        "probe_method": "winrt",
    }


def inspect_video(video_path: Path) -> dict:
    if has_tool("ffprobe"):
        info = probe_with_ffprobe(video_path)
    elif has_cv2():
        info = probe_with_cv2(video_path)
    else:
        info = probe_with_winrt(video_path)

    st = video_path.stat()
    rec_date, shift = parse_date_shift_from_name(video_path.name, st.st_mtime)
    w = info.get("width", 0)
    h = info.get("height", 0)
    fps = info.get("fps", 0.0)
    dur_s = info.get("duration_sec", 0.0)

    quality_notes = []
    if info.get("status") != "OK":
        quality_notes.append(f"CORRUPT/ERROR: {info.get('error', 'unreadable')}")
    else:
        if w < 1920 or h < 1080:
            quality_notes.append(f"Lower than 1080p ({w}x{h})")
        if fps < 15:
            quality_notes.append(f"Low FPS ({fps})")
        if dur_s < 60:
            quality_notes.append("Short clip (<60s)")

    return {
        "filename": video_path.name,
        "full_path": str(video_path),
        "date": rec_date,
        "shift": shift,
        "size_mb": round(st.st_size / (1024 * 1024), 1),
        "resolution": f"{w}x{h}" if w else "0x0",
        "width": w,
        "height": h,
        "fps": fps,
        "codec": info.get("codec", ""),
        "duration_sec": dur_s,
        "duration_min": round(dur_s / 60.0, 2),
        "status": info.get("status", "ERROR"),
        "quality_note": "; ".join(quality_notes) if quality_notes else "OK",
        "probe_method": info.get("probe_method", ""),
    }


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Generate Week-1 Video Inventory (.csv + .xlsx)")
    ap.add_argument("--videos", type=Path, default=DIRS["raw_videos"], help="Folder containing .mp4 files")
    args = ap.parse_args()

    videos_dir: Path = args.videos
    mp4s = sorted(videos_dir.rglob("*.mp4")) if videos_dir.exists() else []
    if not mp4s:
        print(f"[WARN] No .mp4 files found in {videos_dir}")
        return

    rows = []
    for i, vp in enumerate(mp4s, 1):
        print(f"[{i}/{len(mp4s)}] Inspecting {vp.name}...")
        rows.append(inspect_video(vp))

    df = pd.DataFrame(rows)
    csv_out = DIRS["inventory"] / "inventory.csv"
    xlsx_out = DIRS["inventory"] / "inventory.xlsx"
    df.to_csv(csv_out, index=False)
    df.to_excel(xlsx_out, index=False)

    print("\n=== VIDEO INVENTORY SUMMARY ===")
    print(df[["filename", "date", "shift", "resolution", "fps", "duration_min", "quality_note"]].to_string(index=False))
    print(f"\nSaved CSV  : {csv_out}")
    print(f"Saved Excel: {xlsx_out}")


if __name__ == "__main__":
    main()
