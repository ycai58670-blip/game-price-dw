"""Offline RAWG experiment. Run from the project root; never changes the warehouse."""
import argparse
import csv
import hashlib
import json
import os
import re
import time
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

BASE = "https://api.rawg.io/api"
DEFAULT_WORK = "data/tmp/rawg_experiment_v2"

def norm(s):
    # Normalize punctuation only; keep all version words and numerals.
    s = unicodedata.normalize("NFKC", str(s or "")).casefold()
    s = re.sub(r"[’‘'ʼ]", "", s)
    return " ".join(re.findall(r"[^\W_]+", s, flags=re.UNICODE))

# Conservative, suffix-only rules. Never strip remake/remaster/sequel terms.
EDITION = re.compile(r" (?:super deluxe|digital deluxe|deluxe|gold|ultimate|standard|collectors|collector|game of the year|goty|complete|premium|legends|the princes|fighterz) edition$")
BUNDLE = re.compile(r"\b(?:bundle|franchise pack|collection|trilogy|anthology|double pack|duology)\b")
ADDON = re.compile(r"\b(?:dlc|season pass|expansion pass|soundtrack|upgrade pack|add on)\b")

def title_info(title):
    key = norm(title)
    # Explicit storefront qualifier is not an edition or a game.
    key = re.sub(r" (?:epic|epic games store|steam|gog)$", "", key) if re.search(r"\((?:epic|epic games store|steam|gog)\)\s*$", str(title), re.I) else key
    if BUNDLE.search(key) or ADDON.search(key):
        return "COMPLEX_PRODUCT", key
    base = EDITION.sub("", key).strip()
    # An explicitly identified edition may point to a single base game.
    if base and base != key:
        return "EDITION", base
    return "STANDARD_OR_UNKNOWN", key

def name_key(title):
    return norm(re.sub(r"\s*\((?:epic|epic games store|steam|gog)\)\s*$", "", str(title or ""), flags=re.I))

def valid_steam(score, count):
    try:
        return 0 <= float(score) <= 100 and int(count) > 0
    except (ValueError, TypeError):
        return False

def valid_meta(score):
    try:
        return 0 < float(score) <= 100
    except (TypeError, ValueError):
        return False

def valid_date(v):
    try:
        d = date.fromisoformat(str(v)[:10])
        return d if d.year > 1970 else None
    except ValueError:
        return None

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    tmp.replace(path)

def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def game_file(work, game_id):
    key = hashlib.sha256(str(game_id).encode()).hexdigest()
    return work / "games" / (key + ".json")

