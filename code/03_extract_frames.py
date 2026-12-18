"""
03_extract_frames.py — Extract 1 frame every N seconds (default 5s) across videos
and auto-crop each station's part_roi ready for offline labeling.

Filenames follow: YYYYMMDD_ShiftX_HHMMSS.jpg (and crops: YYYYMMDD_ShiftX_S1_HHMMSS.jpg)
so train/val/test splits can always be done by recording DAY without data leakage.

Works with OpenCV (`cv2`), FFmpeg, OR Windows built-in MediaPlayer fallback.

Usage:
    python 03_extract_frames.py
    python 03_extract_frames.py --interval 5 --max-frames 200
"""

from __future__ import annotations

import argparse
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from PIL import Image

from poc2_config import (
    DIRS,
    ensure_dirs,
    has_cv2,
    has_tool,
    infer_shift_from_hour,
    load_roi_config,
)


def parse_video_start(video_path: Path) -> datetime:
    name = video_path.name
    m1 = re.search(r"(\d{4})-(\d{2})-(\d{2})[_-](\d{2})-(\d{2})-(\d{2})", name)
    if m1:
        return datetime(*map(int, m1.groups()))
    m2 = re.search(r"(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})", name)
    if m2:
        return datetime(*map(int, m2.groups()))
    return datetime.fromtimestamp(video_path.stat().st_mtime)


def crop_station_tables(frame_img: Image.Image, roi_cfg: dict, base_stem: str, date_str: str, shift: str, time_str: str):
    w, h = frame_img.size
    for st_id, st in roi_cfg.get("stations", {}).items():
        pts_norm = st.get("part_roi")
        if not pts_norm or len(pts_norm) < 3:
            continue
        xs = [int(xn * w) for xn, _ in pts_norm]
        ys = [int(yn * h) for _, yn in pts_norm]
        x1, x2 = max(0, min(xs)), min(w, max(xs))
        y1, y2 = max(0, min(ys)), min(h, max(ys))
        if x2 <= x1 or y2 <= y1:
            continue
        crop_dir = DIRS["crops"] / st_id
        crop_dir.mkdir(parents=True, exist_ok=True)
        crop_name = f"{date_str}_{shift}_{st_id}_{time_str}.jpg"
        frame_img.crop((x1, y1, x2, y2)).save(crop_dir / crop_name, quality=92)


def extract_with_cv2(
    video_path: Path, start_dt: datetime, interval_sec: int, max_frames: int, roi_cfg: dict,
    start_sec: int = 0, end_sec: int = 0
) -> int:
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  [ERROR] Cannot open {video_path}")
        return 0
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step_frames = max(1, int(round(fps * interval_sec)))

    saved = 0
    frame_idx = max(0, int(round(fps * start_sec)))
    end_frame = int(round(fps * end_sec)) if end_sec > 0 else total
    end_frame = min(total, end_frame)
    while frame_idx < end_frame:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, bgr = cap.read()
        if not ok:
            break
        cur_dt = start_dt + timedelta(seconds=frame_idx / fps)
        date_str = cur_dt.strftime("%Y%m%d")
        time_str = cur_dt.strftime("%H%M%S")
        shift = infer_shift_from_hour(cur_dt.hour, cur_dt.minute)
        fname = f"{date_str}_{shift}_{time_str}.jpg"
        out_frame = DIRS["frames"] / fname
        cv2.imwrite(str(out_frame), bgr)

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        crop_station_tables(Image.fromarray(rgb), roi_cfg, video_path.stem, date_str, shift, time_str)
        saved += 1
        if max_frames and saved >= max_frames:
            break
        frame_idx += step_frames

    cap.release()
    return saved


