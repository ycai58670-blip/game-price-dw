import logging
from pathlib import Path

import duckdb

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

DB_PATH = Path("data/game_price_dw.duckdb")
EXPORT_DIR = Path("data/ads_export")
SQL_FILES = [
    Path("sql/01_dim.sql"),
    Path("sql/02_dwd.sql"),
    Path("sql/03_ads.sql"),
]
DQ_FILE = Path("sql/04_dq_checks.sql")


def run_transform():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH))
    try:
        # 1. 按分层顺序执行建表 SQL
        for sql_file in SQL_FILES:
            logging.info(f"执行分层脚本: {sql_file}")
            sql_text = sql_file.read_text(encoding="utf-8")
            con.execute(sql_text)

        # 2. 执行数据质量校验
        logging.info(f"执行数据质量稽核: {DQ_FILE}")
        dq_sql = DQ_FILE.read_text(encoding="utf-8")
        dq_df = con.execute(dq_sql).fetchdf()
        print("\n=== 数据质量稽核报告 (DQ Checks) ===")
        print(dq_df.to_string(index=False))

        # 若存在 ERROR 级别失败，立即报错阻断
        errors = dq_df[(dq_df["severity"] == "ERROR") & (dq_df["failed_rows"] > 0)]
        if not errors.empty:
            raise RuntimeError(f"数据质量校验未通过:\n{errors.to_string(index=False)}")

        # 3. 打印业务汇总预览
        print("\n=== 商店促销 KPI 预览 (ads_store_discount_kpi) ===")
        kpi_df = con.execute(
            "SELECT * FROM ads_store_discount_kpi ORDER BY active_deal_cnt DESC LIMIT 10"
        ).fetchdf()
        print(kpi_df.to_string(index=False))

        # 4. 导出 ADS 结果供 BI 工具直接读取
        for tbl in ["ads_game_cross_store_best", "ads_store_discount_kpi"]:
            out_csv = EXPORT_DIR / f"{tbl}.csv"
            con.execute(f"COPY {tbl} TO '{out_csv.as_posix()}' (HEADER, DELIMITER ',')")
            logging.info(f"已导出 BI 数据源: {out_csv}")

    finally:
        con.close()


if __name__ == "__main__":
    run_transform()