def build_input(db, day):
    import duckdb
    con = duckdb.connect(str(db), read_only=True)
    try:
        manifest = con.execute("""
            SELECT run_id FROM dwd_run_manifest
            WHERE snapshot_date = CAST(? AS DATE)
              AND manifest_status = 'VALID' AND request_success
              AND query_on_sale AND query_sort_by = 'DealRating'
              AND total_pages_header_present
              AND pages_fetched >= total_pages_reported + 1
              AND row_count > 0 AND stores_request_success
              AND unknown_deal_store_count = 0
            ORDER BY started_at_utc DESC, run_id DESC LIMIT 1
        """, [day]).fetchone()
        if not manifest:
            raise RuntimeError(f"No valid manifest for {day}. Do not substitute another date.")
        run_id = manifest[0]
        cursor = con.execute("""
            SELECT game_id, game_title, steam_app_id, release_date,
                   steam_rating_pct, steam_rating_count, metacritic_score,
                   sale_price_usd, store_id, deal_id
            FROM dwd_deal_daily_snapshot
            WHERE snapshot_date = CAST(? AS DATE) AND run_id = ?
              AND game_id IS NOT NULL
            ORDER BY game_id, store_id, deal_id
        """, [day, run_id])
        columns = [c[0] for c in cursor.description]
        source = [dict(zip(columns, row)) for row in cursor.fetchall()]
    finally:
        con.close()
    groups = {}
    for r in source:
        groups.setdefault(str(r["game_id"]), []).append(r)
    rows = []
    day_date = date.fromisoformat(day)
    for gid, deals in groups.items():
        names = sorted({str(d["game_title"]).strip() for d in deals if d["game_title"]})
        appids = sorted({str(d["steam_app_id"]).strip() for d in deals
                         if str(d["steam_app_id"]).strip().isdigit()
                         and int(d["steam_app_id"]) > 0})
        dates = sorted({str(dd) for d in deals if (dd := valid_date(d["release_date"])) and dd <= day_date})
        steam = [d for d in deals if valid_steam(d["steam_rating_pct"], d["steam_rating_count"])]
        steam.sort(key=lambda d: (-int(d["steam_rating_count"]), -int(d["steam_rating_pct"]),
                                 str(d["store_id"]), str(d["deal_id"])))
        meta = [int(d["metacritic_score"]) for d in deals if valid_meta(d["metacritic_score"])]
        paid = any(d["sale_price_usd"] is not None and d["sale_price_usd"] > 0 for d in deals)
        rows.append({
            "snapshot_date": day, "run_id": str(run_id), "game_id": gid,
            "game_title": names[0] if names else "",
            "title_conflict": int(len({norm(n) for n in names}) > 1),
            "steam_app_id": appids[0] if len(appids) == 1 else "",
            "appid_conflict": int(len(appids) > 1),
            "release_date": dates[0] if len(dates) == 1 else "",
            "release_conflict": int(len(dates) > 1),
            "steam_rating_pct": steam[0]["steam_rating_pct"] if steam else "",
            "steam_rating_count": steam[0]["steam_rating_count"] if steam else "",
            "metacritic_score": max(meta) if meta else "",
            "metacritic_conflict": int(len(set(meta)) > 1),
            "paid_quote_present": int(paid),
        })
    if not rows:
        raise RuntimeError("No games in selected manifest")
    # Prioritize the double-missing group, then Steam-only missing, then remaining games.
    rows.sort(key=lambda r: (
        valid_steam(r["steam_rating_pct"], r["steam_rating_count"]),
        valid_meta(r["metacritic_score"]), r["game_id"]))
    return rows

class RawgClient:
    def __init__(self, work, key, max_requests, interval):
        import requests
        self.requests = requests
        self.session = requests.Session()
        self.key = key
        self.cache = work / "http_cache"
        self.max_requests = max_requests
        self.interval = interval
        self.requests_used = 0
        self.last = 0.0

    def get(self, endpoint, params, list_result=True):
        cache_key = hashlib.sha256(json.dumps([endpoint, params], sort_keys=True).encode()).hexdigest()
        path = self.cache / (cache_key + ".json")
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if self.requests_used >= self.max_requests:
            raise RuntimeError("Request budget reached. Run again to resume.")
        time.sleep(max(0, self.interval - (time.monotonic() - self.last)))
        self.requests_used += 1
        self.last = time.monotonic()
        try:
            r = self.session.get(f"{BASE}/{endpoint}", params={**params, "key": self.key},
                                 timeout=30)
        except self.requests.RequestException:
            raise RuntimeError("Network error. Cached successes retained; run again later.") from None
        if r.status_code == 429:
            wait = r.headers.get("Retry-After", "not provided")
            raise RuntimeError(f"RAWG 429: stop now; Retry-After={wait}. Do not immediately rerun.")
        if r.status_code != 200:
            raise RuntimeError(f"RAWG HTTP {r.status_code}; cached successes retained.")
        try:
            payload = r.json()
            # Do not retain next/previous URLs (they may contain the API key).
            if list_result:
                results = payload["results"]
                if not isinstance(results, list):
                    raise ValueError("results is not a list")
                safe = {"results": results, "has_more": bool(payload.get("next"))}
            else:
                safe = payload
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("Unexpected RAWG response; not cached.") from None
        atomic_json(path, safe)
        return safe

def steam_id_from_url(url):
    try:
        u = urlparse(url)
        if u.hostname not in {"store.steampowered.com", "www.store.steampowered.com"}:
            return None
        m = re.match(r"^/app/(\d+)(?:/|$)", u.path)
        return m.group(1) if m else None
    except (TypeError, ValueError):
        return None

