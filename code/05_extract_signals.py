"""
05_extract_signals.py — Extract per-station time-series signals to CSV.

Keeps signal extraction separate from the VA/NVA logic engine so thresholds
can be tuned in `06_logic_engine.py` without re-running video/YOLO inference.

Modes:
  --mode frames_cpu  : Runs on Laptop CPU using Pillow + NumPy over `04_extracted_frames/`
  --mode video_yolo  : Runs on RTX 3050 PC using OpenCV + trained Ultralytics YOLO at 2-5 FPS

Output CSV columns:
  timestamp_sec, clock_str, date_str, shift, station_id, frame_quality,
  motion_energy, arc_flash_px, part_prob, person_in_roi,
  h1_conf, h2_conf, welding_conf, hammer_conf, model_mode
"""

from __future__ import annotations

import argparse
import csv
import re
from datetime import datetime
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

from poc2_config import DIRS, ROI_CONFIG_PATH, ensure_dirs, load_roi_config


FRAME_RE = re.compile(r"^(\d{8})_(Shift_[A-Za-z0-9_]+)_(\d{6})\.jpg$")


def build_station_masks(cfg: dict, w: int, h: int) -> dict[str, np.ndarray]:
    """Rasterize boolean pixel masks per station, subtracting all ignore_masks."""
    masks: dict[str, np.ndarray] = {}
    for st_id, st in sorted(cfg.get("stations", {}).items()):
        m = Image.new("L", (w, h), 0)
        poly = st.get("activity_roi") or st["part_roi"]
        pts = [(int(round(p[0] * w)), int(round(p[1] * h))) for p in poly]
        ImageDraw.Draw(m).polygon(pts, fill=255)
        for ig in cfg.get("ignore_masks", []):
            ipts = [(int(round(p[0] * w)), int(round(p[1] * h))) for p in ig["points_norm"]]
            ImageDraw.Draw(m).polygon(ipts, fill=0)
        masks[st_id] = np.array(m) > 0
    return masks


def check_frame_quality(gray: np.ndarray, prev_gray: np.ndarray | None) -> str:
    """Detect black/corrupted or frozen video frames so they become UNKNOWN, never NVA."""
    mean_val = float(gray.mean())
    std_val = float(gray.std())
    if mean_val < 12.0 or std_val < 5.0:
        return "BLACK_OR_CORRUPT"
    if prev_gray is not None:
        global_diff = float(np.abs(gray - prev_gray).mean())
        if global_diff < 0.05:
            return "FROZEN_FRAME"
    return "OK"


def parse_frame_meta(name: str, fallback_idx: int) -> tuple[int, str, str, str]:
    m = FRAME_RE.match(name)
    if not m:
        return fallback_idx * 5, f"idx_{fallback_idx:05d}", "unknown", "unknown"
    date_s, shift_s, hms = m.group(1), m.group(2), m.group(3)
    hh, mm, ss = int(hms[0:2]), int(hms[2:4]), int(hms[4:6])
    sec = hh * 3600 + mm * 60 + ss
    return sec, f"{hh:02d}:{mm:02d}:{ss:02d}", date_s, shift_s


