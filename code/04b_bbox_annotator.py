"""
04b_bbox_annotator.py — Offline YOLO Bounding-Box Annotator with Trust/Confidence Scores (tkinter + Pillow).

Zero GPU, zero Docker, zero pip needed. Designed for labeling:
  [1] part      (Product / OneBox / Shell)
  [2] h1        (Human / Operator 1)
  [3] h2        (Human / Operator 2)
  [4] h3        (Human / Operator 3)
  [5] welding   (Welding torch / arc / helmet in use — skip if unsure)
  [6] hammer    (Hammer / fitment tool — skip if unsure)
  [7] unsure    (Occluded / unclear area)

Saves standard YOLO format:
  D:\\DINEX_POC\\07_bbox_dataset\\<station>\\
    ├── classes.txt
    ├── images\\      (clean copies of labeled images)
    ├── labels\\      (YOLO .txt: class_id xc yc w h)
    ├── metadata\\    (.json with trust/confidence scores & source: manual/ai)
    └── previews\\    (images with bounding boxes + trust scores drawn for review)

Usage:
    python 04b_bbox_annotator.py --station station_1
    python 04b_bbox_annotator.py --source frames
"""

from __future__ import annotations

import argparse
import json
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from PIL import Image, ImageDraw, ImageTk

from poc2_config import DATA_ROOT, DIRS, ensure_dirs

BBOX_ROOT = DATA_ROOT / "07_bbox_dataset"

CLASSES = [
    ("part", "#22c55e"),
    ("h1", "#38bdf8"),
    ("h2", "#60a5fa"),
    ("h3", "#a78bfa"),
    ("welding", "#facc15"),
    ("hammer", "#fb923c"),
    ("unsure", "#ef4444"),
]
CLASS_NAMES = [c[0] for c in CLASSES]
COLOR_MAP = {c[0]: c[1] for c in CLASSES}


