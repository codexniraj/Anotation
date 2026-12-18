# Dinex POC-2 — Technical Approach, Completed Work & RTX 3050 Handoff Guide

**Location of Complete Self-Contained Package:** `D:\DINEX_POC\`  
**Code Folder:** `D:\DINEX_POC\code\`  
**POC-1 Reference Weights:** `D:\DINEX_POC\poc1_weights\` (`best.pt`, `best_OM_ftuned.pt`, `job.pt`)  
**5-Minute Manager Demo Video:** `D:\DINEX_POC\09_results_reports\dinex_poc2_5min_demo_1500_1505.mp4`

---

## 1. Executive Overview & Approach

Our goal for Dinex POC-2 is to measure **Available Time, Working Time, Non-Working (Idle >60s) Time, Unknown Time, and Average Cycle Time** across **8 parallel workstations** from a single overhead 2MP Hikvision camera (`1280×720`, `25 fps`).

### Core Architecture (Two-Stage Decoupled Design)

```mermaid
flowchart LR
    V["Raw Factory MP4 / Frames"] --> Q["Frame Quality Check (OK / Dark / Frozen -> UNKNOWN)"]
    Q --> S1["Signal 1: YOLO Detector on RTX 3050 (part, h1, h2, h3, welding, hammer + Trust)"]
    Q --> S2["Signal 2: Masked Motion & Arc Flash (ROI minus ignore_masks)"]
    S1 --> CSV["Intermediate CSV (07_signals_csv/)"]
    S2 --> CSV
    CSV --> SM["Configurable Logic Engine (06_logic_engine.py + logic_config.json)"]
    SM --> OUT["Intervals + Working/Idle/Unknown + Cycles + Reasons (09_results_reports/)"]
    OUT --> VAL["Validation vs Manual Ground Truth (07_validate.py)"]
```

### Key Design Decisions
1. **Signal Extraction (`05`) Separated from Business Logic (`06`):**  
   Video/YOLO inference writes timestamped rows (`motion_energy`, `arc_flash_px`, `part_prob`, `person_in_roi`, `h1_conf`, `welding_conf`, `hammer_conf`, `frame_quality`) to CSV first. Changing rules (such as `60s` idle threshold or `5s` part hysteresis) takes ~1 second without re-processing hours of video.
2. **8-Station Hydraulic-Safe Mapping + Ignore Masks (`stations_roi.json`):**  
   Covers `station_1` through `station_8` (with expanded headroom on hydraulic `station_1` and `station_3`, and side-gap `activity_roi` on `station_4`), while explicitly excluding burned-in timestamps, spinning fans, the overhead silver exhaust duct, and foreground walkways (`ignore_masks`).
3. **Explicit `UNKNOWN` State:**  
   Black, corrupted, or frozen frames are labeled `UNKNOWN` instead of inflating `NON-WORKING` downtime.
4. **Honest Label Semantics & Strict Day/Shift Split:**  
   Training and validation sets are strictly separated by recording date/shift (`train` vs held-out `val` shift block) — never randomly sampled adjacent frames, which would artificially inflate accuracy.
5. **Two-Machine Split:**  
   - **Laptop (CPU, no GPU required):** Inventory, frame extraction, ROI setup, offline manual labeling, logic tuning, CSV validation, and lightweight CPU baseline runs.
   - **RTX 3050 PC (`IN-W11-ONEBOX`):** AI pre-labeling, YOLOv8 model training, and 2–5 FPS production inference.

---

## 2. What Has Been Completed on This Laptop

| Stage | Script / Artifact | Verified Output on `D:\DINEX_POC\` |
| --- | --- | --- |
| **1. Video Inventory** | `code\01_inventory.py` | `02_video_inventory\inventory.csv` & `inventory.xlsx` (7 MP4s cataloged; Dec-4 & Dec-8 are `1280×720`, `25.00 fps`, `60.02 min`) |
| **2. 8-Station ROI Setup** | `code\02_roi_setup.py` | `03_roi_config\stations_roi.json` (`station_1`..`station_8` + 5 `ignore_masks`) + `roi_overlay_preview.jpg` |
| **3. Frame & Crop Extraction** | `code\03_extract_frames.py` | `04_extracted_frames\` (`1,440` full frames across Dec-4 & Dec-8 Shift A/B) & `05_table_crops\` (`1,440` crops × 8 stations) |
| **4. Starter Labels & BBox Spec** | `code\04_crop_labeler.py`, `code\04b_bbox_annotator.py` | `06_labeled_dataset\` (classified crops) + `07_bbox_dataset\station_1\` (`5` YOLO `.txt` bbox examples for `part`, `h1`, `h2`, `welding`, `hammer` + Trust scores) |
| **5. 5-Min Manager Demo MP4** | `code\generate_5min_demo_video.ps1` | `09_results_reports\dinex_poc2_5min_demo_1500_1505.mp4` (`1280×720`, `5 fps`, `1,500` frames, `300.0 s`, `110.14 MB`) showing all 8 stations live + reference bbox keyframes |
| **6. Signal & Logic Pipeline** | `code\05_extract_signals.py`, `code\06_logic_engine.py`, `code\run_poc2.py` | Executed end-to-end in CPU motion baseline mode on Dec-4 & Dec-8 extracted frames → `07_signals_csv\signals_cpu_20261204.csv`, `signals_cpu_20261208.csv`, `report_20261204.md`, `report_20261208.md`, `03_roi_config\logic_config.json` |
| **7. Validator & RTX 3050 Trainer** | `code\07_validate.py`, `code\08_rtx3050_train_yolo.py`, `code\requirements_rtx3050.txt` | Smoke-tested `07_validate.py` against `08_manual_ground_truth\ground_truth_template.csv`; built day-split `models\yolo_poc2_dataset\dataset.yaml` (`nc: 7`) |

### Baseline Observations from CPU Motion Run (Why YOLO Training Is Essential Next)
- On `Dec 8 (15:00–16:00)`, motion-only baseline cleanly distinguished active vs quieter benches (`station_1: 99.44%`, `station_6: 32.91%`, `station_5: 48.40%`), contrasted with `Dec 4 (09:00–10:00)` (`station_2: 22.73%`, `station_3: 22.59%`).
- However, **`station_8` reported `100.0%` Working** in motion-only mode on both days because people walking past the long roller conveyor triggered ROI pixel motion even when the conveyor was empty.
- Adding the **trained YOLO `part` + `h1`/`h2` detector** on the RTX 3050 PC fixes this by requiring **Part Present AND Operator Working inside the ROI** before counting VA time.

---

## 3. What Is Pending on the RTX 3050 PC (`IN-W11-ONEBOX`)

### Step 1 — Show the 5-Minute Demo Video to Tejas
- Share `D:\DINEX_POC\09_results_reports\dinex_poc2_5min_demo_1500_1505.mp4`.
- Confirm he approves:
  - Mapping all 8 stations + ignore masks (`MASKED DUCT`)
  - The 7 detection classes: `part`, `h1`, `h2`, `h3`, `welding`, `hammer`, `unsure` + Trust score format
  - Any station-specific rules (e.g., seated inspection VA vs NVA threshold, rework counting).

### Step 2 — Transfer `D:\DINEX_POC\` & Raw Videos to the RTX 3050 PC
- Copy the entire `D:\DINEX_POC\` folder to `D:\DINEX_POC\` on the NVIDIA PC (using internal approved storage only — **never upload identifiable employee footage to external cloud services**).
- Copy your raw factory `.mp4` recordings (including active-production videos across Shift A & Shift B) into `D:\DINEX_POC\01_raw_videos\`.

### Step 3 — Install GPU Environment on the RTX 3050 PC
```powershell
cd D:\DINEX_POC\code
python -m venv .venv_gpu
.venv_gpu\Scripts\Activate.ps1
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements_rtx3050.txt
```
Verify GPU visibility:
```powershell
python -c "import torch; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