def extract_with_powershell(
    video_path: Path, start_dt: datetime, interval_sec: int, max_frames: int, roi_cfg: dict,
    start_sec: int = 0, end_sec: int = 0
) -> int:
    temp_dir = DIRS["frames"] / "_tmp_extract"
    temp_dir.mkdir(parents=True, exist_ok=True)
    for old in temp_dir.glob("*.jpg"):
        old.unlink()

    ps = f"""
Add-Type -AssemblyName PresentationCore, PresentationFramework, WindowsBase
$mp = New-Object System.Windows.Media.MediaPlayer
$mp.ScrubbingEnabled = $true
$mp.IsMuted = $true
$mp.Open([Uri]'{str(video_path).replace("'", "''")}')
$sw = [Diagnostics.Stopwatch]::StartNew()
while ((-not $mp.NaturalDuration.HasTimeSpan) -and $sw.Elapsed.TotalSeconds -lt 15) {{
    Start-Sleep -Milliseconds 100
    [System.Windows.Threading.Dispatcher]::CurrentDispatcher.Invoke([Action]{{}}, [System.Windows.Threading.DispatcherPriority]::Background)
}}
$w = $mp.NaturalVideoWidth; $h = $mp.NaturalVideoHeight
$dur = if ($mp.NaturalDuration.HasTimeSpan) {{ [int]$mp.NaturalDuration.TimeSpan.TotalSeconds }} else {{ 0 }}
$stopAt = if ({end_sec} -gt 0 -and {end_sec} -lt $dur) {{ {end_sec} }} else {{ $dur }}
$count = 0
for ($sec = {start_sec}; $sec -lt $stopAt; $sec += {interval_sec}) {{
    $mp.Position = [TimeSpan]::FromSeconds($sec)
    $mp.Play(); $mp.Pause()
    Start-Sleep -Milliseconds 220
    [System.Windows.Threading.Dispatcher]::CurrentDispatcher.Invoke([Action]{{}}, [System.Windows.Threading.DispatcherPriority]::Background)
    $dv = New-Object System.Windows.Media.DrawingVisual
    $dc = $dv.RenderOpen()
    $dc.DrawVideo($mp, (New-Object System.Windows.Rect(0, 0, $w, $h)))
    $dc.Close()
    $rtb = New-Object System.Windows.Media.Imaging.RenderTargetBitmap($w, $h, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
    $rtb.Render($dv)
    $enc = New-Object System.Windows.Media.Imaging.JpegBitmapEncoder
    $enc.QualityLevel = 90
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($rtb))
    $out = Join-Path '{str(temp_dir).replace("'", "''")}' ("sec_{{0:D6}}.jpg" -f $sec)
    $fs = [IO.File]::OpenWrite($out)
    $enc.Save($fs); $fs.Close()
    $count++
    if ({max_frames} -gt 0 -and $count -ge {max_frames}) {{ break }}
}}
$mp.Close()
Write-Output "EXTRACTED:$count"
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)

    saved = 0
    for tmp_jpg in sorted(temp_dir.glob("sec_*.jpg")):
        sec = int(tmp_jpg.stem.split("_")[1])
        cur_dt = start_dt + timedelta(seconds=sec)
        date_str = cur_dt.strftime("%Y%m%d")
        time_str = cur_dt.strftime("%H%M%S")
        shift = infer_shift_from_hour(cur_dt.hour, cur_dt.minute)
        final_frame = DIRS["frames"] / f"{date_str}_{shift}_{time_str}.jpg"
        if final_frame.exists():
            final_frame.unlink()
        tmp_jpg.rename(final_frame)

        im = Image.open(final_frame).convert("RGB")
        crop_station_tables(im, roi_cfg, video_path.stem, date_str, shift, time_str)
        saved += 1
    return saved


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Extract 1 frame every N seconds and crop station tables")
    ap.add_argument("--videos", type=Path, default=DIRS["raw_videos"])
    ap.add_argument("--interval", type=int, default=5, help="Seconds between frames (default 5)")
    ap.add_argument("--max-frames", type=int, default=0, help="Optional limit per video (0 = all)")
    ap.add_argument("--start-sec", type=int, default=0, help="Start offset in seconds (default 0)")
    ap.add_argument("--end-sec", type=int, default=0, help="End offset in seconds (0 = end of video)")
    ap.add_argument("--match", default="", help="Optional substring filter on filename")
    args = ap.parse_args()

    roi_cfg = load_roi_config()
    if not roi_cfg.get("stations"):
        print("[WARN] No stations found in stations_roi.json! Run 02_roi_setup.py first if you want table crops.")

    mp4s = sorted(args.videos.rglob("*.mp4")) if args.videos.exists() else []
    if args.match:
        mp4s = [p for p in mp4s if args.match in p.name]
    if not mp4s:
        print(f"[WARN] No .mp4 files in {args.videos}")
        return

    total_saved = 0
    for vp in mp4s:
        start_dt = parse_video_start(vp)
        print(f"Processing {vp.name} (start={start_dt:%Y-%m-%d %H:%M:%S}, interval={args.interval}s)...")
        if has_cv2():
            n = extract_with_cv2(vp, start_dt, args.interval, args.max_frames, roi_cfg, args.start_sec, args.end_sec)
        else:
            n = extract_with_powershell(vp, start_dt, args.interval, args.max_frames, roi_cfg, args.start_sec, args.end_sec)
        print(f"  -> Saved {n} frames.")
        total_saved += n

    print(f"\nDone! Total frames: {total_saved}")
    print(f"Frames folder: {DIRS['frames']}")
    print(f"Crops folder : {DIRS['crops']}")


if __name__ == "__main__":
    main()
