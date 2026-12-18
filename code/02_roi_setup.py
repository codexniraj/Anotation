"""
02_roi_setup.py — Multi-Station / Multi-Machine Interactive ROI Mapper & Editor (tkinter + Pillow).

Features:
  - Supports unlimited Stations & Machines (e.g. S1_M1, S2_M1, S3_M1, S4_M1, S4_M2, ...)
  - Pre-loads existing stations_roi.json so you can DRAG any corner to edit/fix it!
  - '+ Add Machine' button to add new stations or machines anytime.
  - 'Load Other Frame' button to verify ROIs on different timestamps (scissor-lift check).
  - Saves normalized JSON + overlay preview screenshot.

Usage:
    python 02_roi_setup.py
    python 02_roi_setup.py --image "D:\\DINEX_POC\\03_roi_config\\reference_frame.jpg"
"""

from __future__ import annotations

import argparse
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from pathlib import Path
from PIL import Image, ImageDraw, ImageTk

from poc2_config import (
    DIRS,
    REFERENCE_FRAME_PATH,
    ROI_CONFIG_PATH,
    ROI_PREVIEW_PATH,
    ensure_dirs,
    extract_single_frame_powershell,
    has_cv2,
    load_roi_config,
    save_roi_config,
)

COLORS = {
    "part_roi": "#22c55e",
    "activity_roi": "#38bdf8",
    "ignore_mask": "#ef4444",
}


def ensure_reference_image(custom_image: Path | None) -> Path:
    if custom_image and custom_image.exists():
        return custom_image
    if REFERENCE_FRAME_PATH.exists():
        return REFERENCE_FRAME_PATH

    mp4s = sorted(DIRS["raw_videos"].glob("*.mp4"))
    if not mp4s:
        fallback = Path(__file__).resolve().parent.parent / "Dinex POC 2 photo and Video" / "raw_2026-12-04_09-00-00.mp4"
        if fallback.exists():
            mp4s = [fallback]

    if mp4s:
        print(f"Extracting reference frame from {mp4s[0].name}...")
        if has_cv2():
            import cv2
            cap = cv2.VideoCapture(str(mp4s[0]))
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fps * 1801))
            ok, frame = cap.read()
            cap.release()
            if ok:
                cv2.imwrite(str(REFERENCE_FRAME_PATH), frame)
                return REFERENCE_FRAME_PATH
        extract_single_frame_powershell(mp4s[0], REFERENCE_FRAME_PATH, sec=1801.0)
        return REFERENCE_FRAME_PATH

    raise FileNotFoundError("No reference image or .mp4 video found.")


