
import logging
import math
import os
import time
import uuid

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import unquote

import duckdb
import pandas as pd

from extract import fetch_json, RateLimitError


# ==================================================
# 1. 基础配置
# ==================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

DATA_DIR = Path("data/ods")

DEALS_GLOB = "data/ods/deals/**/*.parquet"

MANIFEST_GLOB = (
    "data/ods/run_manifests/**/*.parquet"
)

VERIFICATION_GLOB = (
    "data/ods/verifications/**/*.parquet"
)

DETAIL_URL = (
    "https://www.cheapshark.com/api/1.0/deals"
)

TIMEZONE = ZoneInfo("Asia/Shanghai")


# ==================================================
# 2. 核验任务控制参数
# ==================================================

# 默认每个批次最多核验20个退榜商品
DEFAULT_MAX_VERIFICATION_REQUESTS = 20

# 默认核验时间预算：5分钟
DEFAULT_VERIFICATION_TIME_BUDGET = 300

# 每两次核验请求至少间隔2秒
VERIFICATION_INTERVAL_SECONDS = 2

# 核验请求读取超时
VERIFICATION_READ_TIMEOUT = 20

# 连续请求失败达到3次时暂停核验
MAX_CONSECUTIVE_FAILURES = 3


# ==================================================
# 3. 获取待核验退榜商品
# ==================================================

