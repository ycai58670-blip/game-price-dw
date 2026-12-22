import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import unquote

import duckdb
import pandas as pd

from extract import fetch_json, RateLimitError

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
DATA_DIR = Path("data/ods")
DEALS_GLOB = "data/ods/deals/**/*.parquet"
MANIFEST_GLOB = "data/ods/run_manifests/**/*.parquet"
VERIFICATION_GLOB = "data/ods/verifications/**/*.parquet"
DETAIL_URL = "https://www.cheapshark.com/api/1.0/deals"


def load_candidates(max_requests: int):
    manifest_files = list(Path("data/ods/run_manifests").rglob("*.parquet"))
    if not manifest_files:
        return pd.DataFrame()

    con = duckdb.connect()
    try:
        if list(Path("data/ods/verifications").rglob("*.parquet")):
            verification_sql = f"SELECT * FROM read_parquet('{VERIFICATION_GLOB}', union_by_name = true)"
        else:
            verification_sql = "SELECT CAST(NULL AS VARCHAR) AS missing_event_id, CAST(NULL AS TIMESTAMPTZ) AS checked_at_utc, CAST(NULL AS VARCHAR) AS promotion_status WHERE FALSE"

        query = f"""
            WITH valid_runs AS (
                SELECT snapshot_date, run_id, started_at_utc,
                       ROW_NUMBER() OVER (ORDER BY started_at_utc, run_id) AS run_seq,
                       LEAD(snapshot_date) OVER (ORDER BY started_at_utc, run_id) AS next_snapshot_date,
                       LEAD(run_id) OVER (ORDER BY started_at_utc, run_id) AS next_run_id
                FROM read_parquet('{MANIFEST_GLOB}', union_by_name = true)
                WHERE request_success AND manifest_status = 'VALID'
                  AND query_on_sale AND query_sort_by = 'DealRating'
                  AND pages_fetched >= total_pages_reported + 1
                  AND total_pages_header_present AND row_count > 0
                  AND stores_request_success AND unknown_deal_store_count = 0
            ),
            raw AS (
                SELECT CAST(run_id AS VARCHAR) AS run_id,
                       CAST(dealID AS VARCHAR) AS deal_id,
                       CAST(storeID AS VARCHAR) AS store_id,
                       CAST(gameID AS VARCHAR) AS game_id,
                       TRIM(CAST(title AS VARCHAR)) AS game_title
                FROM read_parquet('{DEALS_GLOB}', union_by_name = true)
            ),
            previous_objects AS (
                SELECT r.run_id, r.snapshot_date, r.next_run_id, r.next_snapshot_date,
                       d.store_id, d.game_id, MAX(d.deal_id) AS deal_id, MAX(d.game_title) AS game_title
                FROM valid_runs r JOIN raw d USING (run_id)
                WHERE r.next_run_id IS NOT NULL
                GROUP BY r.run_id, r.snapshot_date, r.next_run_id, r.next_snapshot_date, d.store_id, d.game_id
            ),
            missing_events AS (
                SELECT
                    md5(CONCAT(p.store_id, ':', p.game_id, ':', p.run_id, ':', p.next_run_id)) AS missing_event_id,
                    md5(CONCAT(p.store_id, ':', p.game_id, ':', p.run_id, ':', p.next_run_id)) AS task_id,
                    p.deal_id, p.store_id, p.game_id, p.game_title,
                    p.snapshot_date AS last_listed_at,
                    p.next_snapshot_date AS first_missing_at,
                    p.next_run_id AS source_snapshot_run_id,
                    r2.run_seq AS missing_run_seq
                FROM previous_objects p
                JOIN valid_runs r2 ON r2.run_id = p.next_run_id
                WHERE NOT EXISTS (
                    SELECT 1 FROM raw current
                    WHERE current.run_id = p.next_run_id
                      AND current.store_id = p.store_id AND current.game_id = p.game_id
                )
                  AND NOT EXISTS (
                    SELECT 1 FROM raw later
                    JOIN valid_runs lr ON lr.run_id = later.run_id
                    WHERE lr.run_seq > r2.run_seq
                      AND later.store_id = p.store_id AND later.game_id = p.game_id
                  )
            ),
            attempts AS (
                SELECT missing_event_id,
                       COUNT(*) AS attempt_count,
                       MAX(checked_at_utc) AS last_checked_at,
                       COUNT(*) FILTER (WHERE promotion_status IN ('ACTIVE', 'NO_ACTIVE_DEAL')) AS classified_count
                FROM ({verification_sql}) GROUP BY missing_event_id
            )
            SELECT m.*, COALESCE(a.attempt_count, 0) AS attempt_count, a.last_checked_at
            FROM missing_events m LEFT JOIN attempts a USING (missing_event_id)
            WHERE COALESCE(a.attempt_count, 0) < 3
              AND COALESCE(a.classified_count, 0) = 0
              AND (a.last_checked_at IS NULL OR CAST(a.last_checked_at AS DATE) < CURRENT_DATE)
            ORDER BY m.first_missing_at, attempt_count, m.store_id, m.game_id
            LIMIT {int(max_requests)}
        """
        return con.execute(query).fetchdf()
    finally:
        con.close()