class ROISetupApp:
    def __init__(self, root: tk.Tk, img_path: Path):
        self.root = root
        self.root.title("Dinex POC-2 — Multi-Station ROI Mapper & Editor")
        self.root.configure(bg="#111827")

        self.data = load_roi_config()
        if not self.data.get("stations"):
            self.data["stations"] = {"station_1": {"name": "Station 1"}}
        self.data.setdefault("ignore_masks", [])

        self.station_ids = sorted(
            self.data["stations"].keys(),
            key=lambda s: [int(t) if t.isdigit() else t for t in __import__("re").split(r"(\d+)", s)],
        )
        self.selected_station = tk.StringVar(value=self.station_ids[0])
        self.selected_zone_type = tk.StringVar(value="part_roi")
        self.selected_mask_idx = tk.IntVar(value=0)

        self.drawing_pts: list[tuple[int, int]] = []
        self.drag_vertex_idx: int | None = None

        self._load_image(img_path)
        self._build_ui()
        self._refresh_station_combo()
        self._redraw()

    def _load_image(self, img_path: Path):
        self.img_path = img_path
        self.orig_img = Image.open(img_path).convert("RGB")
        self.orig_w, self.orig_h = self.orig_img.size
        max_w = min(1140, self.root.winfo_screenwidth() - 340)
        max_h = min(720, self.root.winfo_screenheight() - 120)
        self.scale = min(max_w / self.orig_w, max_h / self.orig_h, 1.0)
        self.disp_w = int(self.orig_w * self.scale)
        self.disp_h = int(self.orig_h * self.scale)
        self.disp_img = self.orig_img.resize((self.disp_w, self.disp_h), Image.Resampling.LANCZOS)
        self.tk_img = ImageTk.PhotoImage(self.disp_img)

    def _build_ui(self):
        main = tk.Frame(self.root, bg="#111827")
        main.pack(fill="both", expand=True, padx=10, pady=10)

        self.canvas = tk.Canvas(
            main, width=self.disp_w, height=self.disp_h, bg="#000000",
            highlightthickness=1, highlightbackground="#374151"
        )
        self.canvas.pack(side="left", padx=(0, 12))
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Button-3>", lambda e: self.finish_polygon())

        side = tk.Frame(main, bg="#1f2937", width=305)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="Multi-Station ROI Editor", font=("Segoe UI", 13, "bold"), fg="#f9fafb", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        guide = (
            "Edit existing box: DRAG any corner circle.\n"
            "Hydraulic lift? Expand top edge to cover\n"
            "  highest lifted height + product!\n"
            "Draw new box: 'Redraw Selected Zone' ->\n"
            "  Left-click 4 corners -> Right-click.\n"
            "Always click 'Save JSON + Preview' when done."
        )
        tk.Label(side, text=guide, justify="left", font=("Segoe UI", 9), fg="#d1d5db", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(0, 8)
        )

        # Station Selector
        tk.Label(side, text="1. Station:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(
            anchor="w", padx=12
        )
        self.st_combo = ttk.Combobox(side, textvariable=self.selected_station, state="readonly", width=28)
        self.st_combo.pack(fill="x", padx=12, pady=4)
        self.st_combo.bind("<<ComboboxSelected>>", lambda e: self._on_selection_change())

        row_st = tk.Frame(side, bg="#1f2937")
        row_st.pack(fill="x", padx=12, pady=(0, 8))
        tk.Button(row_st, text="+ Add Station", bg="#0284c7", fg="white", bd=0, padx=8, pady=5,
                  font=("Segoe UI", 9, "bold"), command=self.add_station).pack(side="left", expand=True, fill="x", padx=(0, 4))
        tk.Button(row_st, text="Delete Station", bg="#991b1b", fg="white", bd=0, padx=8, pady=5,
                  font=("Segoe UI", 9, "bold"), command=self.delete_station).pack(side="left", expand=True, fill="x", padx=(4, 0))

        # Zone Type Selector
        tk.Label(side, text="2. Zone Type to Edit/Draw:", font=("Segoe UI", 10, "bold"), fg="#93c5fd", bg="#1f2937").pack(
            anchor="w", padx=12, pady=(4, 2)
        )
        for val, lbl, col in [
            ("part_roi", "Working Table / Machine (part_roi)", "#22c55e"),
            ("activity_roi", "Reach Area (optional activity_roi)", "#38bdf8"),
            ("ignore_mask", "Ignore Mask (Fans / Vents / Clock)", "#ef4444"),
        ]:
            tk.Radiobutton(
                side, text=lbl, variable=self.selected_zone_type, value=val,
                command=self._on_selection_change, fg=col, bg="#1f2937",
                selectcolor="#111827", activebackground="#1f2937", font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill="x", padx=10, pady=1)

        # Ignore mask selector
        mask_row = tk.Frame(side, bg="#1f2937")
        mask_row.pack(fill="x", padx=12, pady=(2, 8))
        tk.Label(mask_row, text="Ignore Mask #:", fg="#fca5a5", bg="#1f2937", font=("Segoe UI", 9)).pack(side="left")
        self.mask_combo = ttk.Combobox(mask_row, state="readonly", width=16)
        self.mask_combo.pack(side="right")
        self.mask_combo.bind("<<ComboboxSelected>>", lambda e: self._on_mask_select())

        btn_cfg = {"font": ("Segoe UI", 9, "bold"), "bd": 0, "pady": 7, "cursor": "hand2"}
        tk.Button(side, text="Redraw Selected Zone (Clear & Click)", bg="#d97706", fg="white", command=self.redraw_zone, **btn_cfg).pack(
            fill="x", padx=12, pady=3
        )
        tk.Button(side, text="Finish New Polygon (Right-Click)", bg="#2563eb", fg="white", command=self.finish_polygon, **btn_cfg).pack(
            fill="x", padx=12, pady=3
        )
        tk.Button(side, text="Undo Last Corner", bg="#4b5563", fg="white", command=self.undo_point, **btn_cfg).pack(
            fill="x", padx=12, pady=3
        )
        tk.Button(side, text="Load Another Frame (Check Alignment)", bg="#4338ca", fg="white", command=self.pick_image, **btn_cfg).pack(
            fill="x", padx=12, pady=(8, 3)
        )
        tk.Button(side, text="Save JSON + Overlay Preview", bg="#16a34a", fg="white", font=("Segoe UI", 10, "bold"), bd=0, pady=9,
                  cursor="hand2", command=self.save_all).pack(fill="x", padx=12, pady=(10, 6))

        self.status_var = tk.StringVar(value="Drag any white-bordered corner to adjust a box.")
        tk.Label(side, textvariable=self.status_var, wraplength=280, justify="left", fg="#fde047", bg="#1f2937", font=("Segoe UI", 9)).pack(
            anchor="w", padx=12, pady=6
        )
        self.root.bind("<Return>", lambda e: self.finish_polygon())

    def _refresh_station_combo(self):
        import re
        self.station_ids = sorted(
            self.data.get("stations", {}).keys(),
            key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)],
        )
        self.st_combo["values"] = self.station_ids
        if self.selected_station.get() not in self.station_ids and self.station_ids:
            self.selected_station.set(self.station_ids[0])
        masks = self.data.get("ignore_masks", [])
        mask_labels = [f"{i+1}: {m.get('label', 'mask')}" for i, m in enumerate(masks)] + ["+ New Ignore Mask"]
        self.mask_combo["values"] = mask_labels
        idx = min(self.selected_mask_idx.get(), len(mask_labels) - 1)
        self.mask_combo.current(max(0, idx))

    def _on_mask_select(self):
        self.selected_zone_type.set("ignore_mask")
        self.selected_mask_idx.set(self.mask_combo.current())
        self.drawing_pts.clear()
        self._redraw()

    def _on_selection_change(self):
        self.drawing_pts.clear()
        self.drag_vertex_idx = None
        self._redraw()

    def add_station(self):
        next_num = len(self.data.get("stations", {})) + 1
        st_id = simpledialog.askstring(
            "Add Station",
            "Enter Station ID (e.g. station_9, station_10):",
            initialvalue=f"station_{next_num}",
            parent=self.root,
        )
        if not st_id:
            return
        st_id = st_id.strip().replace(" ", "_")
        if st_id in self.data["stations"]:
            messagebox.showinfo("Exists", f"{st_id} already exists.")
            return
        name = simpledialog.askstring("Station Name", "Friendly description (optional):", parent=self.root) or st_id
        self.data["stations"][st_id] = {"name": name}
        self.selected_station.set(st_id)
        self.selected_zone_type.set("part_roi")
        self._refresh_station_combo()
        self._redraw()
        self.status_var.set(f"Added {st_id}. Left-click 4 corners on its table, then Right-click.")

    def delete_station(self):
        st_id = self.selected_station.get()
        if len(self.data["stations"]) <= 1:
            messagebox.showwarning("Keep 1", "Keep at least 1 station.")
            return
        if messagebox.askyesno("Delete", f"Remove {st_id}?"):
            self.data["stations"].pop(st_id, None)
            self._refresh_station_combo()
            self._redraw()

    def _get_active_poly_norm(self) -> list[list[float]] | None:
        ztype = self.selected_zone_type.get()
        if ztype == "ignore_mask":
            masks = self.data.get("ignore_masks", [])
            idx = self.mask_combo.current()
            if 0 <= idx < len(masks):
                return masks[idx].get("points_norm")
            return None
        st = self.data.get("stations", {}).get(self.selected_station.get(), {})
        return st.get(ztype)

    def _set_active_poly_norm(self, pts_norm: list[list[float]]):
        self.data["reference_width"] = self.orig_w
        self.data["reference_height"] = self.orig_h
        ztype = self.selected_zone_type.get()
        if ztype == "ignore_mask":
            masks = self.data.setdefault("ignore_masks", [])
            idx = self.mask_combo.current()
            if 0 <= idx < len(masks):
                masks[idx]["points_norm"] = pts_norm
            else:
                masks.append({"label": f"mask_{len(masks)+1}", "points_norm": pts_norm})
                self.selected_mask_idx.set(len(masks) - 1)
                self._refresh_station_combo()
        else:
            st = self.data.setdefault("stations", {}).setdefault(self.selected_station.get(), {})
            st[ztype] = pts_norm

    def redraw_zone(self):
        self.drawing_pts.clear()
        ztype = self.selected_zone_type.get()
        if ztype == "ignore_mask":
            masks = self.data.get("ignore_masks", [])
            idx = self.mask_combo.current()
            if 0 <= idx < len(masks):
                masks.pop(idx)
                self._refresh_station_combo()
        else:
            st = self.data.get("stations", {}).get(self.selected_station.get(), {})
            st.pop(ztype, None)
        self.status_var.set("Zone cleared. Left-click new corners, then Right-click to finish.")
        self._redraw()

    def _on_mouse_down(self, event):
        # If not currently drawing a new polygon, check if user clicked an existing corner to drag it
        active_poly = self._get_active_poly_norm()
        if not self.drawing_pts and active_poly:
            for i, (xn, yn) in enumerate(active_poly):
                dx, dy = xn * self.disp_w, yn * self.disp_h
                if (event.x - dx) ** 2 + (event.y - dy) ** 2 <= 100:  # within 10 px
                    self.drag_vertex_idx = i
                    return

        # Otherwise add point for a new polygon (only if active zone is empty or already drawing)
        if active_poly and not self.drawing_pts:
            self.status_var.set("Tip: Drag a corner dot to edit, OR click 'Redraw Selected Zone' first.")
            return

        ox = max(0, min(self.orig_w - 1, int(round(event.x / self.scale))))
        oy = max(0, min(self.orig_h - 1, int(round(event.y / self.scale))))
        self.drawing_pts.append((ox, oy))
        self.status_var.set(f"Point {len(self.drawing_pts)}: ({ox}, {oy}) — Right-click when done.")
        self._redraw()

    def _on_mouse_drag(self, event):
        if self.drag_vertex_idx is None:
            return
        active_poly = self._get_active_poly_norm()
        if not active_poly or self.drag_vertex_idx >= len(active_poly):
            return
        xn = max(0.0, min(1.0, round(event.x / self.disp_w, 6)))
        yn = max(0.0, min(1.0, round(event.y / self.disp_h, 6)))
        active_poly[self.drag_vertex_idx] = [xn, yn]
        self._redraw()

    def _on_mouse_up(self, event):
        if self.drag_vertex_idx is not None:
            self.drag_vertex_idx = None
            self.status_var.set("Corner updated! Click 'Save JSON + Overlay Preview' to save.")

    def undo_point(self):
        if self.drawing_pts:
            self.drawing_pts.pop()
            self._redraw()

    def finish_polygon(self):
        if len(self.drawing_pts) < 3:
            if self.drawing_pts:
                messagebox.showwarning("Need 3+ Points", "Click at least 3 corners before finishing.")
            return
        pts_norm = [[round(x / self.orig_w, 6), round(y / self.orig_h, 6)] for x, y in self.drawing_pts]
        self._set_active_poly_norm(pts_norm)
        self.drawing_pts.clear()
        self.status_var.set("Zone locked! Drag corners to fine-tune, or Save.")
        self._redraw()

    def pick_image(self):
        p = filedialog.askopenfilename(
            title="Choose extracted frame to check ROI alignment",
            initialdir=str(DIRS["frames"] if DIRS["frames"].exists() else DIRS["roi"]),
            filetypes=[("Images", "*.jpg *.png *.jpeg")],
        )
        if p:
            self._load_image(Path(p))
            self.canvas.config(width=self.disp_w, height=self.disp_h)
            self._redraw()

    def _redraw(self):
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.tk_img)

        cur_st = self.selected_station.get()
        cur_ztype = self.selected_zone_type.get()
        cur_mask = self.mask_combo.current()

        for st_id, st in self.data.get("stations", {}).items():
            for field in ("part_roi", "activity_roi"):
                pts_norm = st.get(field)
                if not pts_norm or len(pts_norm) < 3:
                    continue
                is_active = (st_id == cur_st and field == cur_ztype)
                col = COLORS[field]
                coords = [c for xn, yn in pts_norm for c in (xn * self.disp_w, yn * self.disp_h)]
                self.canvas.create_polygon(*coords, outline=col, fill="", width=4 if is_active else 2)
                self.canvas.create_text(coords[0] + 6, max(12, coords[1] - 12), text=f"{st_id} ({field})", fill=col, anchor="w", font=("Segoe UI", 9, "bold"))
                if is_active:
                    for xn, yn in pts_norm:
                        dx, dy = xn * self.disp_w, yn * self.disp_h
                        self.canvas.create_oval(dx - 6, dy - 6, dx + 6, dy + 6, fill=col, outline="white", width=2)

        for idx, mask in enumerate(self.data.get("ignore_masks", [])):
            pts_norm = mask.get("points_norm", [])
            if len(pts_norm) < 3:
                continue
            is_active = (cur_ztype == "ignore_mask" and idx == cur_mask)
            coords = [c for xn, yn in pts_norm for c in (xn * self.disp_w, yn * self.disp_h)]
            self.canvas.create_polygon(*coords, outline="#ef4444", fill="", width=3 if is_active else 2, dash=(4, 4))
            lbl = mask.get("label", f"IGNORE_{idx+1}")
            self.canvas.create_text(coords[0] + 6, max(12, coords[1] - 12), text=lbl, fill="#ef4444", anchor="w", font=("Segoe UI", 8, "bold"))
            if is_active:
                for xn, yn in pts_norm:
                    dx, dy = xn * self.disp_w, yn * self.disp_h
                    self.canvas.create_oval(dx - 6, dy - 6, dx + 6, dy + 6, fill="#ef4444", outline="white", width=2)

        if self.drawing_pts:
            col = COLORS.get(cur_ztype, "#ffffff")
            dpts = [(x * self.scale, y * self.scale) for x, y in self.drawing_pts]
            for i, (dx, dy) in enumerate(dpts):
                self.canvas.create_oval(dx - 5, dy - 5, dx + 5, dy + 5, fill=col, outline="white")
                if i > 0:
                    self.canvas.create_line(dpts[i - 1][0], dpts[i - 1][1], dx, dy, fill=col, width=2)

    def save_all(self):
        if len(self.drawing_pts) >= 3:
            self.finish_polygon()
        save_roi_config(self.data, ROI_CONFIG_PATH)

        preview = self.orig_img.copy()
        draw = ImageDraw.Draw(preview)
        for st_id, st in self.data.get("stations", {}).items():
            for field in ("part_roi", "activity_roi"):
                pts_norm = st.get(field)
                if pts_norm and len(pts_norm) >= 3:
                    col = COLORS[field]
                    pts = [(int(xn * self.orig_w), int(yn * self.orig_h)) for xn, yn in pts_norm]
                    draw.polygon(pts, outline=col, width=4)
                    draw.text((pts[0][0] + 6, max(4, pts[0][1] - 18)), f"{st_id} {field}", fill=col)
        for idx, mask in enumerate(self.data.get("ignore_masks", []), 1):
            pts_norm = mask.get("points_norm", [])
            if len(pts_norm) >= 3:
                pts = [(int(xn * self.orig_w), int(yn * self.orig_h)) for xn, yn in pts_norm]
                draw.polygon(pts, outline="#ef4444", width=3)
                draw.text((pts[0][0] + 6, max(4, pts[0][1] - 16)), mask.get("label", f"IGNORE_{idx}"), fill="#ef4444")

        preview.save(ROI_PREVIEW_PATH, quality=92)
        self.status_var.set(f"Saved {len(self.data['stations'])} stations & preview!")
        messagebox.showinfo("Saved", f"Saved JSON:\n{ROI_CONFIG_PATH}\n\nSaved Preview:\n{ROI_PREVIEW_PATH}")


def main():
    ensure_dirs()
    ap = argparse.ArgumentParser(description="Multi-Station ROI Mapper & Editor")
    ap.add_argument("--image", type=Path, default=None, help="Optional frame image path")
    args = ap.parse_args()
    img_path = ensure_reference_image(args.image)
    root = tk.Tk()
    ROISetupApp(root, img_path)
    root.mainloop()


if __name__ == "__main__":
    main()