def load_candidates(max_requests: int):

    if max_requests < 0:

        raise ValueError(
            "max_requests must be >= 0"
        )

    if max_requests == 0:

        return pd.DataFrame()

    manifest_files = list(
        Path(
            "data/ods/run_manifests"
        ).rglob("*.parquet")
    )

    if not manifest_files:

        logging.info(
            "No historical run manifests found"
        )

        return pd.DataFrame()

    deal_files = list(
        Path(
            "data/ods/deals"
        ).rglob("*.parquet")
    )

    if not deal_files:

        logging.info(
            "No historical deals found"
        )

        return pd.DataFrame()

    con = duckdb.connect()

    try:

        # 统一 SQL 中 CURRENT_DATE 的时区
        con.execute(
            "SET TimeZone = 'Asia/Shanghai'"
        )

        # ------------------------------------------
        # 3.1 加载历史核验记录
        # ------------------------------------------

        verification_files = list(
            Path(
                "data/ods/verifications"
            ).rglob("*.parquet")
        )

        if verification_files:

            verification_sql = f"""
                SELECT *
                FROM read_parquet(
                    '{VERIFICATION_GLOB}',
                    union_by_name = true
                )
            """

        else:

            verification_sql = """
                SELECT
                    CAST(NULL AS VARCHAR)
                        AS missing_event_id,

                    CAST(NULL AS TIMESTAMPTZ)
                        AS checked_at_utc,

                    CAST(NULL AS VARCHAR)
                        AS promotion_status

                WHERE FALSE
            """

        # ------------------------------------------
        # 3.2 识别有效批次和退榜事件
        # ------------------------------------------

        query = f"""

            WITH valid_runs AS (

                SELECT
                    snapshot_date,
                    run_id,
                    started_at_utc,

                    ROW_NUMBER() OVER (
                        ORDER BY started_at_utc, run_id
                    ) AS run_seq,

                    LEAD(snapshot_date) OVER (
                        ORDER BY started_at_utc, run_id
                    ) AS next_snapshot_date,

                    LEAD(run_id) OVER (
                        ORDER BY started_at_utc, run_id
                    ) AS next_run_id

                FROM read_parquet(
                    '{MANIFEST_GLOB}',
                    union_by_name = true
                )

                WHERE request_success

                  AND manifest_status = 'VALID'

                  AND query_on_sale

                  AND query_sort_by = 'DealRating'

                  AND pages_fetched
                      >= total_pages_reported + 1

                  AND total_pages_header_present

                  AND row_count > 0

                  AND stores_request_success

                  AND unknown_deal_store_count = 0

            ),

            raw AS (

                SELECT
                    CAST(run_id AS VARCHAR) AS run_id,

                    CAST(dealID AS VARCHAR) AS deal_id,

                    CAST(storeID AS VARCHAR) AS store_id,

                    CAST(gameID AS VARCHAR) AS game_id,

                    TRIM(
                        CAST(title AS VARCHAR)
                    ) AS game_title

                FROM read_parquet(
                    '{DEALS_GLOB}',
                    union_by_name = true
                )

            ),

            previous_objects AS (

                SELECT
                    r.run_id,
                    r.snapshot_date,
                    r.next_run_id,
                    r.next_snapshot_date,

                    d.store_id,
                    d.game_id,

                    MAX(d.deal_id) AS deal_id,

                    MAX(d.game_title) AS game_title

                FROM valid_runs r

                JOIN raw d
                    USING (run_id)

                WHERE r.next_run_id IS NOT NULL

                GROUP BY
                    r.run_id,
                    r.snapshot_date,
                    r.next_run_id,
                    r.next_snapshot_date,
                    d.store_id,
                    d.game_id

            ),

            missing_events AS (

                SELECT

                    md5(
                        CONCAT(
                            p.store_id,
                            ':',
                            p.game_id,
                            ':',
                            p.run_id,
                            ':',
                            p.next_run_id
                        )
                    ) AS missing_event_id,

                    md5(
                        CONCAT(
                            p.store_id,
                            ':',
                            p.game_id,
                            ':',
                            p.run_id,
                            ':',
                            p.next_run_id
                        )
                    ) AS task_id,

                    p.deal_id,

                    p.store_id,

                    p.game_id,

                    p.game_title,

                    p.snapshot_date AS last_listed_at,

                    p.next_snapshot_date
                        AS first_missing_at,

                    p.next_run_id
                        AS source_snapshot_run_id,

                    r2.run_seq AS missing_run_seq

                FROM previous_objects p

                JOIN valid_runs r2

                    ON r2.run_id = p.next_run_id

                WHERE NOT EXISTS (

                    SELECT 1

                    FROM raw current

                    WHERE current.run_id
                        = p.next_run_id

                      AND current.store_id
                        = p.store_id

                      AND current.game_id
                        = p.game_id

                )

                AND NOT EXISTS (

                    SELECT 1

                    FROM raw later

                    JOIN valid_runs lr

                        ON lr.run_id = later.run_id

                    WHERE lr.run_seq > r2.run_seq

                      AND later.store_id
                        = p.store_id

                      AND later.game_id
                        = p.game_id

                )

            ),

            attempts AS (

                SELECT
                    missing_event_id,

                    COUNT(*) AS attempt_count,

                    MAX(
                        CAST(
                            checked_at_utc AS TIMESTAMPTZ
                        )
                    ) AS last_checked_at,

                    COUNT(*) FILTER (

                        WHERE promotion_status IN (
                            'ACTIVE',
                            'NO_ACTIVE_DEAL'
                        )

                    ) AS classified_count

                FROM ({verification_sql})

                GROUP BY missing_event_id

            )

            SELECT

                m.*,

                COALESCE(
                    a.attempt_count,
                    0
                ) AS attempt_count,

                a.last_checked_at

            FROM missing_events m

            LEFT JOIN attempts a

                USING (missing_event_id)

            WHERE COALESCE(
                a.attempt_count, 0
            ) < 3

              AND COALESCE(
                  a.classified_count, 0
              ) = 0

              AND (

                  a.last_checked_at IS NULL

                  OR CAST(
                      a.last_checked_at AS DATE
                  ) < CURRENT_DATE

              )

            ORDER BY

                m.first_missing_at,

                attempt_count,

                m.store_id,

                m.game_id

            LIMIT {int(max_requests)}

        """

        candidates = con.execute(
            query
        ).fetchdf()

        logging.info(
            "Loaded %s verification candidates",
            len(candidates),
        )

        return candidates

    finally:

        con.close()


# ==================================================
# 4. 核验接口响应分类
# ==================================================

def classify_detail(payload: object):

    # ----------------------------------------------
    # 4.1 检查返回结构
    # ----------------------------------------------

    if (
        not isinstance(payload, dict)
        or not isinstance(
            payload.get("gameInfo"),
            dict,
        )
    ):

        return (
            "UNRESOLVED",
            None,
            None,
            "INVALID_RESPONSE",
        )

    info = payload["gameInfo"]

    # ----------------------------------------------
    # 4.2 解析价格
    # ----------------------------------------------

    try:

        sale_price = float(
            info["salePrice"]
        )

        normal_price = float(
            info["retailPrice"]
        )

    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ):

        return (
            "UNRESOLVED",
            None,
            None,
            "INVALID_RESPONSE",
        )

    # ----------------------------------------------
    # 4.3 价格有效性检查
    # ----------------------------------------------

    if (
        not math.isfinite(sale_price)

        or not math.isfinite(normal_price)

        or sale_price < 0

        or normal_price < 0
    ):

        return (
            "UNRESOLVED",
            None,
            None,
            "INVALID_PRICE",
        )

    # ----------------------------------------------
    # 4.4 仍然存在有效折扣
    # ----------------------------------------------

    if sale_price < normal_price:

        return (
            "ACTIVE",
            sale_price,
            normal_price,
            "CHEAPSHARK_DEAL_LOOKUP",
        )

    # ----------------------------------------------
    # 4.5 接口明确返回无促销
    # ----------------------------------------------

    if info.get("isOnSale") in (
        False,
        0,
        "0",
    ):

        return (
            "NO_ACTIVE_DEAL",
            sale_price,
            normal_price,
            "CHEAPSHARK_DEAL_LOOKUP",
        )

    # ----------------------------------------------
    # 4.6 无法确认促销是否结束
    # ----------------------------------------------

    return (
        "UNRESOLVED",
        sale_price,
        normal_price,
        "TERMINAL_SEMANTICS_UNCONFIRMED",
    )