def candidate_data(c, store_info):
    slug = c.get("slug") or ""
    return {
        "rawg_id": str(c["id"]), "name": c.get("name"), "released": c.get("released"),
        "rating": c.get("rating"), "ratings_count": c.get("ratings_count"),
        "metacritic": c.get("metacritic"),
        "platforms": [p.get("platform", {}).get("name", "") for p in c.get("platforms") or []],
        "genres": [g.get("name", "") for g in c.get("genres") or []],
        "image_url": c.get("background_image"),
        "source_url": f"https://rawg.io/games/{slug}" if slug else "",
        "steam_ids": sorted({sid for item in (store_info or {}).get("results", [])
                             if (sid := steam_id_from_url(item.get("url")))}),
        "store_links_checked": store_info is not None,
        "store_links_truncated": bool((store_info or {}).get("has_more")),
    }

def collect_one(client, row):
    name = row["game_title"]
    kind, base = title_info(name)
    if not name.strip():
        return {"status": "NO_TITLE", "candidates": [], "product_kind": kind, "base_title": base}
    # Exact product first; recognized edition gets a second, base-only search.
    queries = [("product", name)]
    if kind == "EDITION":
        queries.append(("base", base))
    else:
        normalized = name_key(name)
        if normalized and normalized != name.casefold():
            queries.append(("normalized_product", normalized))
    found, truncated = {}, False
    for stage, query in queries:
        result = client.get("games", {"search": query, "search_precise": "true", "page_size": 5})
        truncated = truncated or result["has_more"]
        for c in result["results"]:
            entry = found.setdefault(str(c["id"]), [c, []])
            entry[1].append(stage)
    candidates = []
    for c, stages in found.values():
        info = None
        ck = name_key(c.get("name"))
        # Store link lookup only for plausible exact names, not unrelated candidates.
        if row["steam_app_id"] and ck in {name_key(name), base}:
            info = client.get(f"games/{c['id']}/stores", {"page_size": 40})
        item = candidate_data(c, info)
        item["search_stages"] = stages
        candidates.append(item)
    return {"status": "SEARCHED", "product_kind": kind, "base_title": base,
            "queries": queries, "search_truncated": truncated,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "candidates": candidates}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/game_price_dw.duckdb")
    ap.add_argument("--date", default="2026-12-21")
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--input", help="Reuse a frozen v1 input_games.csv (not its candidates)")
    ap.add_argument("--limit", type=int, default=30, help="New games per invocation; 0 means all")
    ap.add_argument("--max-requests", type=int, default=1000)
    ap.add_argument("--interval", type=float, default=1.0)
    args = ap.parse_args()
    if args.limit < 0 or args.max_requests < 1 or args.interval < 0.5:
        ap.error("limit >=0, max-requests >=1, interval >=0.5 required")
    key = os.environ.get("RAWG_API_KEY")
    if not key:
        ap.error("Set RAWG_API_KEY first (never put it in code)")
    work = Path(args.work) / args.date
    path = work / "input_games.csv"
    if not path.exists():
        if args.input:
            rows = read_csv(Path(args.input))
        else:
            rows = build_input(Path(args.db), args.date)
        if not rows or {r["snapshot_date"] for r in rows} != {args.date} or len({r["run_id"] for r in rows}) != 1 or len({r["game_id"] for r in rows}) != len(rows):
            raise RuntimeError("Invalid frozen input cohort, date or duplicate game IDs")
        write_csv(path, rows, list(rows[0]))
    rows = read_csv(path)
    print(f"Frozen input: {len(rows)} unique games | {args.date} | run_id={rows[0]['run_id']}")
    client = RawgClient(work, key, args.max_requests, args.interval)
    completed = 0
    try:
        for row in rows:
            path = game_file(work, row["game_id"])
            if path.exists():
                continue
            if args.limit and completed >= args.limit:
                break
            result = collect_one(client, row)
            atomic_json(path, result)
            completed += 1
            print(f"[{completed}] {row['game_id']} {row['game_title']} | "
                  f"{len(result['candidates'])} candidates | API calls={client.requests_used}")
    except RuntimeError as exc:
        print(str(exc))
        return 1
    finally:
        print(f"New completed games={completed}; HTTP calls attempted={client.requests_used}")
        print(f"Cached experiment directory: {work}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
