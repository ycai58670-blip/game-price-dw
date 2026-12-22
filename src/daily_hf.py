"""Build from a fresh, isolated directory. Never mutate the restored Bucket copy."""
import argparse
import json
import logging
import os
import shutil
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ODS = Path("data/ods")
TABLES = ("stores", "deals", "fx_rates", "run_manifests")


def partition(table, day, run):
    return Path(table) / f"snapshot_date={day}" / f"run_id={run}" / f"{table}.parquet"


def choose_days(rows):
    chosen = {}
    for row in rows:
        if row["manifest_status"] != "VALID":
            continue
        day, run = str(row["snapshot_date"]), str(row["run_id"])
        date.fromisoformat(day)
        if not run.isalnum():
            raise ValueError("Bad run_id")
        if not (row["request_success"] and row["stores_request_success"]
                and row["query_on_sale"] and row["query_sort_by"] == "DealRating"
                and row["total_pages_header_present"] and row["row_count"] > 0
                and row["unknown_deal_store_count"] == 0
                and row["pages_fetched"] == row["total_pages_reported"] + 1):
            raise RuntimeError(f"Inconsistent VALID manifest {day}/{run}")
        key = (datetime.fromisoformat(str(row["started_at_utc"])), run)
        if day not in chosen or key > chosen[day][0]:
            chosen[day] = (key, row)
    if not chosen:
        raise RuntimeError("No valid history. Check HF_BUCKET and /ods before running.")
    return {day: value[1] for day, value in chosen.items()}


def read_history(history):
    from pyarrow.parquet import ParquetFile

    rows = []
    for file in (history / "run_manifests").rglob("*.parquet"):
        row, = ParquetFile(file).read().to_pylist()
        if file != history / partition("run_manifests", row["snapshot_date"], row["run_id"]):
            raise RuntimeError(f"Manifest path mismatch: {file}")
        rows.append(row)
    selected = choose_days(rows)
    for day, row in selected.items():
        for table in TABLES:
            path = history / partition(table, day, row["run_id"])
            count = ParquetFile(path).metadata.num_rows
            if count == 0 or (table == "deals" and count != row["row_count"]):
                raise RuntimeError(f"Incomplete history: {path}")
    return selected


def copy_file(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def check_export(day, run, days):
    web = Path("web/public/data")
    meta = json.loads((web / "metadata.json").read_text(encoding="utf-8"))
    data = json.loads((web / "deals.json").read_text(encoding="utf-8"))
    if any((d["snapshot_date"], d["run_id"]) != (day, run) for d in (meta, data)):
        raise RuntimeError("Export refers to the wrong run")
    ids = [d["deal_id"] for d in data["deals"]]
    if not ids or not all(ids) or len(set(ids)) != len(ids) or len(ids) != meta["quote_count"]:
        raise RuntimeError("Empty, duplicate or inconsistent web deals")
    if meta["history_snapshot_count"] != days:
        raise RuntimeError("History day count mismatch")
    print(f"Validated {day} run={run} quotes={len(ids)} history_days={days}")


def build(history, work):
    from extract import run_extract
    from verify_missing_deals import run_verification
    from transform import run_transform

    selected = read_history(history)
    work.mkdir(parents=True, exist_ok=False)
    os.chdir(work)
    shutil.copytree(ROOT / "sql", "sql")
    images = ROOT / "web/public/images"
    if images.is_dir():
        Path("web/public").mkdir(parents=True)
        Path("web/public/images").symlink_to(images, target_is_directory=True)

    day, run = run_extract()
    if max(selected) > day:
        raise RuntimeError("History contains a future snapshot")
    # Keep all batches in the Bucket, use only the latest valid batch per day here.
    for old_day, row in selected.items():
        if old_day != day:
            for table in TABLES:
                rel = partition(table, old_day, row["run_id"])
                copy_file(history / rel, ODS / rel)
    for file in (history / "verifications").rglob("*.parquet"):
        copy_file(file, ODS / file.relative_to(history))
    run_verification(snapshot_date=day, batch_id=run)
    run_transform()
    check_export(day, run, len(set(selected) | {day}))
    for table in (*TABLES, "verifications"):
        rel = partition(table, day, run)
        stage = "commit" if table == "run_manifests" else "payload"
        copy_file(ODS / rel, Path(stage) / rel)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    build(args.history.resolve(), args.work.resolve())
