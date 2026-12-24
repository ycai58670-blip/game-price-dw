import json
import logging
import math
import shutil
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb

from enrich_rating_sources import enrich_sources

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DB_PATH = Path("data/game_price_dw.duckdb")
WEB_DATA_DIR = Path("web/public/data")


def json_value(value):
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def records(cursor):
    names = [column[0] for column in cursor.description]
    return [
        {name: json_value(value) for name, value in zip(names, row)}
        for row in cursor.fetchall()
    ]


def build_payloads(con):
    manifest = con.execute(
        """
        SELECT snapshot_date, run_id, finished_at_utc, row_count
        FROM dwd_run_manifest
        WHERE request_success AND manifest_status = 'VALID'
          AND query_on_sale AND query_sort_by = 'DealRating'
          AND pages_fetched >= total_pages_reported + 1
          AND total_pages_header_present AND row_count > 0
          AND stores_request_success AND unknown_deal_store_count = 0
        ORDER BY started_at_utc DESC, run_id DESC
        LIMIT 1
        """
    ).fetchone()
    if manifest is None:
        raise RuntimeError("No valid complete manifest is available for web export")

    snapshot_date, run_id, finished_at_utc, manifest_rows = manifest
    deals = records(con.execute(
        """
        WITH store_prices AS (
            SELECT game_id, store_id, MIN(sale_price_usd) AS store_price_usd
            FROM dwd_deal_daily_snapshot
            WHERE snapshot_date = ? AND run_id = ? AND sale_price_usd IS NOT NULL
            GROUP BY game_id, store_id
        ),
        ranked_store_prices AS (
            SELECT
                game_id,
                store_id,
                store_price_usd,
                ROW_NUMBER() OVER (
                    PARTITION BY game_id
                    ORDER BY store_price_usd, store_id
                ) AS store_price_rank
            FROM store_prices
        ),
        cross_store_metrics AS (
            SELECT
                game_id,
                COUNT(*) AS store_count,
                MIN(store_price_usd) AS best_store_price_usd,
                MIN(store_price_usd) FILTER (WHERE store_price_rank = 2) AS second_store_price_usd
            FROM ranked_store_prices
            GROUP BY game_id
        )
        SELECT
            d.game_id,
            d.deal_id,
            d.game_title AS name,
            d.store_name AS store,
            d.store_id,
            d.sale_price_usd AS price,
            d.normal_price_usd AS original,
            d.discount_pct AS discount,
            d.is_on_sale,
            d.steam_rating_pct,
            d.steam_rating_count AS rating_count,
            d.metacritic_score,
            d.deal_rating AS platform_rating,
            v.bayesian_rating AS bayesian_rating,
            v.deal_value_index,
            x.store_count,
            ROUND(x.second_store_price_usd - x.best_store_price_usd, 2) AS cross_store_saving_usd,
            COALESCE(r.is_recent_low, FALSE) AS is_recent_low,
            d.steam_app_id,
            d.release_date,
            d.snapshot_date
        FROM dwd_deal_daily_snapshot d
        LEFT JOIN ads_top_value_deals v
          ON v.snapshot_date = d.snapshot_date
         AND v.deal_id = d.deal_id
        LEFT JOIN cross_store_metrics x
          ON x.game_id = d.game_id
        LEFT JOIN ads_recent_low_tag r
          ON r.snapshot_date = d.snapshot_date
         AND r.run_id = d.run_id
         AND r.store_id = d.store_id
         AND r.game_id = d.game_id
        WHERE d.snapshot_date = ? AND d.run_id = ?
        ORDER BY v.deal_value_rank NULLS LAST, d.deal_rating DESC NULLS LAST,
                 d.game_id, d.store_id, d.deal_id
        """,
        [snapshot_date, run_id, snapshot_date, run_id],
    ))
    enrich_sources(deals, snapshot_date, run_id)
    for deal in deals:
        app_id = deal["steam_app_id"]
        image_path = Path("web/public/images") / f"{app_id}.jpg" if app_id else None
        deal["image"] = f"images/{app_id}.jpg" if image_path and image_path.is_file() else None

    store_rows = records(con.execute(
        """
        SELECT store_id, store_name AS name, is_active
        FROM dim_store
        WHERE is_active
        ORDER BY store_name, store_id
        """
    ))

    market = {
        "snapshot_date": snapshot_date.isoformat(),
        "currency": "USD",
        "quote_count": len(deals),
        "active_store_count": len({row["store_id"] for row in deals}),
        "average_discount_pct": con.execute(
            "SELECT ROUND(AVG(discount_pct), 2) FROM dwd_deal_daily_snapshot WHERE snapshot_date = ? AND run_id = ?",
            [snapshot_date, run_id],
        ).fetchone()[0],
        "scored_deal_count": sum(row["deal_value_index"] is not None for row in deals),
        "stores": records(con.execute(
            """
            SELECT store_id, store_name AS name,
                   COUNT(*) AS quote_count,
                   ROUND(AVG(discount_pct), 2) AS average_discount_pct,
                   ROUND(AVG(sale_price_usd), 2) AS average_price_usd
            FROM dwd_deal_daily_snapshot
            WHERE snapshot_date = ? AND run_id = ?
            GROUP BY store_id, store_name
            ORDER BY quote_count DESC, store_name, store_id
            """,
            [snapshot_date, run_id],
        )),
        "price_bands": records(con.execute(
            """
            WITH game_lowest_prices AS (
                SELECT game_id, MIN(sale_price_usd) AS lowest_price_usd
                FROM dwd_deal_daily_snapshot
                WHERE snapshot_date = ? AND run_id = ?
                  AND sale_price_usd IS NOT NULL
                  AND sale_price_usd >= 0
                GROUP BY game_id
            )
            SELECT CASE
                     WHEN lowest_price_usd < 5 THEN '0-5'
                     WHEN lowest_price_usd < 10 THEN '5-10'
                     WHEN lowest_price_usd < 20 THEN '10-20'
                     WHEN lowest_price_usd < 40 THEN '20-40'
                     ELSE '40+'
                   END AS label,
                   COUNT(*) AS game_count
            FROM game_lowest_prices
            GROUP BY 1
            ORDER BY CASE label WHEN '0-5' THEN 1 WHEN '5-10' THEN 2 WHEN '10-20' THEN 3 WHEN '20-40' THEN 4 ELSE 5 END
            """,
            [snapshot_date, run_id],
        )),
        "discount_bands": records(con.execute(
            """
            SELECT CASE
                     WHEN discount_pct < 20 THEN '0-20%'
                     WHEN discount_pct < 40 THEN '20-40%'
                     WHEN discount_pct < 60 THEN '40-60%'
                     WHEN discount_pct < 80 THEN '60-80%'
                     ELSE '80%+'
                   END AS label,
                   COUNT(*) AS quote_count
            FROM dwd_deal_daily_snapshot
            WHERE snapshot_date = ? AND run_id = ? AND discount_pct IS NOT NULL
            GROUP BY 1
            ORDER BY CASE label WHEN '0-20%' THEN 1 WHEN '20-40%' THEN 2 WHEN '40-60%' THEN 3 WHEN '60-80%' THEN 4 ELSE 5 END
            """,
            [snapshot_date, run_id],
        )),
    }

    history = records(con.execute(
        """
        SELECT d.snapshot_date, d.store_id, d.game_id, d.deal_id,
               d.sale_price_usd AS price, d.normal_price_usd AS original,
               d.discount_pct AS discount
        FROM dwd_deal_daily_snapshot d
        JOIN dwd_run_manifest m USING (snapshot_date, run_id)
        WHERE m.request_success AND m.manifest_status = 'VALID'
          AND m.query_on_sale AND m.query_sort_by = 'DealRating'
          AND m.pages_fetched >= m.total_pages_reported + 1
          AND m.total_pages_header_present AND m.row_count > 0
          AND m.stores_request_success AND m.unknown_deal_store_count = 0
        ORDER BY snapshot_date, store_id, game_id, deal_id
        """
    ))

    # 每日有效报价数量，用于“优惠趋势”页面。
    # history 已经过有效运行清单筛选，未观测日期不补零。
    daily_counts = {}
    for row in history:
        day = row["snapshot_date"]
        daily_counts[day] = daily_counts.get(day, 0) + 1

    market["daily"] = [
        {"snapshot_date": day, "quote_count": count}
        for day, count in sorted(daily_counts.items())
    ]

    metadata = {
        "snapshot_date": snapshot_date.isoformat(),
        "run_id": run_id,
        "generated_at_utc": json_value(finished_at_utc),
        "source": "DuckDB ADS after DQ gate",
        "currency": "USD",
        "quote_count": len(deals),
        "store_count": market["active_store_count"],
        "scored_deal_count": market["scored_deal_count"],
        "history_observation_count": len(history),
        "history_snapshot_count": con.execute("SELECT COUNT(DISTINCT snapshot_date) FROM dwd_deal_daily_snapshot").fetchone()[0],
        "manifest_row_count": manifest_rows,
    }
    return {
        "deals.json": {"snapshot_date": snapshot_date.isoformat(), "run_id": run_id, "currency": "USD", "deals": deals},
        "stores.json": {"snapshot_date": snapshot_date.isoformat(), "stores": store_rows},
        "market.json": market,
        "history.json": {"history": history},
        "metadata.json": metadata,
    }


def export_web_data(connection=None):
    owns_connection = connection is None
    con = connection or duckdb.connect(str(DB_PATH), read_only=True)
    try:
        payloads = build_payloads(con)
    finally:
        if owns_connection:
            con.close()

    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix="web_data_", dir=WEB_DATA_DIR.parent))
    try:
        for filename, payload in payloads.items():
            path = staging_dir / filename
            path.write_text(
                json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
                encoding="utf-8",
            )
        for filename in payloads:
            shutil.move(str(staging_dir / filename), str(WEB_DATA_DIR / filename))
        logging.info("Exported %s JSON datasets to %s", len(payloads), WEB_DATA_DIR)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


if __name__ == "__main__":
    export_web_data()
