"""
08_rtx3050_train_yolo.py — Run on the RTX 3050 PC (`IN-W11-ONEBOX`) to train the real POC-2 YOLO detector.

Builds a strict DAY / SHIFT-BLOCK train-val split (never random neighboring-frame splitting!)
from `D:\\DINEX_POC\\07_bbox_dataset\\`, generates `dataset.yaml`, and trains YOLOv8s.

Classes (matching Tejas's approved spec):
  0: part
  1: h1
  2: h2
  3: h3
  4: welding
  5: hammer
  6: unsure

Usage on NVIDIA RTX 3050 PC:
  pip install -r requirements_rtx3050.txt
  python 08_rtx3050_train_yolo.py --val-prefix 20261208_Shift_B --epochs 80
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from poc2_config import DIRS, ensure_dirs

CLASSES = ["part", "h1", "h2", "h3", "welding", "hammer", "unsure"]


def prepare_day_split_dataset(val_prefix: str) -> tuple[Path, int, int]:
    """Copy labeled images & labels into train/val folders using strict day/shift split."""
    bbox_root = DIRS["bbox"]
    yolo_ds = DIRS["models"] / "yolo_poc2_dataset"
    for split in ("train", "val"):
        for sub in ("images", "labels"):
            d = yolo_ds / split / sub
            if d.exists():
                shutil.rmtree(d)
            d.mkdir(parents=True, exist_ok=True)

    n_train, n_val = 0, 0
    for lbl_path in sorted(bbox_root.glob("*/labels/*.txt")):
        img_path = lbl_path.parent.parent / "images" / f"{lbl_path.stem}.jpg"
        if not img_path.exists():
            continue
        split = "val" if val_prefix in img_path.name else "train"
        shutil.copy2(img_path, yolo_ds / split / "images" / img_path.name)
        shutil.copy2(lbl_path, yolo_ds / split / "labels" / lbl_path.name)
        if split == "val":
            n_val += 1
        else:
            n_train += 1

    yaml_path = yolo_ds / "dataset.yaml"
    yaml_lines = [
        f"path: {yolo_ds.resolve().as_posix()}",
        "train: train/images",
        "val: val/images",
        "",
        f"nc: {len(CLASSES)}",
        "names:",
    ]
    for i, c in enumerate(CLASSES):
        yaml_lines.append(f"  {i}: {c}")
    yaml_path.write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    return yaml_path, n_train, n_val


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Train YOLOv8 on RTX 3050 PC using day-split dataset")
    ap.add_argument("--val-prefix", default="20261208_Shift_B", help="Date/shift block held out for validation")
    ap.add_argument("--base-model", default="yolov8s.pt")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--prepare-only", action="store_true", help="Only build train/val dataset.yaml without training")
    args = ap.parse_args()

    yaml_path, n_train, n_val = prepare_day_split_dataset(args.val_prefix)
    print(f"Prepared dataset.yaml at {yaml_path} (train={n_train}, val={n_val}, val_prefix={args.val_prefix})")
    if n_train < 20 or n_val < 5:
        print("[NOTE] Label more frames first (recommended >=100 train, >=30 held-out val) before serious training!")
    if args.prepare_only:
        return

    from ultralytics import YOLO
    model = YOLO(args.base_model)
    results = model.train(
        data=str(yaml_path),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=0,
        project=str(DIRS["models"] / "runs"),
        name="dinex_poc2_yolov8",
        exist_ok=True,
    )
    best_pt = Path(results.save_dir) / "weights" / "best.pt"
    if best_pt.exists():
        target = DIRS["models"] / "best_poc2.pt"
        shutil.copy2(best_pt, target)
        print(f"Copied trained model to: {target}")


if __name__ == "__main__":
    main()
