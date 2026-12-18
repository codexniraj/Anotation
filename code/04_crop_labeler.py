"""
04_crop_labeler.py — Multi-Station 1-Key Offline Crop Sorter (tkinter + Pillow).

Zero GPU, zero Docker, zero pip needed. Supports switching between any Station/Machine
cropped into D:\\DINEX_POC\\05_table_crops\\<station_id>\\.

Keys:
  1 -> PRESENT (Product is on the working table/machine)
  2 -> ABSENT  (Table/machine is empty)
  3 -> UNSURE  (Blocked by worker/vent, blurry, or unclear)
  Z -> Undo last label
  S -> Skip image for now

Usage:
    python 04_crop_labeler.py
    python 04_crop_labeler.py --station S1_M1
"""

from __future__ import annotations

import argparse
import csv
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from PIL import Image, ImageTk

from poc2_config import DIRS, ensure_dirs

CLASSES = ("PRESENT", "ABSENT", "UNSURE")


class CropLabelerApp:
    def __init__(self, root: tk.Tk, stations: list[str], initial_station: str):
        self.root = root
        self.root.title("Dinex POC-2 — Multi-Station Offline Crop Labeler")
        self.root.configure(bg="#111827")

        self.stations = stations
        self.station_var = tk.StringVar(value=initial_station)
        self.queue: list[Path] = []
        self.labeled_map: dict[str, str] = {}
        self.history: list[tuple[Path, str, Path]] = []

        self._build_ui()
        self._load_station(initial_station)

    def _build_ui(self):
        top = tk.Frame(self.root, bg="#1f2937", pady=8, padx=12)
        top.pack(fill="x")

        tk.Label(top, text="Station/Machine:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(side="left", padx=(0, 6))
        self.st_combo = ttk.Combobox(top, textvariable=self.station_var, values=self.stations, state="readonly", width=16)
        self.st_combo.pack(side="left", padx=(0, 14))
        self.st_combo.bind("<<ComboboxSelected>>", lambda e: self._load_station(self.station_var.get()))

        self.progress_var = tk.StringVar()
        self.counts_var = tk.StringVar()
        tk.Label(top, textvariable=self.progress_var, font=("Segoe UI", 10, "bold"), fg="#f9fafb", bg="#1f2937").pack(side="left")
        tk.Label(top, textvariable=self.counts_var, font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(side="right")

        self.img_label = tk.Label(self.root, bg="#000000")
        self.img_label.pack(padx=16, pady=12)

        self.file_var = tk.StringVar()
        tk.Label(self.root, textvariable=self.file_var, font=("Segoe UI", 10), fg="#d1d5db", bg="#111827").pack(pady=(0, 8))

        btns = tk.Frame(self.root, bg="#111827")
        btns.pack(pady=(0, 14))

        b_cfg = {"font": ("Segoe UI", 11, "bold"), "width": 16, "pady": 10, "bd": 0, "cursor": "hand2"}
        tk.Button(btns, text="[1] PRESENT", bg="#16a34a", fg="white", command=lambda: self.assign("PRESENT"), **b_cfg).pack(side="left", padx=6)
        tk.Button(btns, text="[2] ABSENT", bg="#ea580c", fg="white", command=lambda: self.assign("ABSENT"), **b_cfg).pack(side="left", padx=6)
        tk.Button(btns, text="[3] UNSURE", bg="#ca8a04", fg="white", command=lambda: self.assign("UNSURE"), **b_cfg).pack(side="left", padx=6)
        tk.Button(btns, text="[Z] Undo", bg="#4b5563", fg="white", width=11, pady=10, bd=0, font=("Segoe UI", 10, "bold"), command=self.undo).pack(side="left", padx=6)
        tk.Button(btns, text="[S] Skip", bg="#374151", fg="white", width=11, pady=10, bd=0, font=("Segoe UI", 10, "bold"), command=self.skip).pack(side="left", padx=6)

        self.root.bind("1", lambda e: self.assign("PRESENT"))
        self.root.bind("2", lambda e: self.assign("ABSENT"))
        self.root.bind("3", lambda e: self.assign("UNSURE"))
        self.root.bind("z", lambda e: self.undo())
        self.root.bind("Z", lambda e: self.undo())
        self.root.bind("s", lambda e: self.skip())
        self.root.bind("S", lambda e: self.skip())

    def _load_station(self, station: str):
        self.station = station
        self.crop_dir = DIRS["crops"] / station
        self.out_dir = DIRS["labeled"] / station
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for c in CLASSES:
            (self.out_dir / c).mkdir(parents=True, exist_ok=True)

        self.csv_path = self.out_dir / "labels.csv"
        self.labeled_map = {}
        if self.csv_path.exists():
            with open(self.csv_path, "r", newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    self.labeled_map[row["filename"]] = row["label"]

        all_imgs = sorted(self.crop_dir.glob("*.jpg")) if self.crop_dir.exists() else []
        self.queue = [p for p in all_imgs if p.name not in self.labeled_map]
        self.history.clear()
        self._show_current()

    def _rewrite_csv(self):
        rows = []
        for fname, lbl in sorted(self.labeled_map.items()):
            parts = fname.replace(".jpg", "").split("_")
            date_s = parts[0] if len(parts) > 0 else ""
            shift_s = "_".join(parts[1:3]) if len(parts) >= 4 and parts[1] == "Shift" else (parts[1] if len(parts) > 1 else "")
            time_s = parts[-1] if len(parts) > 0 else ""
            rows.append({
                "filename": fname,
                "date": date_s,
                "shift": shift_s,
                "station_id": self.station,
                "time_str": time_s,
                "label": lbl,
            })
        with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["filename", "date", "shift", "station_id", "time_str", "label"])
            writer.writeheader()
            writer.writerows(rows)

    def _update_counters(self):
        done_n = len(self.labeled_map)
        rem_n = len(self.queue)
        c_p = sum(1 for v in self.labeled_map.values() if v == "PRESENT")
        c_a = sum(1 for v in self.labeled_map.values() if v == "ABSENT")
        c_u = sum(1 for v in self.labeled_map.values() if v == "UNSURE")
        self.progress_var.set(f"Labeled: {done_n} | Remaining: {rem_n}")
        self.counts_var.set(f"PRESENT: {c_p}   ABSENT: {c_a}   UNSURE: {c_u}")

    def _show_current(self):
        self._update_counters()
        if not self.queue:
            self.img_label.configure(image="")
            self.file_var.set(f"All crops in {self.crop_dir} are labeled! Saved to {self.csv_path}")
            return

        cur = self.queue[0]
        im = Image.open(cur).convert("RGB")
        scale = min(820 / im.width, 460 / im.height)
        disp = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.LANCZOS)
        self.tk_photo = ImageTk.PhotoImage(disp)
        self.img_label.configure(image=self.tk_photo)
        self.file_var.set(cur.name)

    def assign(self, label: str):
        if not self.queue:
            return
        cur = self.queue.pop(0)
        dest = self.out_dir / label / cur.name
        shutil.copy2(cur, dest)
        self.labeled_map[cur.name] = label
        self.history.append((cur, label, dest))
        self._rewrite_csv()
        self._show_current()

    def undo(self):
        if not self.history:
            return
        cur, _, dest = self.history.pop()
        if dest.exists():
            dest.unlink()
        self.labeled_map.pop(cur.name, None)
        self.queue.insert(0, cur)
        self._rewrite_csv()
        self._show_current()

    def skip(self):
        if len(self.queue) > 1:
            self.queue.append(self.queue.pop(0))
            self._show_current()


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Multi-Station Offline 1-Key Crop Labeler")
    ap.add_argument("--station", default=None, help="Initial station ID (default: first available)")
    args = ap.parse_args()

    stations = sorted(
        [d.name for d in DIRS["crops"].iterdir() if d.is_dir() and list(d.glob("*.jpg"))],
        key=lambda s: [int(t) if t.isdigit() else t for t in __import__("re").split(r"(\d+)", s)],
    ) if DIRS["crops"].exists() else []
    if not stations:
        messagebox.showinfo("No Crops Yet", f"No cropped images found in:\n{DIRS['crops']}\n\nRun 03_extract_frames.py first.")
        return

    init_st = args.station if args.station in stations else stations[0]
    root = tk.Tk()
    CropLabelerApp(root, stations, init_st)
    root.mainloop()


if __name__ == "__main__":
    main()
