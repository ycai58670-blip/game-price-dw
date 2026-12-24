
import logging
import math
import os
import random
import time
import uuid

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests


# ==================================================
# 1. 基础配置
# ==================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

API_BASE = "https://www.cheapshark.com/api/1.0"

HEADERS = {
    "User-Agent": (
        "GamePriceDW-Portfolio/1.0 "
        "(contact:ycai58670@gmail.com)"
    )
}

DATA_DIR = Path("data/ods")

TIMEZONE = ZoneInfo("Asia/Shanghai")


# ==================================================
# 2. API 请求控制参数
# ==================================================

CONNECT_TIMEOUT = 10
READ_TIMEOUT = 60

MAX_RETRIES = 4

MAX_RATE_LIMIT_WAIT_SECONDS = 60

RETRY_BASE_SECONDS = 5
RETRY_MAX_SECONDS = 60

PAGE_SIZE = 60
PAGE_INTERVAL_SECONDS = 1.5

# Initial operational tolerance for identical duplicate rows (0.5%).
MAX_DUPLICATE_RATE = 0.005

# 复用 HTTP 连接
SESSION = requests.Session()


# ==================================================
# 3. 自定义异常
# ==================================================

class RateLimitError(RuntimeError):
    """接口限流或要求延迟，当前任务无法继续请求。"""


# ==================================================
# 4. 指数退避
# ==================================================

def retry_delay(attempt: int) -> float:
    """
    指数退避 + 随机扰动。

    第一次重试：约 5~7 秒
    第二次重试：约 10~12 秒
    第三次重试：约 20~22 秒
    """

    delay = RETRY_BASE_SECONDS * (2 ** (attempt - 1))

    return min(
        delay + random.uniform(0, 2),
        RETRY_MAX_SECONDS,
    )


# ==================================================
# 5. 解析 Retry-After
# ==================================================

def parse_retry_after(value: str | None):
    """
    支持两种 Retry-After 格式：

    1. 等待秒数
    2. HTTP 日期

    无法解析时返回 None。
    """

    if not value:
        return None

    try:
        seconds = int(value)

        return seconds if seconds >= 0 else None

    except (ValueError, TypeError):

        try:
            retry_at = parsedate_to_datetime(value)

            if retry_at.tzinfo is None:
                return None

            now = datetime.now(timezone.utc)

            return max(
                0.0,
                (retry_at - now).total_seconds(),
            )

        except (ValueError, TypeError, OverflowError):
            return None


# ==================================================
# 6. 通用 API 请求函数
# ==================================================