def extract_from_frames_cpu(
    frames_dir: Path,
    cfg: dict,
    out_csv: Path,
    filter_prefix: str = "",
    diff_thresh: float = 18.0,
) -> Path:
    """CPU signal extraction over extracted JPEG frames (runs on laptop without GPU/cv2)."""
    imgs = sorted(frames_dir.glob("*.jpg"))
    if filter_prefix:
        imgs = [p for p in imgs if p.name.startswith(filter_prefix)]
    if not imgs:
        raise FileNotFoundError(f"No frames matching '{filter_prefix}' in {frames_dir}")

    first = Image.open(imgs[0]).convert("RGB")
    w, h = first.size
    masks = build_station_masks(cfg, w, h)

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    prev_gray: np.ndarray | None = None
    prev_date: str | None = None
    base_sec: int | None = None

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp_sec", "clock_str", "date_str", "shift", "station_id",
            "frame_quality", "motion_energy", "arc_flash_px", "part_prob",
            "person_in_roi", "h1_conf", "h2_conf", "welding_conf", "hammer_conf",
            "model_mode",
        ])

        for idx, img_path in enumerate(imgs):
            sec, clock_str, date_s, shift_s = parse_frame_meta(img_path.name, idx)
            if prev_date != date_s:
                prev_gray = None
                prev_date = date_s
                base_sec = sec
            rel_sec = sec - (base_sec or sec)

            arr = np.array(Image.open(img_path).convert("RGB"), dtype=np.int16)
            gray = arr.mean(axis=2)
            quality = check_frame_quality(gray, prev_gray)

            diff = np.abs(gray - prev_gray) if prev_gray is not None else None
            bright = (arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)

            for st_id, mask in masks.items():
                if quality != "OK":
                    motion_pct = 0.0
                    arc_px = 0
                else:
                    motion_pct = float((diff[mask] > diff_thresh).mean() * 100.0) if diff is not None else 0.0
                    arc_px = int(bright[mask].sum())

                writer.writerow([
                    f"{rel_sec:.1f}", clock_str, date_s, shift_s, st_id,
                    quality, f"{motion_pct:.2f}", arc_px,
                    "-1.0", "-1", "-1.0", "-1.0", "-1.0", "-1.0",
                    "frames_cpu_motion_only",
                ])

            prev_gray = gray

    print(f"Saved CPU signal CSV ({len(imgs)} frames x {len(masks)} stations): {out_csv}")
    return out_csv


