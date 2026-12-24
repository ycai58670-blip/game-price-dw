"""Keep score provenance separate from the quote store. No network or rating changes."""
import argparse
import json
import logging
import math
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

def metacritic_url(value):
    """Accept only an upstream game URL/path; never derive a slug from a title."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("/game/"):
        value = "https://www.metacritic.com" + value
    try:
        p = urlsplit(value)
    except ValueError:
        return None
    if (p.scheme not in {"http", "https"} or
        p.netloc.lower() not in {"metacritic.com", "www.metacritic.com"} or
        p.query or p.fragment or
        not re.fullmatch(r"/game/[A-Za-z0-9][A-Za-z0-9_-]*/?", p.path)):
        return None
    return "https://www.metacritic.com" + p.path.rstrip("/") + "/"

def app_id(value):
    s = str(value or "").strip()
    return s if re.fullmatch(r"[1-9][0-9]*", s) else None

def score(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and 0 < n <= 100 else None
    except (TypeError, ValueError):
        return None

def load_ods_rows(day, run, ods=Path("data/ods")):
    day = str(day)
    run = str(run)

    if (
        date.fromisoformat(day).isoformat() != day
        or not re.fullmatch(r"[A-Za-z0-9_-]+", run)
    ):
        raise ValueError("Invalid snapshot_date/run_id")

    path = (
        Path(ods)
        / "deals"
        / f"snapshot_date={day}"
        / f"run_id={run}"
        / "deals.parquet"
    )

    if not path.is_file():
        logging.warning(
            "Current ODS partition not available; "
            "existing export can still show score sources"
        )
        return None

    import duckdb

    fields = [
        "dealID",
        "gameID",
        "metacriticScore",
        "metacriticLink",
        "steamAppID",
        "snapshot_date",
        "run_id",
    ]

    with duckdb.connect(":memory:") as con:

        cursor = con.execute(
            "SELECT * FROM read_parquet(?) LIMIT 0",
            [str(path)]
        )

        available_fields = {
            column[0] for column in cursor.description
        }

        if not set(fields).issubset(available_fields):
            logging.warning(
                "Current ODS lacks source-link fields; "
                "no guessed URLs"
            )
            return None

        columns = ", ".join(
            f'"{field}"' for field in fields
        )

        cursor = con.execute(
            f"SELECT {columns} FROM read_parquet(?)",
            [str(path)]
        )

        rows = [
            dict(zip(fields, row))
            for row in cursor.fetchall()
        ]

    if any(
        str(row["snapshot_date"]) != day
        or str(row["run_id"]) != run
        for row in rows
    ):
        raise ValueError(
            "ODS rows do not match requested snapshot and run"
        )

    return rows

def attach_sources(deals, raw_rows=None):
    appids = defaultdict(set)
    by_deal = defaultdict(set)
    for row in deals:
        sid = app_id(row.get("steam_app_id"))
        if sid:
            appids[str(row["game_id"])].add(sid)
    if raw_rows is not None:
        for row in raw_rows:
            gid = str(row["gameID"])
            sid = app_id(row.get("steamAppID"))
            if sid:
                appids[gid].add(sid)
            n, url = score(row.get("metacriticScore")), metacritic_url(row.get("metacriticLink"))
            if n is not None and url:
                by_deal[(gid, str(row["dealID"]), n)].add(url)
    for row in deals:
        gid = str(row["game_id"])
        ids = appids[gid]
        row["steam_source_url"] = (
            "https://store.steampowered.com/app/" + next(iter(ids)) + "/#app_reviews_hash"
            if len(ids) == 1 else None
        )
        n = score(row.get("metacritic_score"))
        if raw_rows is None:
            # Preserve an existing, valid exported URL if the original partition is unavailable.
            row["metacritic_source_url"] = metacritic_url(row.get("metacritic_source_url")) if n is not None else None
        else:
            links = by_deal[(gid, str(row["deal_id"]), n)]
            row["metacritic_source_url"] = next(iter(links)) if len(links) == 1 else None
    return deals

def enrich_sources(deals, day, run, ods=Path("data/ods")):
    return attach_sources(deals, load_ods_rows(day, run, ods))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--deals", type=Path, default=Path("web/public/data/deals.json"))
    p.add_argument("--ods", type=Path, default=Path("data/ods"))
    a = p.parse_args()
    data = json.loads(a.deals.read_text(encoding="utf-8-sig"))
    rows = enrich_sources(data["deals"], data["snapshot_date"], data["run_id"], a.ods)
    tmp = a.deals.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    tmp.replace(a.deals)
    print("Rating sources updated (no scores changed):",
          "Steam links=", sum(bool(r["steam_source_url"]) for r in rows),
          "Metacritic links=", sum(bool(r["metacritic_source_url"]) for r in rows))

if __name__ == "__main__":
    main()
