import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

API_BASE = "https://www.cheapshark.com/api/1.0"
HEADERS = {"User-Agent": "GamePriceDW-Portfolio/1.0 (contact:ycai58670@gmail.com)"}
DATA_DIR = Path("data/ods")


MAX_RATE_LIMIT_WAIT_SECONDS = 60


class RateLimitError(RuntimeError):
    """The API is rate limited and cannot be retried within this request's budget."""


def fetch_json(
    url: str,
    params: dict | None = None,
    max_retries: int = 3,
):
    for attempt in range(1, max_retries + 1):
        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=20,
        )
        if response.status_code == 200:
            return response.json(), response.headers

        if response.status_code == 429:
            retry_after = response.headers.get(
                "Retry-After", str(10 * attempt)
            )
            try:
                wait_seconds = int(retry_after)
            except (ValueError, TypeError):
                raise RateLimitError(
                    f"Rate limited with unsupported Retry-After: {retry_after}"
                )

            if (
                wait_seconds > MAX_RATE_LIMIT_WAIT_SECONDS
                or wait_seconds < 0
                or attempt >= max_retries
            ):
                raise RateLimitError(
                    f"Rate limited. Retry-After={wait_seconds}s, "
                    f"attempt={attempt}/{max_retries}"
                )

            logging.warning(
                "Rate limited, retrying in %s seconds", wait_seconds
            )
            time.sleep(wait_seconds)
            continue

        response.raise_for_status()
    raise RuntimeError(f"Request failed after retries: {url}")


def save_partition(df: pd.DataFrame, table_name: str, snapshot_date: str, run_id: str):
    output_dir = DATA_DIR / table_name / f"snapshot_date={snapshot_date}" / f"run_id={run_id}"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{table_name}.parquet"
    df.to_parquet(output_path, index=False)
    logging.info("Wrote %s rows to %s", len(df), output_path)


def run_extract(max_pages: int | None = None):
    started_at = datetime.now(timezone.utc)
    snapshot_date = started_at.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
    run_id = uuid.uuid4().hex
    max_pages = max_pages or int(os.getenv("MAX_DEAL_PAGES", "100"))
    query_params = {"pageSize": 60, "onSale": 1, "sortBy": "DealRating"}

    stores_data, _ = fetch_json(f"{API_BASE}/stores")
    if not stores_data or any(not str(s.get("storeID") or "").strip() for s in stores_data):
        raise RuntimeError("Missing stores or invalid storeID")
    stores = pd.DataFrame(stores_data)
    known_store_ids = {str(store.get("storeID")) for store in stores_data}
    stores["snapshot_date"] = snapshot_date
    stores["run_id"] = run_id
    stores["ingested_at_utc"] = started_at.isoformat()
    save_partition(stores, "stores", snapshot_date, run_id)

    deals = []
    pages_fetched = 0
    total_pages_reported = 0
    total_pages_header_present = False
    request_success = True
    error_type = None
    try:
        for page_number in range(max_pages):
            params = {**query_params, "pageNumber": page_number}
            page, headers = fetch_json(f"{API_BASE}/deals", params=params)
            pages_fetched += 1
            if page_number == 0:
                total_pages_header_present = "X-Total-Page-Count" in headers
                total_pages_reported = int(headers.get("X-Total-Page-Count", 0))
            if not isinstance(page, list) or not page:
                raise RuntimeError(f"Empty or malformed deals page {page_number}")
            deals.extend(page)
            logging.info("Fetched page %s, cumulative rows %s", page_number + 1, len(deals))
            if page_number >= total_pages_reported:
                break
            time.sleep(1.5)
    except Exception as exc:
        request_success = False
        error_type = type(exc).__name__
        logging.exception("Deal extraction failed")

    deal_store_ids = {str(deal.get("storeID")) for deal in deals if deal.get("storeID") is not None}
    unknown_store_count = len(deal_store_ids - known_store_ids)
    complete_pagination = (
        request_success
        and total_pages_header_present
        and total_pages_reported >= 0
        and pages_fetched == total_pages_reported + 1
        and all(str(d.get("storeID") or "").strip() for d in deals)
        and len(deals) > 0
        and unknown_store_count == 0
    )
    manifest_status = "VALID" if complete_pagination else "INVALID"
    manifest = pd.DataFrame([{
        "snapshot_date": snapshot_date,
        "run_id": run_id,
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "request_success": request_success,
        "manifest_status": manifest_status,
        "pages_requested": max_pages,
        "pages_fetched": pages_fetched,
        "total_pages_reported": total_pages_reported,
        "row_count": len(deals),
        "stores_request_success": True,
        "store_count": len(known_store_ids),
        "deal_store_count": len(deal_store_ids),
        "unknown_deal_store_count": unknown_store_count,
        "total_pages_header_present": total_pages_header_present,
        "query_on_sale": True,
        "query_sort_by": "DealRating",
        "error_type": error_type,
    }])
    if not complete_pagination:
        save_partition(manifest, "run_manifests", snapshot_date, run_id)
        raise RuntimeError(
            f"INVALID run {run_id}: pages={pages_fetched}, last_index={total_pages_reported}, "
            f"header={total_pages_header_present}, rows={len(deals)}, unknown_stores={unknown_store_count}"
        )

    deals_df = pd.DataFrame(deals)
    deals_df["snapshot_date"] = snapshot_date
    deals_df["run_id"] = run_id
    deals_df["ingested_at_utc"] = started_at.isoformat()
    save_partition(deals_df, "deals", snapshot_date, run_id)

    fx_data, _ = fetch_json(
        "https://api.frankfurter.dev/v2/rates",
        params={"base": "USD", "quotes": "CNY,EUR,GBP"},
    )
    import math
    rates = {r["quote"]: float(r["rate"]) for r in fx_data if r.get("base") == "USD"}
    if not all(k in rates and math.isfinite(rates[k]) and rates[k] > 0 for k in ("CNY", "EUR", "GBP")):
        raise RuntimeError("Missing or invalid USD FX rates")
    fx = pd.DataFrame(fx_data)
    fx["snapshot_date"] = snapshot_date
    fx["run_id"] = run_id
    fx["ingested_at_utc"] = started_at.isoformat()
    save_partition(fx, "fx_rates", snapshot_date, run_id)
    manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    save_partition(manifest, "run_manifests", snapshot_date, run_id)
    return snapshot_date, run_id


if __name__ == "__main__":
    run_extract()