def extract_from_video_yolo(
    video_path: Path,
    cfg: dict,
    out_csv: Path,
    weights_path: Path | None,
    sample_fps: float = 2.0,
    conf_thresh: float = 0.30,
    diff_thresh: float = 18.0,
) -> Path:
    """
    RTX 3050 PC extractor: decodes MP4 at `sample_fps`, runs trained POC-2 YOLOv8 model
    (or pretrained yolov8s.pt for person-only fallback), and computes masked motion energy.
    """
    import cv2
    from ultralytics import YOLO

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    native_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, int(round(native_fps / sample_fps)))
    masks = build_station_masks(cfg, w, h)

    # Precompute station bounding rectangles & polygon point lists for fast containment checks
    st_polys = {
        st_id: np.array([(int(round(p[0] * w)), int(round(p[1] * h))) for p in (st.get("activity_roi") or st["part_roi"])], dtype=np.int32)
        for st_id, st in cfg.get("stations", {}).items()
    }

    if weights_path and weights_path.exists():
        model = YOLO(str(weights_path))
        mode_tag = f"yolo_custom:{weights_path.name}"
        custom_model = True
    else:
        model = YOLO("yolov8s.pt")
        mode_tag = "yolo_pretrained_person_only"
        custom_model = False

    # Parse date/shift from filename if raw_YYYY-MM-DD_HH-MM-SS.mp4
    m = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})", video_path.name)
    date_s = m.group(1).replace("-", "") if m else datetime.now().strftime("%Y%m%d")
    start_sec = (int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4))) if m else 0
    shift_s = "Shift_A" if (7 <= (start_sec // 3600) < 15) else "Shift_B"

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    prev_gray: np.ndarray | None = None
    frame_idx = 0
    sampled = 0

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp_sec", "clock_str", "date_str", "shift", "station_id",
            "frame_quality", "motion_energy", "arc_flash_px", "part_prob",
            "person_in_roi", "h1_conf", "h2_conf", "welding_conf", "hammer_conf",
            "model_mode",
        ])

        while True:
            ret, bgr = cap.read()
            if not ret:
                break
            if frame_idx % step != 0:
                frame_idx += 1
                continue

            ts_sec = frame_idx / native_fps
            abs_sec = int(round(start_sec + ts_sec)) % 86400
            clock_str = f"{abs_sec // 3600:02d}:{(abs_sec % 3600) // 60:02d}:{abs_sec % 60:02d}"

            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.int16)
            quality = check_frame_quality(gray, prev_gray)
            diff = np.abs(gray - prev_gray) if prev_gray is not None else None
            bright = (bgr[:, :, 0] > 235) & (bgr[:, :, 1] > 235) & (bgr[:, :, 2] > 235)

            # Run YOLO detection once on full frame
            dets = []
            if quality == "OK":
                res = model.predict(bgr, conf=conf_thresh, verbose=False)[0]
                for box in res.boxes:
                    cls_name = model.names.get(int(box.cls[0]), "").lower()
                    x1, y1, x2, y2 = box.xyxy[0].tolist()
                    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                    dets.append((cls_name, float(box.conf[0]), cx, cy))

            for st_id, mask in masks.items():
                poly = st_polys[st_id]
                motion_pct = float((diff[mask] > diff_thresh).mean() * 100.0) if (quality == "OK" and diff is not None) else 0.0
                arc_px = int(bright[mask].sum()) if quality == "OK" else 0

                part_conf = -1.0 if not custom_model else 0.0
                h_confs: list[float] = []
                weld_conf = 0.0 if custom_model else -1.0
                ham_conf = 0.0 if custom_model else -1.0

                for cls_name, conf, cx, cy in dets:
                    if cv2.pointPolygonTest(poly, (cx, cy), False) < 0:
                        continue
                    if cls_name == "part":
                        part_conf = max(part_conf, conf)
                    elif cls_name in ("h1", "h2", "h3", "person"):
                        h_confs.append(conf)
                    elif cls_name == "welding":
                        weld_conf = max(weld_conf, conf)
                    elif cls_name == "hammer":
                        ham_conf = max(ham_conf, conf)

                person_in = 1 if len(h_confs) > 0 else 0
                h1_c = h_confs[0] if len(h_confs) >= 1 else 0.0
                h2_c = h_confs[1] if len(h_confs) >= 2 else 0.0

                writer.writerow([
                    f"{ts_sec:.2f}", clock_str, date_s, shift_s, st_id,
                    quality, f"{motion_pct:.2f}", arc_px, f"{part_conf:.2f}",
                    person_in, f"{h1_c:.2f}", f"{h2_c:.2f}", f"{weld_conf:.2f}", f"{ham_conf:.2f}",
                    mode_tag,
                ])

            prev_gray = gray
            frame_idx += 1
            sampled += 1

    cap.release()
    print(f"Saved GPU/YOLO signal CSV ({sampled} frames x {len(masks)} stations): {out_csv}")
    return out_csv


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Dinex POC-2 Signal Extractor")
    ap.add_argument("--mode", choices=["frames_cpu", "video_yolo"], default="frames_cpu")
    ap.add_argument("--prefix", default="", help="Filename prefix filter for frames_cpu, e.g. 20261208")
    ap.add_argument("--video", type=Path, help="Input MP4 path for video_yolo mode")
    ap.add_argument("--weights", type=Path, default=DIRS["models"] / "best_poc2.pt")
    ap.add_argument("--fps", type=float, default=2.0, help="Sampling FPS for video_yolo mode")
    ap.add_argument("--conf", type=float, default=0.30)
    ap.add_argument("--out", type=Path, help="Output CSV path")
    args = ap.parse_args()

    cfg = load_roi_config(ROI_CONFIG_PATH)
    if not cfg.get("stations"):
        raise RuntimeError(f"No stations defined in {ROI_CONFIG_PATH}")

    if args.mode == "frames_cpu":
        tag = args.prefix or "all_extracted"
        out_csv = args.out or (DIRS["signals"] / f"signals_cpu_{tag}.csv")
        extract_from_frames_cpu(DIRS["frames"], cfg, out_csv, filter_prefix=args.prefix)
    else:
        if not args.video:
            raise ValueError("--video is required in video_yolo mode")
        out_csv = args.out or (DIRS["signals"] / f"signals_yolo_{args.video.stem}.csv")
        extract_from_video_yolo(args.video, cfg, out_csv, args.weights, sample_fps=args.fps, conf_thresh=args.conf)


if __name__ == "__main__":
    main()
