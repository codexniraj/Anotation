"""
07_validate.py — Validate POC-2 predicted intervals against manual ground truth.

Acceptance criterion (Manager brief):
  Station VA% / Working% within +/- 5-8 percentage points of manual ground truth.

Manual CSV format (place in `D:\\DINEX_POC\\08_manual_ground_truth\\`):
  station_id,start_sec,end_sec,actual_state,notes
  station_1,0,180,WORKING,Two operators fitting and tack welding
  station_1,180,260,NON-WORKING,Material waiting
"""

from __future__ import annotations

import argparse
from pathlib import Path
import pandas as pd

from poc2_config import DIRS, ensure_dirs


def intervals_to_1s_map(df: pd.DataFrame, state_col: str) -> dict[int, str]:
    sec_map: dict[int, str] = {}
    for _, r in df.iterrows():
        s = int(round(float(r["start_sec"])))
        e = int(round(float(r["end_sec"])))
        st = str(r[state_col]).strip().upper()
        for t in range(s, e):
            sec_map[t] = st
    return sec_map


def validate(pred_intervals_csv: Path, gt_csv: Path) -> Path:
    ensure_dirs()
    pred_df = pd.read_csv(pred_intervals_csv)
    gt_df = pd.read_csv(gt_csv)

    report_rows = []
    for st_id, gt_st in gt_df.groupby("station_id", sort=True):
        pred_st = pred_df[pred_df["station_id"] == st_id]
        gt_map = intervals_to_1s_map(gt_st, "actual_state")
        pred_map = intervals_to_1s_map(pred_st, "state")

        common = sorted(set(gt_map.keys()) & set(pred_map.keys()))
        if not common:
            print(f"[WARN] No overlapping timestamps for {st_id}")
            continue

        # Ignore UNKNOWN in accuracy numerator if ground truth is valid, but report it
        valid_secs = [t for t in common if gt_map[t] in ("WORKING", "NON-WORKING")]
        matches = sum(1 for t in valid_secs if pred_map[t] == gt_map[t])
        gt_work = sum(1 for t in valid_secs if gt_map[t] == "WORKING")
        pred_work = sum(1 for t in valid_secs if pred_map[t] == "WORKING")
        unknown_sec = sum(1 for t in valid_secs if pred_map[t] == "UNKNOWN")

        gt_pct = 100.0 * gt_work / len(valid_secs)
        pred_pct = 100.0 * pred_work / len(valid_secs)
        err_pp = pred_pct - gt_pct
        sec_acc = 100.0 * matches / len(valid_secs)
        passed = abs(err_pp) <= 8.0

        report_rows.append({
            "station_id": st_id,
            "overlap_sec": len(valid_secs),
            "gt_working_pct": round(gt_pct, 2),
            "pred_working_pct": round(pred_pct, 2),
            "error_pct_points": round(err_pp, 2),
            "frame_level_acc_pct": round(sec_acc, 2),
            "pred_unknown_sec": unknown_sec,
            "within_8pp_target": passed,
        })

    out_csv = DIRS["results"] / f"validation_{gt_csv.stem}.csv"
    out_df = pd.DataFrame(report_rows)
    out_df.to_csv(out_csv, index=False)
    print("\n--- Validation Results ---")
    print(out_df.to_string(index=False))
    print(f"\nSaved validation report: {out_csv}")
    return out_csv


def main():
    ap = argparse.ArgumentParser(description="Validate POC-2 predictions vs manual ground truth")
    ap.add_argument("--pred", type=Path, required=True, help="Predicted intervals_*.csv from 06_logic_engine.py")
    ap.add_argument("--gt", type=Path, required=True, help="Manual ground truth CSV")
    args = ap.parse_args()
    validate(args.pred, args.gt)


if __name__ == "__main__":
    main()
