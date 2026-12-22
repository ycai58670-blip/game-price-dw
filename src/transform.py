import logging
import os
import shutil
import tempfile
from pathlib import Path

import duckdb
import pandas as pd

from export_web import export_web_data

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DB_PATH = Path("data/game_price_dw.duckdb")
SQL_LAYERS = [Path("sql/01_dim"), Path("sql/02_dwd"), Path("sql/03_ads")]
DQ_DIR = Path("sql/04_dq")
EXPORT_SQL_DIR = Path("sql/05_exports")
EXPORT_DIR = Path("data/ads_export")


def run_transform():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    staging_dir = Path(tempfile.mkdtemp(prefix="ads_export_", dir=EXPORT_DIR.parent if EXPORT_DIR.parent.exists() else "."))
    try:
        for layer in SQL_LAYERS:
            files = sorted(layer.glob("*.sql"))
            if not files:
                raise RuntimeError(f"SQL layer is empty or missing: {layer}")
            for sql_file in files:
                logging.info("Executing model SQL: %s", sql_file)
                con.execute(sql_file.read_text(encoding="utf-8"))

        dq_files = sorted(DQ_DIR.glob("*.sql"))
        if not dq_files:
            raise RuntimeError(f"DQ directory is empty or missing: {DQ_DIR}")
        dq_frames = []
        for dq_file in dq_files:
            try:
                dq_frames.append(con.execute(dq_file.read_text(encoding="utf-8")).fetchdf())
            except Exception as exc:
                raise RuntimeError(f"DQ script failed [{dq_file}]: {exc}") from exc

        dq_df = pd.concat(dq_frames, ignore_index=True)
        report = Path("data/validation/dq_report.csv")
        report.parent.mkdir(parents=True, exist_ok=True)
        dq_df.to_csv(report, index=False)
        if (any(frame.empty for frame in dq_frames)
                or not dq_df["severity"].isin(["WARN", "ERROR"]).all()
                or not dq_df["failed_rows"].ge(0).fillna(False).all()):
            raise RuntimeError("Empty or malformed DQ report")
        print("\n=== Data quality report ===")
        print(dq_df.to_string(index=False))
        errors = dq_df[(dq_df["severity"] == "ERROR") & (dq_df["failed_rows"] > 0)]
        if not errors.empty:
            raise RuntimeError(f"Data quality checks failed:\n{errors.to_string(index=False)}")

        export_files = sorted(EXPORT_SQL_DIR.glob("*.sql"))
        if not export_files:
            raise RuntimeError(f"Export SQL directory is empty or missing: {EXPORT_SQL_DIR}")
        staging_dir.mkdir(parents=True, exist_ok=True)
        for export_file in export_files:
            query = export_file.read_text(encoding="utf-8").strip().rstrip(";")
            if not query:
                raise RuntimeError(f"Export SQL file is empty: {export_file}")
            output_path = (staging_dir / f"{export_file.stem}.csv").resolve()
            escaped_path = output_path.as_posix().replace("'", "''")
            row_count = con.execute(f"SELECT COUNT(*) FROM ({query}) AS export_rows").fetchone()[0]
            con.execute(f"COPY ({query}) TO '{escaped_path}' (HEADER, DELIMITER ',')")
            logging.info("Staged %s rows for %s", row_count, export_file.stem)

        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        for staged_file in staging_dir.glob("*.csv"):
            shutil.move(str(staged_file), str(EXPORT_DIR / staged_file.name))
        export_web_data(con)
    finally:
        con.close()
        shutil.rmtree(staging_dir, ignore_errors=True)


if __name__ == "__main__":
    run_transform()
