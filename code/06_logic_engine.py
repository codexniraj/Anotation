"""
06_logic_engine.py — Configurable VA / NVA / UNKNOWN State Machine + Cycle Time Engine.

Reads intermediate CSV files from `D:\\DINEX_POC\\07_signals_csv\\` and configurable rules from
`D:\\DINEX_POC\\03_roi_config\\logic_config.json`, then outputs:
  1. Timeline intervals CSV (`WORKING` / `NON-WORKING` / `UNKNOWN` + `reason`)
  2. Per-station production summary CSV (`Available`, `Working`, `Non-Working`, `Unknown`, `Cycles`, `Avg CT`)
  3. Manager-readable Markdown summary report

Works on BOTH Laptop (Python + Pandas, no GPU) and RTX 3050 PC.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import pandas as pd

from poc2_config import DIRS, LOGIC_CONFIG_PATH, ensure_dirs


DEFAULT_LOGIC_CONFIG = {
    "idle_threshold_sec": 60.0,
    "motion_threshold_pct_video": 1.3,
    "motion_threshold_pct_5s_frames": 18.0,
    "arc_flash_threshold_px": 1500,
    "part_prob_threshold": 0.55,
    "part_hysteresis_sec": 5.0,
    "min_state_duration_sec": 5.0,
    "sustained_resume_sec": 1.2,
    "require_part_when_model_available": True,
}


def load_or_create_logic_config(path: Path = LOGIC_CONFIG_PATH) -> dict:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULT_LOGIC_CONFIG, indent=2), encoding="utf-8")
        return dict(DEFAULT_LOGIC_CONFIG)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for k, v in DEFAULT_LOGIC_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


def smooth_part_presence(df_st: pd.DataFrame, prob_thresh: float, hyst_sec: float) -> list[int]:
    """
    Apply hysteresis on part_prob so a hand covering the part briefly does not flip PRESENT -> ABSENT.
    Returns 1 (present), 0 (absent), or -1 (model not run yet / N/A).
    """
    probs = df_st["part_prob"].astype(float).tolist()
    times = df_st["timestamp_sec"].astype(float).tolist()
    if all(p < 0 for p in probs):
        return [-1] * len(probs)

    state = 1 if probs[0] >= prob_thresh else 0
    absent_since: float | None = None
    out: list[int] = []
    for t, p in zip(times, probs):
        if p >= prob_thresh:
            state = 1
            absent_since = None
        else:
            if state == 1:
                if absent_since is None:
                    absent_since = t
                if (t - absent_since) >= hyst_sec:
                    state = 0
        out.append(state)
    return out


def classify_station(df_st: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, dict]:
    df_st = df_st.sort_values("timestamp_sec").reset_index(drop=True)
    times = df_st["timestamp_sec"].astype(float).tolist()
    if len(times) < 2:
        return pd.DataFrame(), {}

    # Choose motion threshold depending on whether CSV came from 5s frames or 2-5 FPS video
    median_dt = float(pd.Series(times).diff().dropna().median())
    is_5s_mode = median_dt >= 3.0
    motion_thresh = float(cfg["motion_threshold_pct_5s_frames"] if is_5s_mode else cfg["motion_threshold_pct_video"])
    idle_limit = float(cfg["idle_threshold_sec"])
    arc_thresh = int(cfg["arc_flash_threshold_px"])
    resume_req = 0.0 if is_5s_mode else float(cfg["sustained_resume_sec"])

    part_flags = smooth_part_presence(df_st, float(cfg["part_prob_threshold"]), float(cfg["part_hysteresis_sec"]))
    has_yolo = any(pf >= 0 for pf in part_flags)

    rows = []
    idle_sec = 0.0
    active_streak = 0.0
    completed_cycles = 0
    prev_part = part_flags[0]

    for i in range(len(df_st)):
        dt = (times[i + 1] - times[i]) if i + 1 < len(df_st) else median_dt
        dt = max(0.2, min(dt, 10.0))  # guard against gaps across shifts/days

        quality = str(df_st.loc[i, "frame_quality"])
        motion = float(df_st.loc[i, "motion_energy"])
        arc_px = int(df_st.loc[i, "arc_flash_px"])
        person_in = int(df_st.loc[i, "person_in_roi"])
        part_p = part_flags[i]

        if has_yolo and prev_part == 1 and part_p == 0:
            completed_cycles += 1
        prev_part = part_p

        if quality != "OK":
            state = "UNKNOWN"
            reason = f"video_{quality.lower()}"
        else:
            arc_hit = arc_px >= arc_thresh
            motion_hit = (motion >= motion_thresh) or arc_hit

            if has_yolo and cfg.get("require_part_when_model_available", True):
                if part_p == 0:
                    idle_sec += dt
                    active_streak = 0.0
                    state = "NON-WORKING"
                    reason = "fixture_empty_no_part"
                elif motion_hit and (person_in == 1 or arc_hit):
                    active_streak += dt
                    if idle_sec < 5.0 or active_streak >= resume_req or arc_hit:
                        idle_sec = 0.0
                    else:
                        idle_sec += dt
                    state = "WORKING" if idle_sec < idle_limit else "NON-WORKING"
                    reason = "weld_arc_detected" if arc_hit else "part_and_active_work"
                else:
                    active_streak = 0.0
                    idle_sec += dt
                    if idle_sec < idle_limit:
                        state = "WORKING"
                        reason = f"temporary_pause_under_{int(idle_limit)}s"
                    else:
                        state = "NON-WORKING"
                        reason = f"idle_exceeded_{int(idle_limit)}s"
            else:
                # Motion-only baseline when YOLO part/person predictions are not yet attached
                if motion_hit:
                    active_streak += dt
                    if idle_sec < 5.0 or active_streak >= resume_req or arc_hit:
                        idle_sec = 0.0
                    else:
                        idle_sec += dt
                    state = "WORKING"
                    reason = "baseline_arc_flash" if arc_hit else "baseline_motion_active"
                else:
                    active_streak = 0.0
                    idle_sec += dt
                    if idle_sec < idle_limit:
                        state = "WORKING"
                        reason = f"baseline_pause_under_{int(idle_limit)}s"
                    else:
                        state = "NON-WORKING"
                        reason = f"baseline_idle_over_{int(idle_limit)}s"

        rows.append({
            "station_id": df_st.loc[i, "station_id"],
            "date_str": df_st.loc[i, "date_str"],
            "shift": df_st.loc[i, "shift"],
            "timestamp_sec": times[i],
            "clock_str": df_st.loc[i, "clock_str"],
            "dt_sec": round(dt, 2),
            "state": state,
            "reason": reason,
        })

    res_df = pd.DataFrame(rows)

    # Collapse consecutive identical state+reason rows into clean timeline intervals
    intervals = []
    cur = None
    for _, r in res_df.iterrows():
        if cur is None:
            cur = dict(r)
            cur["start_clock"] = r["clock_str"]
            cur["end_clock"] = r["clock_str"]
            cur["start_sec"] = r["timestamp_sec"]
            cur["end_sec"] = r["timestamp_sec"] + r["dt_sec"]
            cur["duration_sec"] = r["dt_sec"]
        elif r["state"] == cur["state"] and r["reason"] == cur["reason"] and (r["timestamp_sec"] - cur["end_sec"]) <= 10.0:
            cur["end_clock"] = r["clock_str"]
            cur["end_sec"] = r["timestamp_sec"] + r["dt_sec"]
            cur["duration_sec"] += r["dt_sec"]
        else:
            intervals.append(cur)
            cur = dict(r)
            cur["start_clock"] = r["clock_str"]
            cur["end_clock"] = r["clock_str"]
            cur["start_sec"] = r["timestamp_sec"]
            cur["end_sec"] = r["timestamp_sec"] + r["dt_sec"]
            cur["duration_sec"] = r["dt_sec"]
    if cur is not None:
        intervals.append(cur)

    iv_df = pd.DataFrame([{
        "station_id": x["station_id"],
        "date_str": x["date_str"],
        "shift": x["shift"],
        "start_clock": x["start_clock"],
        "end_clock": x["end_clock"],
        "start_sec": round(x["start_sec"], 2),
        "end_sec": round(x["end_sec"], 2),
        "duration_sec": round(x["duration_sec"], 2),
        "state": x["state"],
        "reason": x["reason"],
    } for x in intervals])

    avail = float(res_df["dt_sec"].sum())
    work = float(res_df.loc[res_df["state"] == "WORKING", "dt_sec"].sum())
    nva = float(res_df.loc[res_df["state"] == "NON-WORKING", "dt_sec"].sum())
    unk = float(res_df.loc[res_df["state"] == "UNKNOWN", "dt_sec"].sum())
    known = work + nva
    work_pct = (work / known * 100.0) if known > 0 else 0.0
    avg_ct = (work / completed_cycles) if completed_cycles > 0 else 0.0

    summary = {
        "station_id": str(df_st.loc[0, "station_id"]),
        "mode": "yolo_and_motion" if has_yolo else "motion_only_baseline",
        "available_sec": round(avail, 1),
        "working_sec": round(work, 1),
        "non_working_sec": round(nva, 1),
        "unknown_sec": round(unk, 1),
        "working_pct_of_known": round(work_pct, 2),
        "completed_cycles": completed_cycles if has_yolo else "N/A (needs YOLO part model)",
        "avg_cycle_sec": round(avg_ct, 1) if completed_cycles > 0 else "N/A",
    }
    return iv_df, summary


def run_logic(signals_csv: Path, run_tag: str = "") -> tuple[Path, Path, Path]:
    ensure_dirs()
    cfg = load_or_create_logic_config(LOGIC_CONFIG_PATH)
    df = pd.read_csv(signals_csv)
    tag = run_tag or signals_csv.stem.replace("signals_", "")

    all_ivs = []
    summaries = []
    for st_id, df_st in df.groupby("station_id", sort=True):
        iv_df, sum_row = classify_station(df_st, cfg)
        if not iv_df.empty:
            all_ivs.append(iv_df)
        if sum_row:
            summaries.append(sum_row)

    iv_out = DIRS["results"] / f"intervals_{tag}.csv"
    sum_out = DIRS["results"] / f"station_summary_{tag}.csv"
    rep_out = DIRS["results"] / f"report_{tag}.md"

    pd.concat(all_ivs, ignore_index=True).to_csv(iv_out, index=False)
    sum_df = pd.DataFrame(summaries)
    sum_df.to_csv(sum_out, index=False)

    lines = [
        f"# Dinex POC-2 Station Time Analysis (`{tag}`)",
        "",
        f"- **Source signals CSV:** `{signals_csv}`",
        f"- **Idle threshold:** `{cfg['idle_threshold_sec']} s` (`NON-WORKING` after >60s stillness)",
        f"- **Detection mode:** `{sum_df['mode'].iloc[0] if not sum_df.empty else 'unknown'}`",
        "",
        "## Station Summary",
        "",
        "| Station | Available (s) | Working (s) | Non-Working (s) | Unknown (s) | Working % | Cycles |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for _, r in sum_df.iterrows():
        lines.append(
            f"| {r['station_id']} | {r['available_sec']} | {r['working_sec']} | "
            f"{r['non_working_sec']} | {r['unknown_sec']} | {r['working_pct_of_known']}% | {r['completed_cycles']} |"
        )
    rep_out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Saved intervals : {iv_out}")
    print(f"Saved summary   : {sum_out}")
    print(f"Saved MD report : {rep_out}")
    return iv_out, sum_out, rep_out


def main():
    ap = argparse.ArgumentParser(description="Dinex POC-2 VA/NVA Logic Engine")
    ap.add_argument("--signals", type=Path, required=True, help="Path to CSV from 05_extract_signals.py")
    ap.add_argument("--tag", default="", help="Optional output tag")
    args = ap.parse_args()
    run_logic(args.signals, args.tag)


if __name__ == "__main__":
    main()