### Step 4 — Generate More BBox Annotations (`100+` per Station / Shift)
1. Extract additional Shift A/B frames if new videos were added:
   ```powershell
   python 03_extract_frames.py
   ```
2. Run AI pre-labeling (`yolo11n.pt` + POC-1 weights `poc1_weights\best.pt` & `best_OM_ftuned.pt`) to bootstrap human/tool boxes with Trust scores:
   ```powershell
   python 04c_ai_prelabel_bbox.py --station station_1 --limit 150
   ```
3. Review, fix, and add missing `part` / `h1` / `h2` / `welding` / `hammer` boxes cleanly in the local Tkinter tool:
   ```powershell
   python 04b_bbox_annotator.py --station station_1
   ```
   *(Repeat for priority stations `station_1`, `station_3`, `station_8`, etc.)*

### Step 5 — Train the Real POC-2 YOLOv8 Model
Hold out a full separate shift/day block for validation (never random frames):
```powershell
python 08_rtx3050_train_yolo.py --val-prefix 20261208_Shift_B --epochs 80 --batch 16
```
This exports `D:\DINEX_POC\models\best_poc2.pt`.

### Step 6 — Run One-Command Full Pipeline on Any Video
```powershell
python run_poc2.py --video D:\DINEX_POC\01_raw_videos\raw_2026-12-08_15-00-00.mp4 --weights D:\DINEX_POC\models\best_poc2.pt --fps 2
```
Outputs per-second signals CSV, interval timeline, cycle counts, average Cycle Time, and Markdown shift summary.

### Step 7 — Manual Ground-Truth Validation (Acceptance Criteria)
1. Watch **2–3 hours** of video for chosen pilot stations and log actual `WORKING` / `NON-WORKING` intervals in a CSV matching `08_manual_ground_truth\ground_truth_template.csv` (have a second reviewer label 30 minutes to verify human-to-human agreement).
2. Run validation:
   ```powershell
   python 07_validate.py --pred D:\DINEX_POC\09_results_reports\intervals_<run>.csv --gt D:\DINEX_POC\08_manual_ground_truth\<your_gt>.csv
   ```
3. Check that **Part accuracy ≥ 95%**, **Operator recall ≥ 90%**, and **Station VA% is within ±5–8 percentage points** of manual ground truth. Tune `03_roi_config\logic_config.json` and re-run `python 06_logic_engine.py --signals ...` as needed (takes ~1 second!).
