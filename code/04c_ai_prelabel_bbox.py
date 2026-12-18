"""
04c_ai_prelabel_bbox.py — Run on IN-W11-ONEBOX (RTX 3050 PC) to auto-generate
initial bounding boxes + model Trust/Confidence scores (`part`, `h1`, `h2`, `welding`, `hammer`).

Uses:
  - Pretrained yolo11n.pt (or yolov8n.pt) -> `person` boxes assigned left-to-right as h1, h2, h3
  - POC-1 weights (best_OM_ftuned.pt + best.pt) -> Welding / Hammer / Job hints

Then open `python 04b_bbox_annotator.py --station station_1` on your laptop to
review the Trust Scores and fix/confirm boxes!

Usage (on RTX 3050 PC):
    python 04c_ai_prelabel_bbox.py --station station_1 --limit 100
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from PIL import Image, ImageDraw
from ultralytics import YOLO

from poc2_config import DATA_ROOT, DIRS, ensure_dirs

BBOX_ROOT = DATA_ROOT / "07_bbox_dataset"
CLASSES = ["part", "h1", "h2", "h3", "welding", "hammer", "unsure"]
COLOR_MAP = {
    "part": "#22c55e", "h1": "#38bdf8", "h2": "#60a5fa",
    "h3": "#a78bfa", "welding": "#facc15", "hammer": "#fb923c", "unsure": "#ef4444",
}


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="AI Pre-Labeler with Trust Scores")
    ap.add_argument("--station", default="station_1")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--conf", type=float, default=0.30)
    args = ap.parse_args()

    poc1_dir = Path(__file__).resolve().parent.parent
    weights_dir = DIRS.get("poc1_weights", DATA_ROOT / "poc1_weights")
    best_pt = weights_dir / "best.pt" if (weights_dir / "best.pt").exists() else (poc1_dir / "best.pt")
    om_pt = weights_dir / "best_OM_ftuned.pt" if (weights_dir / "best_OM_ftuned.pt").exists() else (poc1_dir / "best_OM_ftuned.pt")
    person_model = YOLO("yolo11n.pt")
    hw_model = YOLO(str(best_pt)) if best_pt.exists() else None
    om_model = YOLO(str(om_pt)) if om_pt.exists() else None

    src_dir = DIRS["crops"] / args.station
    out_dir = BBOX_ROOT / args.station
    for sub in ("images", "labels", "metadata", "previews"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    (out_dir / "classes.txt").write_text("\n".join(CLASSES) + "\n", encoding="utf-8")

    imgs = sorted(src_dir.glob("*.jpg"))[: args.limit]
    for img_path in imgs:
        im = Image.open(img_path).convert("RGB")
        w, h = im.size
        boxes = []

        # 1. Pretrained person detections -> h1, h2, h3 sorted left-to-right
        res_p = person_model.predict(str(img_path), classes=[0], conf=args.conf, verbose=False)[0]
        p_list = []
        for b in res_p.boxes:
            x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
            p_list.append((x1, y1, x2, y2, float(b.conf[0])))
        p_list.sort(key=lambda t: t[0])
        for idx, (x1, y1, x2, y2, conf) in enumerate(p_list[:3]):
            boxes.append({"cls": f"h{idx + 1}", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "trust": round(conf, 2), "source": "ai"})

        # 2. Optional POC-1 hints for welding / hammer / job
        for m in (om_model, hw_model):
            if m is None:
                continue
            res_m = m.predict(str(img_path), conf=args.conf, verbose=False)[0]
            for b in res_m.boxes:
                raw_cls = m.names.get(int(b.cls[0]), "").lower()
                mapped = "part" if raw_cls == "job" else (raw_cls if raw_cls in ("welding", "hammer") else None)
                if mapped:
                    x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())
                    boxes.append({"cls": mapped, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "trust": round(float(b.conf[0]), 2), "source": "ai"})

        shutil.copy2(img_path, out_dir / "images" / img_path.name)
        yolo_lines = []
        for b in boxes:
            cid = CLASSES.index(b["cls"])
            xc = ((b["x1"] + b["x2"]) / 2.0) / w
            yc = ((b["y1"] + b["y2"]) / 2.0) / h
            bw = (b["x2"] - b["x1"]) / w
            bh = (b["y2"] - b["y1"]) / h
            yolo_lines.append(f"{cid} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}")

        (out_dir / "labels" / f"{img_path.stem}.txt").write_text("\n".join(yolo_lines) + ("\n" if yolo_lines else ""), encoding="utf-8")
        (out_dir / "metadata" / f"{img_path.stem}.json").write_text(
            json.dumps({"image": img_path.name, "width": w, "height": h, "boxes": boxes}, indent=2),
            encoding="utf-8",
        )

        scale_p = 2 if w < 500 else 1
        prev = im.resize((w * scale_p, h * scale_p), Image.Resampling.LANCZOS)
        d = ImageDraw.Draw(prev)
        for b in boxes:
            col = COLOR_MAP[b["cls"]]
            x1, y1, x2, y2 = b["x1"] * scale_p, b["y1"] * scale_p, b["x2"] * scale_p, b["y2"] * scale_p
            d.rectangle([x1, y1, x2, y2], outline=col, width=3)
            txt = f"{b['cls']} {b['trust']:.2f}"
            d.rectangle([x1, max(0, y1 - 18), x1 + len(txt) * 7 + 8, max(18, y1)], fill=col)
            d.text((x1 + 4, max(2, y1 - 15)), txt, fill=(0, 0, 0))
        prev.save(out_dir / "previews" / img_path.name, quality=92)

    print(f"Pre-labeled {len(imgs)} images into {out_dir}")


if __name__ == "__main__":
    main()