def fetch_json(
    url: str,
    params: dict | None = None,
    max_retries: int = MAX_RETRIES,
    *,
    read_timeout: int = READ_TIMEOUT,
):

    if max_retries < 1:
        raise ValueError(
            "max_retries must be >= 1"
        )

    if read_timeout <= 0:
        raise ValueError(
            "read_timeout must be positive"
        )

    for attempt in range(1, max_retries + 1):

        started = time.monotonic()

        # ------------------------------------------
        # 6.1 网络请求及异常捕获
        # ------------------------------------------

        try:

            response = SESSION.get(
                url,
                params=params,
                headers=HEADERS,
                timeout=(
                    CONNECT_TIMEOUT,
                    read_timeout,
                ),
            )

        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
        ) as exc:

            if attempt >= max_retries:

                logging.error(
                    "Request failed: error=%s, attempts=%s",
                    type(exc).__name__,
                    attempt,
                )

                raise

            wait_seconds = retry_delay(attempt)

            logging.warning(
                "Network error=%s, "
                "attempt=%s/%s, retry in %.1fs",
                type(exc).__name__,
                attempt,
                max_retries,
                wait_seconds,
            )

            time.sleep(wait_seconds)

            continue

        elapsed = time.monotonic() - started

        logging.info(
            "HTTP status=%s, elapsed=%.2fs, "
            "attempt=%s/%s",
            response.status_code,
            elapsed,
            attempt,
            max_retries,
        )

        # ------------------------------------------
        # 6.2 HTTP 200：请求成功
        # ------------------------------------------

        if response.status_code == 200:

            try:
                payload = response.json()

            except requests.exceptions.JSONDecodeError:

                if attempt >= max_retries:
                    raise

                wait_seconds = retry_delay(attempt)

                logging.warning(
                    "Invalid JSON response. "
                    "Retry in %.1fs",
                    wait_seconds,
                )

                time.sleep(wait_seconds)

                continue

            return payload, response.headers

        # ------------------------------------------
        # 6.3 HTTP 429：API 限流
        # ------------------------------------------

        if response.status_code == 429:

            retry_after = parse_retry_after(
                response.headers.get("Retry-After")
            )

            if (
                retry_after is None
                or retry_after > MAX_RATE_LIMIT_WAIT_SECONDS
                or attempt >= max_retries
            ):

                raise RateLimitError(
                    "API rate limited: "
                    f"Retry-After={retry_after}, "
                    f"attempt={attempt}/{max_retries}"
                )

            wait_seconds = max(
                5,
                retry_after,
            )

            logging.warning(
                "Rate limited. Retry in %.1fs",
                wait_seconds,
            )

            time.sleep(wait_seconds)

            continue

        # ------------------------------------------
        # 6.4 HTTP 5xx：服务端临时异常
        # ------------------------------------------

        if response.status_code in (
            500,
            502,
            503,
            504,
        ):

            retry_header = response.headers.get(
                "Retry-After"
            )

            if retry_header is not None:

                wait_seconds = parse_retry_after(
                    retry_header
                )

                if (
                    wait_seconds is None
                    or wait_seconds > MAX_RATE_LIMIT_WAIT_SECONDS
                    or attempt >= max_retries
                ):

                    raise RateLimitError(
                        "Server temporarily unavailable: "
                        f"Retry-After={wait_seconds}"
                    )

                wait_seconds = max(
                    5,
                    wait_seconds,
                )

            else:

                if attempt >= max_retries:
                    response.raise_for_status()

                wait_seconds = retry_delay(attempt)

            logging.warning(
                "Server error=%s, retry in %.1fs",
                response.status_code,
                wait_seconds,
            )

            time.sleep(wait_seconds)

            continue

        # ------------------------------------------
        # 6.5 其他 HTTP 错误
        # ------------------------------------------

        response.raise_for_status()

        raise RuntimeError(
            f"Unexpected HTTP status: {response.status_code}"
        )

    raise RuntimeError(
        f"Request failed after {max_retries} attempts"
    )


# ==================================================
# 7. ODS Parquet 保存
# ==================================================

