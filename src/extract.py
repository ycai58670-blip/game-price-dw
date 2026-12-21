import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

HEADERS = {
    "User-Agent": "GamePriceDW-Portfolio/1.0 (contact:ycai58670@gmail.com)"
}
DATA_DIR = Path("data/ods")


def fetch_json(url: str, params: dict | None = None, max_retries: int = 3):
    """带 429 Retry-After 处理与退避重试的通用 GET 请求"""
    for attempt in range(1, max_retries + 1):
        resp = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            return resp.json(), resp.headers
        if resp.status_code == 429:
            wait_sec = int(resp.headers.get("Retry-After", 10 * attempt))
            logging.warning(f"触发限流 429，等待 {wait_sec} 秒后重试 ({attempt}/{max_retries})...")
            time.sleep(wait_sec)
            continue
        resp.raise_for_status()
    raise RuntimeError(f"请求多次失败: {url}")


def save_parquet(df: pd.DataFrame, table_name: str, dt: str):
    """按日期分区写入 Parquet，天然支持重跑覆盖（幂等性）"""
    out_dir = DATA_DIR / table_name / f"dt={dt}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{table_name}.parquet"
    df.to_parquet(out_path, index=False)
    logging.info(f"写入完成: {out_path} ({len(df)} 行)")


def run_extract(max_pages: int = 5):
    now_utc = datetime.now(timezone.utc)
    dt = now_utc.strftime("%Y-%m-%d")

    # 1. 拉取商店维表
    stores_data, _ = fetch_json("https://www.cheapshark.com/api/1.0/stores")
    df_stores = pd.DataFrame(stores_data)
    df_stores["ingested_at_utc"] = now_utc.isoformat()
    save_parquet(df_stores, "stores", dt)

    # 2. 分页拉取促销明细（开发期先限定 max_pages=5，稳定后再按需调大）
    all_deals = []
    for page in range(max_pages):
        params = {"pageSize": 60, "pageNumber": page, "onSale": 1, "sortBy": "DealRating"}
        deals_data, headers = fetch_json("https://www.cheapshark.com/api/1.0/deals", params=params)
        if not deals_data:
            break
        all_deals.extend(deals_data)
        total_pages = int(headers.get("X-Total-Page-Count", 0))
        logging.info(f"已拉取第 {page + 1}/{min(max_pages, total_pages + 1)} 页，累计 {len(all_deals)} 条")
        if page >= total_pages:
            break
        time.sleep(1.5)  # 礼貌限速

    df_deals = pd.DataFrame(all_deals)
    df_deals["snapshot_date"] = dt
    df_deals["ingested_at_utc"] = now_utc.isoformat()
    save_parquet(df_deals, "deals", dt)

    # 3. 拉取当日汇率（USD -> CNY / EUR / GBP）
    fx_data, _ = fetch_json(
        "https://api.frankfurter.dev/v2/rates",
        params={"base": "USD", "quotes": "CNY,EUR,GBP"},
    )
    df_fx = pd.DataFrame(fx_data)
    df_fx["ingested_at_utc"] = now_utc.isoformat()
    save_parquet(df_fx, "fx_rates", dt)


if __name__ == "__main__":
    run_extract(max_pages=25)