# ==================================================
# 5. 空核验结果结构
# ==================================================

def empty_verification_frame():

    columns = [

        "snapshot_date",

        "run_id",

        "checked_at_utc",

        "task_id",

        "missing_event_id",

        "deal_id",

        "store_id",

        "game_id",

        "last_listed_at",

        "first_missing_at",

        "source_snapshot_run_id",

        "request_status",

        "promotion_status",

        "sale_price_usd",

        "normal_price_usd",

        "evidence_source",

    ]

    return pd.DataFrame({

        column: pd.Series(
            dtype="object"
        )

        for column in columns

    })


# ==================================================
# 6. 执行退榜商品核验
# ==================================================

def run_verification(
    max_requests: int | None = None,
    *,
    snapshot_date=None,
    batch_id=None,
):

    # ----------------------------------------------
    # 6.1 初始化请求预算
    # ----------------------------------------------

    if max_requests is None:

        max_requests = int(

            os.getenv(
                "MAX_VERIFICATION_REQUESTS",
                str(
                    DEFAULT_MAX_VERIFICATION_REQUESTS
                ),
            )

        )

    if max_requests < 0:

        raise ValueError(
            "MAX_VERIFICATION_REQUESTS must be >= 0"
        )

    time_budget = float(

        os.getenv(
            "VERIFICATION_TIME_BUDGET_SECONDS",
            str(
                DEFAULT_VERIFICATION_TIME_BUDGET
            ),
        )

    )

    if (
        not math.isfinite(time_budget)
        or time_budget <= 0
    ):

        raise ValueError(
            "Verification time budget must be positive"
        )

    now = datetime.now(timezone.utc)

    run_id = (
        batch_id
        or uuid.uuid4().hex
    )

    snapshot_date = (

        snapshot_date

        or now.astimezone(
            TIMEZONE
        ).date().isoformat()

    )

    # ----------------------------------------------
    # 6.2 获取待核验商品
    # ----------------------------------------------

    candidates = load_candidates(
        max_requests
    )

    rows = []

    verification_started = time.monotonic()

    consecutive_failures = 0

    http_attempts = 0

    classified_count = 0

    request_failed_count = 0

    stop_reason = "COMPLETED"

    logging.info(
        "Starting verification: "
        "snapshot_date=%s, run_id=%s, "
        "candidates=%s, max_requests=%s, "
        "time_budget=%.0fs",
        snapshot_date,
        run_id,
        len(candidates),
        max_requests,
        time_budget,
    )

    # ==============================================
    # 6.3 顺序核验退榜商品
    # ==============================================

    for candidate in candidates.to_dict("records"):

        elapsed = (
            time.monotonic()
            - verification_started
        )

        # ------------------------------------------
        # 检查核验时间预算
        # ------------------------------------------

        if elapsed >= time_budget:

            stop_reason = "TIME_BUDGET_EXHAUSTED"

            logging.warning(
                "Verification time budget exhausted. "
                "Remaining candidates deferred."
            )

            break

        # ------------------------------------------
        # 请求间隔控制
        # ------------------------------------------

        if http_attempts > 0:

            time.sleep(
                VERIFICATION_INTERVAL_SECONDS
            )

        # 等待后再次检查预算
        elapsed = (
            time.monotonic()
            - verification_started
        )

        if elapsed >= time_budget:

            stop_reason = "TIME_BUDGET_EXHAUSTED"

            break

        # ------------------------------------------
        # 初始化当前商品的核验状态
        # ------------------------------------------

        request_status = "SUCCESS"

        promotion_status = "UNRESOLVED"

        sale_price = None

        normal_price = None

        evidence_source = "REQUEST_FAILED"

        http_attempts += 1

        logging.info(
            "Checking candidate %s/%s, deal_id=%s",
            http_attempts,
            len(candidates),
            candidate["deal_id"],
        )

        # ------------------------------------------
        # 调用 CheapShark 详情接口
        # ------------------------------------------

        try:

            payload, _ = fetch_json(

                DETAIL_URL,

                params={
                    "id": unquote(
                        str(candidate["deal_id"])
                    )
                },

                max_retries=1,

                read_timeout=VERIFICATION_READ_TIMEOUT,

            )

            (
                promotion_status,
                sale_price,
                normal_price,
                evidence_source,
            ) = classify_detail(payload)

            consecutive_failures = 0

            if promotion_status in (
                "ACTIVE",
                "NO_ACTIVE_DEAL",
            ):

                classified_count += 1

        # ------------------------------------------
        # API 限流：立即停止本次核验
        # ------------------------------------------

        except RateLimitError as exc:

            stop_reason = "RATE_LIMITED"

            logging.warning(
                "Verification stopped due to API "
                "rate limit: %s. Remaining candidates "
                "will be retried in future runs.",
                exc,
            )

            # 未形成有效核验结果，不消耗该退榜事件
            # 的历史核验次数。
            break

        # ------------------------------------------
        # 普通请求异常
        # ------------------------------------------

        except Exception as exc:

            request_status = "REQUEST_FAILED"

            evidence_source = type(
                exc
            ).__name__

            request_failed_count += 1

            consecutive_failures += 1

            logging.warning(
                "Verification failed: deal_id=%s, "
                "error=%s, consecutive_failures=%s",
                candidate["deal_id"],
                evidence_source,
                consecutive_failures,
            )

        # ------------------------------------------
        # 保存实际核验结果
        # ------------------------------------------

        checked_at = datetime.now(
            timezone.utc
        )

        rows.append({

            "snapshot_date":
                snapshot_date,

            "run_id":
                run_id,

            "checked_at_utc":
                checked_at.isoformat(),

            "task_id":
                candidate["task_id"],

            "missing_event_id":
                candidate["missing_event_id"],

            "deal_id":
                candidate["deal_id"],

            "store_id":
                candidate["store_id"],

            "game_id":
                candidate["game_id"],

            "last_listed_at":
                candidate["last_listed_at"],

            "first_missing_at":
                candidate["first_missing_at"],

            "source_snapshot_run_id":
                candidate["source_snapshot_run_id"],

            "request_status":
                request_status,

            "promotion_status":
                promotion_status,

            "sale_price_usd":
                sale_price,

            "normal_price_usd":
                normal_price,

            "evidence_source":
                evidence_source,

        })

        # ------------------------------------------
        # 连续失败保护机制
        # ------------------------------------------

        if (
            consecutive_failures
            >= MAX_CONSECUTIVE_FAILURES
        ):

            stop_reason = "CONSECUTIVE_FAILURES"

            logging.warning(
                "Verification paused after %s "
                "consecutive request failures.",
                consecutive_failures,
            )

            break

    # ==============================================
    # 6.4 保存核验结果
    # ==============================================

    output_dir = (

        DATA_DIR

        / "verifications"

        / f"snapshot_date={snapshot_date}"

        / f"run_id={run_id}"

    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path = (

        output_dir

        / "verifications.parquet"

    )

    result_df = (

        pd.DataFrame(rows)

        if rows

        else empty_verification_frame()

    )

    result_df.to_parquet(

        output_path,

        index=False,

    )

    # ==============================================
    # 6.5 核验运行摘要
    # ==============================================

    elapsed = (

        time.monotonic()

        - verification_started

    )

    deferred_candidates = max(

        0,

        len(candidates) - len(rows),

    )

    logging.info(
        "Wrote %s verification facts to %s",
        len(rows),
        output_path,
    )

    logging.info(
        "Verification summary: "
        "selected_candidates=%s, "
        "http_attempts=%s, "
        "recorded_results=%s, "
        "classified=%s, "
        "request_failed=%s, "
        "selected_but_deferred=%s, "
        "stop_reason=%s, "
        "elapsed=%.2fs",
        len(candidates),
        http_attempts,
        len(rows),
        classified_count,
        request_failed_count,
        deferred_candidates,
        stop_reason,
        elapsed,
    )

    return output_path


# ==================================================
# 7. 程序入口
# ==================================================

if __name__ == "__main__":

    run_verification()