def save_partition(
    df: pd.DataFrame,
    table_name: str,
    snapshot_date: str,
    run_id: str,
):

    output_dir = (
        DATA_DIR
        / table_name
        / f"snapshot_date={snapshot_date}"
        / f"run_id={run_id}"
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path = (
        output_dir
        / f"{table_name}.parquet"
    )

    df.to_parquet(
        output_path,
        index=False,
    )

    logging.info(
        "Wrote %s rows to %s",
        len(df),
        output_path,
    )


# ==================================================
# 8. 添加采集元数据
# ==================================================

def attach_metadata(
    df: pd.DataFrame,
    snapshot_date: str,
    run_id: str,
    started_at: datetime,
):

    df = df.copy()

    df["snapshot_date"] = snapshot_date
    df["run_id"] = run_id
    df["ingested_at_utc"] = started_at.isoformat()

    return df


# ==================================================
# 9. 执行每日 ODS 数据采集
# ==================================================

def run_extract(
    max_pages: int | None = None,
):

    started_at = datetime.now(timezone.utc)

    snapshot_date = (
        started_at
        .astimezone(TIMEZONE)
        .date()
        .isoformat()
    )

    run_id = uuid.uuid4().hex

    if max_pages is None:

        max_pages = int(
            os.getenv(
                "MAX_DEAL_PAGES",
                "100",
            )
        )

    if max_pages < 1:

        raise ValueError(
            "MAX_DEAL_PAGES must be >= 1"
        )

    query_params = {
        "pageSize": PAGE_SIZE,
        "onSale": 1,
        "sortBy": "DealRating",
    }

    # ----------------------------------------------
    # 9.1 初始化运行状态
    # ----------------------------------------------

    deals = []

    known_store_ids = set()
    deal_store_ids = set()

    pages_fetched = 0

    total_pages_reported = 0
    total_pages_header_present = False

    unknown_store_count = 0

    # None means the uniqueness audit was not reached.
    unique_deal_count = None
    duplicate_deal_count = None
    duplicate_rate = None
    conflicting_duplicate_count = None
    duplicate_audit_status = "NOT_CHECKED"

    request_success = False
    stores_request_success = False

    error_type = None
    manifest_status = "INVALID"

    failure = None

    logging.info(
        "Starting extraction: date=%s, run_id=%s, "
        "max_pages=%s",
        snapshot_date,
        run_id,
        max_pages,
    )

    try:

        # ==========================================
        # 9.2 获取商店维度数据
        # ==========================================

        logging.info(
            "Fetching stores"
        )

        stores_data, _ = fetch_json(
            f"{API_BASE}/stores"
        )

        if (
            not isinstance(stores_data, list)
            or not stores_data
        ):

            raise RuntimeError(
                "Missing or invalid stores response"
            )

        if any(
            not isinstance(store, dict)
            or not str(
                store.get("storeID") or ""
            ).strip()
            for store in stores_data
        ):

            raise RuntimeError(
                "Invalid storeID in stores response"
            )

        known_store_ids = {
            str(store["storeID"])
            for store in stores_data
        }

        stores = attach_metadata(
            pd.DataFrame(stores_data),
            snapshot_date,
            run_id,
            started_at,
        )

        stores_request_success = True

        save_partition(
            stores,
            "stores",
            snapshot_date,
            run_id,
        )

        # ==========================================
        # 9.3 分页获取促销报价
        # ==========================================

        for page_number in range(max_pages):

            params = {
                **query_params,
                "pageNumber": page_number,
            }

            logging.info(
                "Requesting deals page %s",
                page_number + 1,
            )

            page, headers = fetch_json(
                f"{API_BASE}/deals",
                params=params,
            )

            pages_fetched += 1

            # --------------------------------------
            # 首页：分页完整性预检查
            # --------------------------------------

            if page_number == 0:

                total_pages_header_present = (
                    "X-Total-Page-Count" in headers
                )

                if not total_pages_header_present:

                    raise RuntimeError(
                        "Missing X-Total-Page-Count header"
                    )

                total_pages_reported = int(
                    headers["X-Total-Page-Count"]
                )

                if total_pages_reported < 0:

                    raise RuntimeError(
                        "Invalid pagination header"
                    )

                # 保持当前项目的分页口径：
                # 响应头记录最后一页的索引。
                expected_pages = (
                    total_pages_reported + 1
                )

                logging.info(
                    "Pagination plan: expected_pages=%s, "
                    "max_pages=%s",
                    expected_pages,
                    max_pages,
                )

                if expected_pages > max_pages:

                    raise RuntimeError(
                        f"Expected {expected_pages} pages, "
                        f"but limit is {max_pages}"
                    )

            # --------------------------------------
            # 页面结构检查
            # --------------------------------------

            if (
                not isinstance(page, list)
                or not page
            ):

                raise RuntimeError(
                    "Empty or malformed deals page "
                    f"{page_number}"
                )

            if any(
                not isinstance(deal, dict)
                for deal in page
            ):

                raise RuntimeError(
                    "Invalid deal object on page "
                    f"{page_number}"
                )

            deals.extend(page)

            logging.info(
                "Fetched page %s, cumulative rows %s",
                page_number + 1,
                len(deals),
            )

            if page_number >= total_pages_reported:
                break

            time.sleep(
                PAGE_INTERVAL_SECONDS
            )

        # ==========================================
        # 9.4 检查商店关联及分页完整性
        # ==========================================

        deal_store_ids = {
            str(deal["storeID"])
            for deal in deals
            if deal.get("storeID") is not None
        }

        unknown_store_count = len(
            deal_store_ids - known_store_ids
        )

        complete_pagination = (

            total_pages_header_present

            and total_pages_reported >= 0

            and pages_fetched
            == total_pages_reported + 1

            and len(deals) > 0

            and all(
                str(
                    deal.get("storeID") or ""
                ).strip()
                for deal in deals
            )

            and unknown_store_count == 0
        )

        if not complete_pagination:

            raise RuntimeError(
                "Incomplete pagination or invalid store "
                "references"
            )

        # 检查报价标识
        deal_ids = [
            str(deal.get("dealID") or "").strip()
            for deal in deals
        ]

        if not all(deal_ids):

            raise RuntimeError(
                "Missing dealID in extracted deals"
            )

        # Raw ODS retains every observed row. DWD deduplicates dealID.
        # Identical duplicates are tolerated only within the initial budget.
        unique_deal_count = len(set(deal_ids))
        duplicate_deal_count = len(deal_ids) - unique_deal_count
        duplicate_rate = duplicate_deal_count / len(deal_ids)

        seen_deals = {}
        conflicting_ids = set()
        for deal_id, deal in zip(deal_ids, deals):
            if deal_id not in seen_deals:
                seen_deals[deal_id] = deal
            elif seen_deals[deal_id] != deal:
                conflicting_ids.add(deal_id)

        conflicting_duplicate_count = len(conflicting_ids)
        duplicate_audit_status = "PASS"

        logging.info(
            "Deal uniqueness audit: raw_rows=%s, unique_deals=%s, "
            "duplicate_rows=%s, duplicate_rate=%.4f%%, "
            "conflicting_ids=%s",
            len(deal_ids),
            unique_deal_count,
            duplicate_deal_count,
            duplicate_rate * 100,
            conflicting_duplicate_count,
        )

        if conflicting_duplicate_count:
            duplicate_audit_status = "ERROR"
            raise RuntimeError(
                "Conflicting duplicate dealID detected: "
                f"count={conflicting_duplicate_count}"
            )

        if duplicate_rate > MAX_DUPLICATE_RATE:
            duplicate_audit_status = "ERROR"
            raise RuntimeError(
                "Duplicate rate exceeds quality threshold: "
                f"{duplicate_rate * 100:.4f}% > "
                f"{MAX_DUPLICATE_RATE * 100:.4f}%"
            )

        if duplicate_deal_count:
            duplicate_audit_status = "WARNING"
            logging.warning(
                "Minor identical duplicate deals: rows=%s, rate=%.4f%%. "
                "Retaining raw ODS rows for DWD deduplication. "
                "Snapshot coverage may be incomplete.",
                duplicate_deal_count,
                duplicate_rate * 100,
            )

        # ==========================================
        # 9.5 保存有效报价数据
        # ==========================================

        deals_df = attach_metadata(
            pd.DataFrame(deals),
            snapshot_date,
            run_id,
            started_at,
        )

        save_partition(
            deals_df,
            "deals",
            snapshot_date,
            run_id,
        )

        # ==========================================
        # 9.6 获取汇率数据
        # ==========================================

        logging.info(
            "Fetching exchange rates"
        )

        fx_data, _ = fetch_json(
            "https://api.frankfurter.dev/v2/rates",
            params={
                "base": "USD",
                "quotes": "CNY,EUR,GBP",
            },
        )

        if (
            not isinstance(fx_data, list)
            or not fx_data
        ):

            raise RuntimeError(
                "Missing or invalid FX response"
            )

        rates = {
            row["quote"]: float(row["rate"])
            for row in fx_data
            if isinstance(row, dict)
            and row.get("base") == "USD"
        }

        required_currencies = (
            "CNY",
            "EUR",
            "GBP",
        )

        if not all(
            currency in rates
            and math.isfinite(rates[currency])
            and rates[currency] > 0
            for currency in required_currencies
        ):

            raise RuntimeError(
                "Missing or invalid USD FX rates"
            )

        fx = attach_metadata(
            pd.DataFrame(fx_data),
            snapshot_date,
            run_id,
            started_at,
        )

        save_partition(
            fx,
            "fx_rates",
            snapshot_date,
            run_id,
        )

        # 所有采集环节成功后才允许标记 VALID
        request_success = True
        manifest_status = "VALID"

    except Exception as exc:

        request_success = False
        manifest_status = "INVALID"

        error_type = type(exc).__name__

        failure = exc

        logging.exception(
            "Extraction failed: run_id=%s, "
            "error_type=%s",
            run_id,
            error_type,
        )

    # ==============================================
    # 10. 重新汇总实际已获取报价的商店信息
    # ==============================================

    deal_store_ids = {
        str(deal["storeID"])
        for deal in deals
        if isinstance(deal, dict)
        and deal.get("storeID") is not None
    }

    unknown_store_count = len(
        deal_store_ids - known_store_ids
    )

    finished_at = datetime.now(timezone.utc)

    duration_seconds = (
        finished_at - started_at
    ).total_seconds()

    # ==============================================
    # 11. 生成运行清单
    # ==============================================

    manifest = pd.DataFrame([{

        "snapshot_date": snapshot_date,

        "run_id": run_id,

        "started_at_utc": started_at.isoformat(),

        "finished_at_utc": finished_at.isoformat(),

        "request_success": request_success,

        "manifest_status": manifest_status,

        "pages_requested": max_pages,

        "pages_fetched": pages_fetched,

        "total_pages_reported": total_pages_reported,

        "row_count": len(deals),

        "unique_deal_count": unique_deal_count,
        "duplicate_deal_count": duplicate_deal_count,
        "duplicate_rate": duplicate_rate,
        "conflicting_duplicate_count": conflicting_duplicate_count,
        "duplicate_audit_status": duplicate_audit_status,

        "stores_request_success": stores_request_success,

        "store_count": len(known_store_ids),

        "deal_store_count": len(deal_store_ids),

        "unknown_deal_store_count": unknown_store_count,

        "total_pages_header_present":
            total_pages_header_present,

        "query_on_sale": True,

        "query_sort_by": "DealRating",

        "error_type": error_type,
    }])

    # Keep all existing manifest fields and add optional audit fields.
    # Use stable nullable dtypes even when the audit was not reached.
    for column in (
        "unique_deal_count",
        "duplicate_deal_count",
        "conflicting_duplicate_count",
    ):
        manifest[column] = manifest[column].astype("Int64")

    manifest["duplicate_rate"] = manifest["duplicate_rate"].astype("Float64")

    save_partition(
        manifest,
        "run_manifests",
        snapshot_date,
        run_id,
    )

    # ==============================================
    # 12. 输出运行汇总
    # ==============================================

    logging.info(
        "Extraction summary: "
        "date=%s, run_id=%s, status=%s, "
        "pages=%s, rows=%s, duration=%.2fs",
        snapshot_date,
        run_id,
        manifest_status,
        pages_fetched,
        len(deals),
        duration_seconds,
    )

    # ==============================================
    # 13. 无效运行批次终止后续流程
    # ==============================================

    if manifest_status != "VALID":

        raise RuntimeError(
            f"INVALID run {run_id}: "
            f"pages={pages_fetched}, "
            f"last_index={total_pages_reported}, "
            f"header={total_pages_header_present}, "
            f"rows={len(deals)}, "
            f"unknown_stores={unknown_store_count}, "
            f"error_type={error_type}"
        ) from failure

    logging.info(
        "Extraction completed successfully"
    )

    return snapshot_date, run_id


# ==================================================
# 14. 程序入口
# ==================================================

if __name__ == "__main__":

    run_extract()
