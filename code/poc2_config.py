"""
poc2_config.py — Shared paths, folder initialization, and media helpers for Dinex POC-2.

Works on both:
  - Laptop (Python 3.12 + Pillow + tkinter + Windows Media fallback, no cv2/ffmpeg required)
  - RTX 3050 PC (OpenCV / FFmpeg when available for fast batch processing)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

DATA_ROOT = Path(os.getenv("DINEX_POC_DIR", r"D:\DINEX_POC"))

DIRS = {
    "raw_videos": DATA_ROOT / "01_raw_videos",
    "inventory": DATA_ROOT / "02_video_inventory",
    "roi": DATA_ROOT / "03_roi_config",
    "frames": DATA_ROOT / "04_extracted_frames",
    "crops": DATA_ROOT / "05_table_crops",
    "labeled": DATA_ROOT / "06_labeled_dataset",
    "bbox": DATA_ROOT / "07_bbox_dataset",
    "signals": DATA_ROOT / "07_signals_csv",
    "ground_truth": DATA_ROOT / "08_manual_ground_truth",
    "results": DATA_ROOT / "09_results_reports",
    "models": DATA_ROOT / "models",
    "poc1_weights": DATA_ROOT / "poc1_weights",
}

ROI_CONFIG_PATH = DIRS["roi"] / "stations_roi.json"
LOGIC_CONFIG_PATH = DIRS["roi"] / "logic_config.json"
ROI_PREVIEW_PATH = DIRS["roi"] / "roi_overlay_preview.jpg"
REFERENCE_FRAME_PATH = DIRS["roi"] / "reference_frame.jpg"

# Default shift windows (24h hours)
SHIFT_WINDOWS = [
    ("Shift_A", 7.0, 15.0),     # 07:00 - 15:00 (15:00-15:30 handover treated as Shift B or A)
    ("Shift_B", 15.0, 23.5),    # 15:00 - 23:30
]


def ensure_dirs() -> dict[str, Path]:
    """Create all D:\\DINEX_POC directories if they do not exist."""
    for p in DIRS.values():
        p.mkdir(parents=True, exist_ok=True)
    return DIRS


def has_cv2() -> bool:
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


def has_tool(name: str) -> bool:
    return shutil.which(name) is not None


def infer_shift_from_hour(hour: int, minute: int = 0) -> str:
    t = hour + minute / 60.0
    if 7.0 <= t < 15.25:
        return "Shift_A"
    if 15.25 <= t < 23.5:
        return "Shift_B"
    return "Shift_C_OffHours"


def extract_single_frame_powershell(video_path: Path, out_jpg: Path, sec: float = 30.0) -> tuple[int, int, float]:
    """
    Extract one frame at `sec` using Windows PresentationCore MediaPlayer.
    Returns (width, height, duration_sec).
    """
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    ps_script = f"""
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
$w = $mp.NaturalVideoWidth
$h = $mp.NaturalVideoHeight
$dur = if ($mp.NaturalDuration.HasTimeSpan) {{ $mp.NaturalDuration.TimeSpan.TotalSeconds }} else {{ 0 }}
if ($w -gt 0 -and $h -gt 0) {{
    $target = [Math]::Min([Math]::Max(0, {sec}), [Math]::Max(0, $dur - 1))
    $mp.Position = [TimeSpan]::FromSeconds($target)
    $mp.Play(); $mp.Pause()
    Start-Sleep -Milliseconds 500
    [System.Windows.Threading.Dispatcher]::CurrentDispatcher.Invoke([Action]{{}}, [System.Windows.Threading.DispatcherPriority]::Background)
    $dv = New-Object System.Windows.Media.DrawingVisual
    $dc = $dv.RenderOpen()
    $dc.DrawVideo($mp, (New-Object System.Windows.Rect(0, 0, $w, $h)))
    $dc.Close()
    $rtb = New-Object System.Windows.Media.Imaging.RenderTargetBitmap($w, $h, 96, 96, [System.Windows.Media.PixelFormats]::Pbgra32)
    $rtb.Render($dv)
    $enc = New-Object System.Windows.Media.Imaging.JpegBitmapEncoder
    $enc.QualityLevel = 92
    $enc.Frames.Add([System.Windows.Media.Imaging.BitmapFrame]::Create($rtb))
    $fs = [IO.File]::OpenWrite('{str(out_jpg).replace("'", "''")}')
    $enc.Save($fs); $fs.Close()
}}
$mp.Close()
Write-Output "$w,$h,$dur"
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=True,
    )
    last_line = [ln.strip() for ln in res.stdout.splitlines() if "," in ln][-1]
    w_s, h_s, dur_s = last_line.split(",")[:3]
    return int(w_s), int(h_s), float(dur_s)


def load_roi_config(path: Path = ROI_CONFIG_PATH) -> dict:
    if not path.exists():
        return {"reference_width": 0, "reference_height": 0, "stations": {}, "ignore_masks": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_roi_config(data: dict, path: Path = ROI_CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