class BBoxAnnotatorApp:
    def __init__(self, root: tk.Tk, source_mode: str, station_list: list[str], init_station: str):
        self.root = root
        self.root.title("Dinex POC-2 — YOLO Bounding-Box Annotator (with Trust Score)")
        self.root.configure(bg="#111827")

        self.source_mode = source_mode
        self.stations = station_list
        self.station_var = tk.StringVar(value=init_station)
        self.active_cls = tk.StringVar(value="part")
        self.manual_trust = tk.DoubleVar(value=1.00)
        self.filter_unlabeled = tk.BooleanVar(value=False)

        self.images: list[Path] = []
        self.idx = 0
        self.boxes: list[dict] = []  # {cls, x1, y1, x2, y2, trust, source}
        self.selected_box_idx: int | None = None
        self.drag_start: tuple[int, int] | None = None
        self.temp_rect_id = None

        self._build_ui()
        self._load_dataset(init_station)

    def _build_ui(self):
        top = tk.Frame(self.root, bg="#1f2937", pady=8, padx=12)
        top.pack(fill="x")

        if self.source_mode == "crops":
            tk.Label(top, text="Station:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(side="left")
            cb = ttk.Combobox(top, textvariable=self.station_var, values=self.stations, state="readonly", width=14)
            cb.pack(side="left", padx=(6, 14))
            cb.bind("<<ComboboxSelected>>", lambda e: self._load_dataset(self.station_var.get()))

        self.prog_var = tk.StringVar()
        tk.Label(top, textvariable=self.prog_var, font=("Segoe UI", 10, "bold"), fg="#f9fafb", bg="#1f2937").pack(side="left")

        tk.Checkbutton(
            top, text="Only Unlabeled", variable=self.filter_unlabeled, command=lambda: self._load_dataset(self.station_var.get()),
            fg="#fde047", bg="#1f2937", selectcolor="#111827", activebackground="#1f2937", font=("Segoe UI", 9, "bold")
        ).pack(side="right")

        main = tk.Frame(self.root, bg="#111827")
        main.pack(fill="both", expand=True, padx=10, pady=8)

        self.canvas = tk.Canvas(main, width=920, height=560, bg="#000000", highlightthickness=1, highlightbackground="#374151")
        self.canvas.pack(side="left", padx=(0, 12))
        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)
        self.canvas.bind("<Button-3>", self._on_right_click)

        side = tk.Frame(main, bg="#1f2937", width=295)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="1. Pick Class (Keys 1–7):", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        for i, (cname, col) in enumerate(CLASSES, 1):
            tk.Radiobutton(
                side, text=f"[{i}] {cname}", variable=self.active_cls, value=cname,
                fg=col, bg="#1f2937", selectcolor="#111827", activebackground="#1f2937",
                font=("Segoe UI", 10, "bold"), anchor="w"
            ).pack(fill="x", padx=12, pady=1)

        tk.Label(side, text="2. Visibility / Trust Score:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(10, 2)
        )
        t_row = tk.Frame(side, bg="#1f2937")
        t_row.pack(fill="x", padx=12)
        tk.Radiobutton(t_row, text="Clear (1.00)", variable=self.manual_trust, value=1.00, fg="#86efac", bg="#1f2937", selectcolor="#111827", font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Radiobutton(t_row, text="Partial (0.60)", variable=self.manual_trust, value=0.60, fg="#fde047", bg="#1f2937", selectcolor="#111827", font=("Segoe UI", 9, "bold")).pack(side="right")

        tk.Label(side, text="Boxes in Current Image:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(10, 2)
        )
        self.box_list = tk.Listbox(side, height=7, bg="#111827", fg="#f9fafb", selectbackground="#2563eb", font=("Consolas", 9))
        self.box_list.pack(fill="x", padx=12, pady=(0, 6))
        self.box_list.bind("<<ListboxSelect>>", self._on_list_select)

        b_cfg = {"font": ("Segoe UI", 9, "bold"), "bd": 0, "pady": 6, "cursor": "hand2"}
        tk.Button(side, text="Delete Selected Box (Del / Right-Click)", bg="#dc2626", fg="white", command=self.delete_selected, **b_cfg).pack(fill="x", padx=12, pady=2)
        tk.Button(side, text="Undo Last Box (Z)", bg="#4b5563", fg="white", command=self.undo_box, **b_cfg).pack(fill="x", padx=12, pady=2)
        tk.Button(side, text="Save & Next Image (N / Space)", bg="#16a34a", fg="white", font=("Segoe UI", 10, "bold"), bd=0, pady=8, cursor="hand2", command=self.save_and_next).pack(fill="x", padx=12, pady=(10, 4))

        nav = tk.Frame(side, bg="#1f2937")
        nav.pack(fill="x", padx=12, pady=2)
        tk.Button(nav, text="< Prev (P)", bg="#374151", fg="white", command=self.prev_img, **b_cfg).pack(side="left", expand=True, fill="x", padx=(0, 4))
        tk.Button(nav, text="Skip >", bg="#374151", fg="white", command=self.next_img_no_save, **b_cfg).pack(side="left", expand=True, fill="x", padx=(4, 0))

        self.info_var = tk.StringVar(value="Drag mouse on image to draw box.")
        tk.Label(side, textvariable=self.info_var, wraplength=270, justify="left", fg="#d1d5db", bg="#1f2937", font=("Segoe UI", 8)).pack(
            anchor="w", padx=12, pady=8
        )

        for i, (cname, _) in enumerate(CLASSES, 1):
            self.root.bind(str(i), lambda e, c=cname: self.active_cls.set(c))
        self.root.bind("<Delete>", lambda e: self.delete_selected())
        self.root.bind("z", lambda e: self.undo_box())
        self.root.bind("Z", lambda e: self.undo_box())
        self.root.bind("n", lambda e: self.save_and_next())
        self.root.bind("N", lambda e: self.save_and_next())
        self.root.bind("<space>", lambda e: self.save_and_next())
        self.root.bind("<Right>", lambda e: self.save_and_next())
        self.root.bind("p", lambda e: self.prev_img())
        self.root.bind("<Left>", lambda e: self.prev_img())

    def _dataset_dirs(self) -> Path:
        sub = self.station_var.get() if self.source_mode == "crops" else "full_frames"
        d = BBOX_ROOT / sub
        for folder in ("images", "labels", "metadata", "previews"):
            (d / folder).mkdir(parents=True, exist_ok=True)
        (d / "classes.txt").write_text("\n".join(CLASS_NAMES) + "\n", encoding="utf-8")
        return d

    def _load_dataset(self, station: str):
        self.out_root = self._dataset_dirs()
        src_dir = (DIRS["crops"] / station) if self.source_mode == "crops" else DIRS["frames"]
        all_imgs = sorted(src_dir.glob("*.jpg")) if src_dir.exists() else []
        if self.filter_unlabeled.get():
            self.images = [p for p in all_imgs if not (self.out_root / "labels" / f"{p.stem}.txt").exists()]
        else:
            self.images = all_imgs
        self.idx = 0
        self._show_current()

    def _show_current(self):
        if not self.images:
            self.canvas.delete("all")
            self.prog_var.set("No images found in selected folder.")
            return
        self.idx = max(0, min(self.idx, len(self.images) - 1))
        self.cur_path = self.images[self.idx]

        self.orig_img = Image.open(self.cur_path).convert("RGB")
        self.orig_w, self.orig_h = self.orig_img.size
        self.scale = min(900 / self.orig_w, 540 / self.orig_h)
        self.disp_w = int(self.orig_w * self.scale)
        self.disp_h = int(self.orig_h * self.scale)
        self.off_x = (920 - self.disp_w) // 2
        self.off_y = (560 - self.disp_h) // 2

        disp = self.orig_img.resize((self.disp_w, self.disp_h), Image.Resampling.NEAREST if self.scale > 1.5 else Image.Resampling.LANCZOS)
        self.tk_img = ImageTk.PhotoImage(disp)

        self._load_boxes_for_current()
        self._redraw()
        labeled_cnt = len(list((self.out_root / "labels").glob("*.txt")))
        self.prog_var.set(f"{self.cur_path.name}  ({self.idx + 1}/{len(self.images)} | Labeled: {labeled_cnt})")

    def _load_boxes_for_current(self):
        self.boxes = []
        self.selected_box_idx = None
        meta_file = self.out_root / "metadata" / f"{self.cur_path.stem}.json"
        lbl_file = self.out_root / "labels" / f"{self.cur_path.stem}.txt"

        if meta_file.exists():
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                self.boxes = data.get("boxes", [])
                return
            except Exception:
                pass

        if lbl_file.exists():
            for line in lbl_file.read_text(encoding="utf-8").splitlines():
                parts = line.strip().split()
                if len(parts) < 5:
                    continue
                cid = int(parts[0])
                xc, yc, bw, bh = map(float, parts[1:5])
                trust = float(parts[5]) if len(parts) >= 6 else 1.0
                cname = CLASS_NAMES[cid] if 0 <= cid < len(CLASS_NAMES) else "part"
                x1 = max(0, int(round((xc - bw / 2) * self.orig_w)))
                y1 = max(0, int(round((yc - bh / 2) * self.orig_h)))
                x2 = min(self.orig_w, int(round((xc + bw / 2) * self.orig_w)))
                y2 = min(self.orig_h, int(round((yc + bh / 2) * self.orig_h)))
                self.boxes.append({"cls": cname, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "trust": trust, "source": "yolo"})

    def _redraw(self):
        self.canvas.delete("all")
        self.canvas.create_image(self.off_x, self.off_y, anchor="nw", image=self.tk_img)
        self.box_list.delete(0, "end")

        for i, b in enumerate(self.boxes):
            col = COLOR_MAP.get(b["cls"], "#ffffff")
            dx1 = self.off_x + b["x1"] * self.scale
            dy1 = self.off_y + b["y1"] * self.scale
            dx2 = self.off_x + b["x2"] * self.scale
            dy2 = self.off_y + b["y2"] * self.scale
            w = 4 if i == self.selected_box_idx else 2
            self.canvas.create_rectangle(dx1, dy1, dx2, dy2, outline=col, width=w)
            lbl_txt = f"{b['cls']} {b.get('trust', 1.0):.2f}"
            self.canvas.create_rectangle(dx1, max(0, dy1 - 18), dx1 + len(lbl_txt) * 7 + 8, max(18, dy1), fill=col, outline="")
            self.canvas.create_text(dx1 + 4, max(2, dy1 - 15), text=lbl_txt, fill="#000000", anchor="nw", font=("Segoe UI", 8, "bold"))
            src_tag = "AI" if b.get("source") == "ai" else "M"
            self.box_list.insert("end", f"{i+1}. {b['cls']:8s} | trust={b.get('trust', 1.0):.2f} ({src_tag})")

    def _to_orig(self, cx: int, cy: int) -> tuple[int, int]:
        ox = int(round((cx - self.off_x) / self.scale))
        oy = int(round((cy - self.off_y) / self.scale))
        return max(0, min(self.orig_w, ox)), max(0, min(self.orig_h, oy))

    def _on_down(self, event):
        self.drag_start = (event.x, event.y)
        self.temp_rect_id = self.canvas.create_rectangle(event.x, event.y, event.x, event.y, outline="#ffffff", width=2, dash=(4, 4))

    def _on_drag(self, event):
        if self.drag_start and self.temp_rect_id:
            self.canvas.coords(self.temp_rect_id, self.drag_start[0], self.drag_start[1], event.x, event.y)

    def _on_up(self, event):
        if not self.drag_start:
            return
        if self.temp_rect_id:
            self.canvas.delete(self.temp_rect_id)
            self.temp_rect_id = None
        x1, y1 = self._to_orig(*self.drag_start)
        x2, y2 = self._to_orig(event.x, event.y)
        self.drag_start = None
        bx1, bx2 = min(x1, x2), max(x1, x2)
        by1, by2 = min(y1, y2), max(y1, y2)

        if (bx2 - bx1) >= 6 and (by2 - by1) >= 6:
            self.boxes.append({
                "cls": self.active_cls.get(),
                "x1": bx1, "y1": by1, "x2": bx2, "y2": by2,
                "trust": round(float(self.manual_trust.get()), 2),
                "source": "manual",
            })
            self.selected_box_idx = len(self.boxes) - 1
            self._redraw()
        else:
            # Treat click without drag as selecting an existing box
            ox, oy = x1, y1
            for i in range(len(self.boxes) - 1, -1, -1):
                b = self.boxes[i]
                if b["x1"] <= ox <= b["x2"] and b["y1"] <= oy <= b["y2"]:
                    self.selected_box_idx = i
                    self._redraw()
                    return

    def _on_right_click(self, event):
        ox, oy = self._to_orig(event.x, event.y)
        for i in range(len(self.boxes) - 1, -1, -1):
            b = self.boxes[i]
            if b["x1"] <= ox <= b["x2"] and b["y1"] <= oy <= b["y2"]:
                self.boxes.pop(i)
                self.selected_box_idx = None
                self._redraw()
                return

    def _on_list_select(self, event):
        sel = self.box_list.curselection()
        if sel:
            self.selected_box_idx = sel[0]
            self._redraw()

    def delete_selected(self):
        if self.selected_box_idx is not None and 0 <= self.selected_box_idx < len(self.boxes):
            self.boxes.pop(self.selected_box_idx)
            self.selected_box_idx = None
            self._redraw()

    def undo_box(self):
        if self.boxes:
            self.boxes.pop()
            self.selected_box_idx = None
            self._redraw()

    def _save_current(self):
        if not self.images:
            return
        shutil.copy2(self.cur_path, self.out_root / "images" / self.cur_path.name)

        # Write YOLO .txt (class_id xc yc w h)
        yolo_lines = []
        for b in self.boxes:
            cid = CLASS_NAMES.index(b["cls"]) if b["cls"] in CLASS_NAMES else 0
            xc = ((b["x1"] + b["x2"]) / 2.0) / self.orig_w
            yc = ((b["y1"] + b["y2"]) / 2.0) / self.orig_h
            bw = (b["x2"] - b["x1"]) / self.orig_w
            bh = (b["y2"] - b["y1"]) / self.orig_h
            yolo_lines.append(f"{cid} {xc:.6f} {yc:.6f} {bw:.6f} {bh:.6f}")

        (self.out_root / "labels" / f"{self.cur_path.stem}.txt").write_text("\n".join(yolo_lines) + ("\n" if yolo_lines else ""), encoding="utf-8")
        (self.out_root / "metadata" / f"{self.cur_path.stem}.json").write_text(
            json.dumps({"image": self.cur_path.name, "width": self.orig_w, "height": self.orig_h, "boxes": self.boxes}, indent=2),
            encoding="utf-8",
        )

        # Render preview with trust scores (zoomed 2x if small crop so text is crisp)
        scale_p = 2 if self.orig_w < 500 else 1
        prev = self.orig_img.resize((self.orig_w * scale_p, self.orig_h * scale_p), Image.Resampling.LANCZOS)
        d = ImageDraw.Draw(prev)
        for b in self.boxes:
            col = COLOR_MAP.get(b["cls"], "#ffffff")
            x1, y1, x2, y2 = b["x1"] * scale_p, b["y1"] * scale_p, b["x2"] * scale_p, b["y2"] * scale_p
            d.rectangle([x1, y1, x2, y2], outline=col, width=3)
            txt = f"{b['cls']} {b.get('trust', 1.0):.2f}"
            d.rectangle([x1, max(0, y1 - 18), x1 + len(txt) * 7 + 8, max(18, y1)], fill=col)
            d.text((x1 + 4, max(2, y1 - 15)), txt, fill=(0, 0, 0))
        prev.save(self.out_root / "previews" / self.cur_path.name, quality=92)

    def save_and_next(self):
        self._save_current()
        if self.idx < len(self.images) - 1:
            self.idx += 1
        self._show_current()

    def next_img_no_save(self):
        if self.idx < len(self.images) - 1:
            self.idx += 1
            self._show_current()

    def prev_img(self):
        if self.idx > 0:
            self.idx -= 1
            self._show_current()


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Offline YOLO Bounding-Box Annotator with Trust Scores")
    ap.add_argument("--source", choices=("crops", "frames"), default="crops")
    ap.add_argument("--station", default="station_1")
    args = ap.parse_args()

    import re
    stations = sorted(
        [d.name for d in DIRS["crops"].iterdir() if d.is_dir() and list(d.glob("*.jpg"))],
        key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)],
    ) if DIRS["crops"].exists() else ["station_1"]

    init_st = args.station if args.station in stations else stations[0]
    root = tk.Tk()
    BBoxAnnotatorApp(root, args.source, stations, init_st)
    root.mainloop()


if __name__ == "__main__":
    main()
