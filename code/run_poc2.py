"""
run_poc2.py — One-command end-to-end runner for Dinex POC-2.

Acceptance criterion (Manager brief):
  "Whole pipeline runs with one command on a new video"

Usage on RTX 3050 PC (full YOLO + motion + state machine + report):
  python run_poc2.py --video D:/DINEX_POC/01_raw_videos/raw_2026-12-08_15-00-00.mp4 --weights D:/DINEX_POC/models/best_poc2.pt

Usage on Laptop CPU (over already-extracted frames):
  python run_poc2.py --cpu-frames --prefix 20261208
"""

from __future__ import annotations

import argparse
import importlib
from pathlib import Path

from poc2_config import DIRS, ROI_CONFIG_PATH, ensure_dirs, load_roi_config

sig_mod = importlib.import_module("05_extract_signals")
log_mod = importlib.import_module("06_logic_engine")
val_mod = importlib.import_module("07_validate")


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Dinex POC-2 One-Command Pipeline")
    ap.add_argument("--video", type=Path, help="New MP4 video path (RTX 3050 YOLO mode)")
    ap.add_argument("--weights", type=Path, default=DIRS["models"] / "best_poc2.pt")
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--cpu-frames", action="store_true", help="Run CPU motion baseline on extracted frames")
    ap.add_argument("--prefix", default="", help="Frame filename prefix filter in --cpu-frames mode")
    ap.add_argument("--gt", type=Path, help="Optional manual ground-truth CSV for validation")
    args = ap.parse_args()

    cfg = load_roi_config(ROI_CONFIG_PATH)
    if not cfg.get("stations"):
        raise RuntimeError(f"No ROIs configured in {ROI_CONFIG_PATH}")

    if args.cpu_frames or not args.video:
        tag = args.prefix or "all_extracted"
        sig_csv = DIRS["signals"] / f"signals_cpu_{tag}.csv"
        sig_mod.extract_from_frames_cpu(DIRS["frames"], cfg, sig_csv, filter_prefix=args.prefix)
    else:
        tag = args.video.stem
        sig_csv = DIRS["signals"] / f"signals_yolo_{tag}.csv"
        sig_mod.extract_from_video_yolo(args.video, cfg, sig_csv, args.weights, sample_fps=args.fps)

    iv_csv, sum_csv, rep_md = log_mod.run_logic(sig_csv, tag)
    if args.gt and args.gt.exists():
        val_mod.validate(iv_csv, args.gt)

    print("\nPipeline complete.")
    print(f"  Signals : {sig_csv}")
    print(f"  Summary : {sum_csv}")
    print(f"  Report  : {rep_md}")


if __name__ == "__main__":
    main()