def classify_detail(payload: object):
    if not isinstance(payload, dict) or not isinstance(payload.get("gameInfo"), dict):
        return "UNRESOLVED", None, None, "INVALID_RESPONSE"
    info = payload["gameInfo"]
    try:
        sale_price = float(info["salePrice"])
        normal_price = float(info["retailPrice"])
    except (KeyError, TypeError, ValueError):
        return "UNRESOLVED", None, None, "INVALID_RESPONSE"
    if sale_price < normal_price:
        return "ACTIVE", sale_price, normal_price, "CHEAPSHARK_DEAL_LOOKUP"
    if info.get("isOnSale") in (False, 0, "0"):
        return "NO_ACTIVE_DEAL", sale_price, normal_price, "CHEAPSHARK_DEAL_LOOKUP"
    return "UNRESOLVED", sale_price, normal_price, "TERMINAL_SEMANTICS_UNCONFIRMED"


def empty_verification_frame():
    columns = ["snapshot_date", "run_id", "checked_at_utc", "task_id", "missing_event_id", "deal_id", "store_id", "game_id", "last_listed_at", "first_missing_at", "source_snapshot_run_id", "request_status", "promotion_status", "sale_price_usd", "normal_price_usd", "evidence_source"]
    return pd.DataFrame({column: pd.Series(dtype="object") for column in columns})


def run_verification(max_requests: int | None = None, *, snapshot_date=None, batch_id=None):
    max_requests = max_requests or int(os.getenv("MAX_VERIFICATION_REQUESTS", "50"))
    candidates = load_candidates(max_requests)
    now = datetime.now(timezone.utc)
    run_id = batch_id or uuid.uuid4().hex
    snapshot_date = snapshot_date or now.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
    rows = []
    for candidate in candidates.to_dict("records"):
        request_status = "SUCCESS"
        promotion_status = "UNRESOLVED"
        sale_price = normal_price = None
        evidence_source = "REQUEST_FAILED"
        try:
            payload, _ = fetch_json(
                DETAIL_URL,
                params={"id": unquote(candidate["deal_id"])},
                max_retries=1,
            )
            promotion_status, sale_price, normal_price, evidence_source = classify_detail(payload)
        except RateLimitError as exc:
            logging.warning(
                "Verification stopped due to API rate limit: %s. "
                "Remaining candidates will be retried in future runs.",
                exc,
            )
            # Do not consume a verification attempt for a rate-limited candidate.
            break
        except Exception as exc:
            request_status = "REQUEST_FAILED"
            evidence_source = type(exc).__name__
            logging.warning("Verification failed for %s: %s", candidate["deal_id"], exc)
        rows.append({
            "snapshot_date": snapshot_date, "run_id": run_id,
            "checked_at_utc": now.isoformat(), "task_id": candidate["task_id"],
            "missing_event_id": candidate["missing_event_id"], "deal_id": candidate["deal_id"],
            "store_id": candidate["store_id"], "game_id": candidate["game_id"],
            "last_listed_at": candidate["last_listed_at"], "first_missing_at": candidate["first_missing_at"],
            "source_snapshot_run_id": candidate["source_snapshot_run_id"],
            "request_status": request_status, "promotion_status": promotion_status,
            "sale_price_usd": sale_price, "normal_price_usd": normal_price,
            "evidence_source": evidence_source,
        })

    output_dir = DATA_DIR / "verifications" / f"snapshot_date={snapshot_date}" / f"run_id={run_id}"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "verifications.parquet"
    (pd.DataFrame(rows) if rows else empty_verification_frame()).to_parquet(output_path, index=False)
    logging.info("Wrote %s verification facts to %s", len(rows), output_path)
    return output_path


if __name__ == "__main__":
    run_verification()
