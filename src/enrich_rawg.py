"""Optional RAWG product metadata. Never writes the price warehouse or recommendation scores."""
import argparse
import csv
import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from extract_rawg import atomic_json, name_key, title_info, steam_id_from_url, write_csv, valid_steam, valid_meta

def now():
    return datetime.now(timezone.utc)

def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)

def positive_id(value):
    v = str(value or "")
    return v if v.isdigit() and int(v) > 0 else ""

def safe_url(value, hosts):
    try:
        p = urlparse(value or "")
        return value if p.scheme == "https" and p.hostname in hosts and not p.username and not p.password else None
    except (ValueError, TypeError):
        return None

def valid_rating(value, count):
    try:
        v, n = float(value), int(count)
        return (v, n) if math.isfinite(v) and 0 < v <= 5 and n > 0 else (None, 0)
    except (ValueError, TypeError, OverflowError):
        return None, 0

def cohort(deals):
    groups = {}
    for row in deals["deals"]:
        gid = positive_id(row.get("game_id"))
        if gid:
            groups.setdefault(gid, []).append(row)
    output = {}
    for gid, rows in groups.items():
        names = {name_key(r.get("name")) for r in rows}
        appids = {positive_id(r.get("steam_app_id")) for r in rows} - {""}
        if len(names) != 1 or not next(iter(names)) or len(appids) > 1:
            continue
        output[gid] = {"name": rows[0]["name"], "name_key": next(iter(names)),
                       "steam_app_id": next(iter(appids), ""),
                       "product_kind": title_info(rows[0]["name"])[0]}
    return output

def identity(row):
    return {k: row[k] for k in ("name_key", "steam_app_id")}

class ApiStop(Exception):
    pass

class Api:
    def __init__(self, key, max_requests, interval):
        import requests
        self.requests = requests
        self.session = requests.Session()
        self.key = key
        self.max_requests = max_requests
        self.interval = interval
        self.used = 0
        self.last = 0.0

    def get(self, endpoint, **params):
        if self.used >= self.max_requests:
            raise ApiStop("request budget reached")
        time.sleep(max(0, self.interval - (time.monotonic() - self.last)))
        self.used += 1
        self.last = time.monotonic()
        try:
            r = self.session.get("https://api.rawg.io/api/" + endpoint,
                                 params={**params, "key": self.key}, timeout=20)
        except self.requests.RequestException:
            raise ApiStop("network error; stop this refresh") from None
        if r.status_code == 429:
            raise ApiStop("RAWG rate limit; stop this refresh, wait before retrying")
        if r.status_code != 200:
            raise ApiStop(f"RAWG HTTP {r.status_code}; stop this refresh")
        try:
            data = r.json()
        except ValueError:
            raise ApiStop("invalid RAWG JSON") from None
        if not isinstance(data, dict):
            raise ApiStop("unexpected RAWG response")
        return data

def results(data):
    rows = data.get("results")
    if not isinstance(rows, list):
        raise ApiStop("unexpected RAWG results")
    return rows

def public_metadata(data):
    rid = positive_id(data.get("id"))
    slug = str(data.get("slug") or "")
    if not rid or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", slug):
        raise ApiStop("missing RAWG identity")
    rating, count = valid_rating(data.get("rating"), data.get("ratings_count"))
    def names(key):
        return [str(x["name"]) for x in data.get(key) or [] if isinstance(x, dict) and x.get("name")]
    return {
        "rawg_id": rid, "rawg_name": str(data.get("name") or ""),
        "rating": rating, "rating_count": count,
        "genres": names("genres"), "publishers": names("publishers"),
        "released": data.get("released"),
        "image": safe_url(data.get("background_image"), {"media.rawg.io"}),
        "source_url": "https://rawg.io/games/" + slug,
    }

def lookup_verified(api, row):
    # No suffix stripping for direct product matches. No auto matching without App ID.
    if not row["steam_app_id"] or row["product_kind"] == "COMPLEX_PRODUCT":
        return None
    found = results(api.get("games", search=row["name"], search_precise="true", page_size=10))
    exact = {positive_id(c.get("id")): c for c in found
             if positive_id(c.get("id")) and name_key(c.get("name")) == row["name_key"]}
    verified = []
    for rid, candidate in exact.items():
        if not any(p.get("platform", {}).get("name") == "PC" for p in candidate.get("platforms") or []):
            continue
        links = results(api.get(f"games/{rid}/stores", page_size=40))
        ids = {steam_id_from_url(link.get("url")) for link in links}
        if row["steam_app_id"] in ids:
            verified.append(rid)
    if len(verified) != 1:
        return None
    details = api.get("games/" + verified[0])
    if positive_id(details.get("id")) != verified[0] or name_key(details.get("name")) != row["name_key"]:
        return None
    return public_metadata(details)

def load_cache(path):
    if not path.exists():
        return {"schema": 1, "games": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1 or not isinstance(data.get("games"), dict):
        raise ValueError("Invalid RAWG cache; do not overwrite")
    return data

def load_reviews(path):
    # This is a deliberate human verification shortcut, not an automatic v2 import.
    if not path:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        gid = positive_id(r["game_id"])
        if not gid or gid in out or not positive_id(r["rawg_id"]) or not r["evidence"].strip():
            raise ValueError("Invalid or duplicate reviewed mapping")
        if r["scope"] not in {"PRODUCT", "BASE_REFERENCE"} or not r["source_title"].strip() or not r["rawg_title"].strip():
            raise ValueError("Invalid reviewed title or scope")
        out[gid] = r
    return out

def refresh(api, current, cache, cache_path, limit, ttl, reviews):
    entries = cache["games"]
    def due(gid, row):
        old = entries.get(gid, {})
        manual = reviews.get(gid)
        if manual and name_key(manual["source_title"]) != row["name_key"]:
            return False
        if manual and manual["scope"] == "BASE_REFERENCE" and row["product_kind"] != "EDITION":
            return False
        if not manual and old.get("review"):
            return False
        if not manual and (not row["steam_app_id"] or row["product_kind"] == "COMPLEX_PRODUCT"):
            return False
        if old.get("identity") != identity(row):
            return True
        signature = manual if manual else None
        if old.get("review") != signature:
            return True
        try:
            return now() - parse_time(old["checked_at"]) >= timedelta(days=ttl)
        except (KeyError, ValueError, TypeError):
            return True

    eligible = [(gid, row) for gid, row in current.items() if due(gid, row)]
    eligible.sort(key=lambda x: (x[0] not in reviews, x[0] in entries,
                                 entries.get(x[0], {}).get("checked_at", ""), int(x[0])))
    finished = 0
    for gid, row in eligible[:limit]:
        manual = reviews.get(gid)
        scope = "PRODUCT"
        try:
            if manual:
                scope = manual["scope"]
                details = api.get("games/" + manual["rawg_id"])
                if positive_id(details.get("id")) != manual["rawg_id"] or name_key(details.get("name")) != name_key(manual["rawg_title"]):
                    raise ApiStop("reviewed RAWG identity changed; check review file")
                if scope == "PRODUCT" and row["product_kind"] == "EDITION" and name_key(details.get("name")) == title_info(row["name"])[1]:
                    raise ApiStop("base title cannot be published as direct edition rating")
                data = public_metadata(details)
                method = "MANUAL_REVIEW"
            else:
                data = lookup_verified(api, row)
                method = "STEAM_ID_AND_TITLE"
        except ApiStop as e:
            print("RAWG refresh stopped:", e)
            break
        if data:
            data.update(scope=scope, match_method=method, observed_at=now().isoformat())
        entries[gid] = {"identity": identity(row), "checked_at": now().isoformat(),
                        "review": manual, "rawg": data}
        atomic_json(cache_path, cache)
        finished += 1
    print(f"RAWG completed products={finished}, HTTP calls={api.used}, eligible={len(eligible)}")

def export_sidecar(deals, current, cache, output):
    games = {}
    for gid, row in current.items():
        entry = cache["games"].get(gid, {})
        data = entry.get("rawg")
        if not data or entry.get("identity") != identity(row):
            continue
        # Age is explicitly displayed; avoid publishing very old records.
        try:
            age = now() - parse_time(data["observed_at"])
        except (TypeError, ValueError, KeyError):
            continue
        if age > timedelta(days=90) or age < timedelta(hours=-1):
            continue
        games[gid] = data
    # Two verified direct products sharing an ID may be store aliases, but don't silently assume so.
    from collections import Counter
    counts = Counter(d["rawg_id"] for d in games.values() if d["scope"] == "PRODUCT")
    games = {gid:d for gid,d in games.items() if d["scope"] != "PRODUCT" or counts[d["rawg_id"]] == 1}
    atomic_json(output, {"schema": 1, "snapshot_date": deals["snapshot_date"],
                         "run_id": deals["run_id"], "games": games})
    print(f"RAWG public records={len(games)} / products={len(current)}")
    return games

def export_analysis(deals, current, cache, games, path):
    groups = {}
    for r in deals["deals"]:
        gid = positive_id(r.get("game_id"))
        if gid:
            groups.setdefault(gid, []).append(r)
    rows = []
    for gid, source in groups.items():
        d = games.get(gid, {})
        c = current.get(gid)
        old = cache["games"].get(gid, {})
        steam = [r for r in source if valid_steam(r.get("steam_rating_pct"), r.get("rating_count"))]
        steam.sort(key=lambda r: (-int(r["rating_count"]), str(r.get("deal_id", ""))))
        score = steam[0] if steam else {}
        metas = [float(r["metacritic_score"]) for r in source if valid_meta(r.get("metacritic_score"))]
        status = ("AMBIGUOUS_SOURCE" if not c else d.get("scope") or
                  ("CHECKED_NOT_PUBLISHED" if old.get("identity") == identity(c) else "NOT_QUERIED"))
        rows.append({"snapshot_date":deals["snapshot_date"], "run_id":deals["run_id"],
                     "game_id":gid, "game_title":source[0]["name"],
                     "product_kind":title_info(source[0]["name"])[0],
                     "steam_app_id":c["steam_app_id"] if c else "",
                     "steam_rating_pct":score.get("steam_rating_pct"), "steam_rating_count":score.get("rating_count"),
                     "metacritic_score":max(metas) if metas else None,
                     "rawg_status":status,"rawg_id":d.get("rawg_id"),"rawg_name":d.get("rawg_name"),
                     "rawg_rating":d.get("rating"),"rawg_rating_count":d.get("rating_count"),
                     "rawg_observed_at":d.get("observed_at"),
                     "rawg_match_method":d.get("match_method"),
                     "genres":"|".join(d.get("genres",[])), "publishers":"|".join(d.get("publishers",[])),
                     "rawg_release_date":d.get("released"),"rawg_url":d.get("source_url")})
    if rows:
        write_csv(path, rows, list(rows[0]))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--deals", type=Path, default=Path("web/public/data/deals.json"))
    p.add_argument("--cache", type=Path, default=Path("data/rawg/catalog.json"))
    p.add_argument("--output", type=Path, default=Path("web/public/data/rawg.json"))
    p.add_argument("--analysis-output", type=Path, default=Path("data/ads_export/ads_rawg_metadata_coverage.csv"))
    p.add_argument("--reviewed", type=Path, help="Optional manually confirmed mapping CSV")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--max-requests", type=int, default=80)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--ttl-days", type=int, default=30)
    p.add_argument("--refresh", action="store_true")
    args = p.parse_args()
    if args.limit < 0 or args.max_requests < 1 or args.interval < 1 or not 1 <= args.ttl_days <= 90:
        p.error("invalid request/refresh settings")
    deals = json.loads(args.deals.read_text(encoding="utf-8"))
    current = cohort(deals)
    cache = load_cache(args.cache)
    if args.refresh and args.limit:
        key = os.environ.get("RAWG_API_KEY")
        if not key:
            p.error("Set RAWG_API_KEY first")
        refresh(Api(key, args.max_requests, args.interval), current, cache, args.cache,
                args.limit, args.ttl_days, load_reviews(args.reviewed))
    games = export_sidecar(deals, current, cache, args.output)
    export_analysis(deals, current, cache, games, args.analysis_output)

if __name__ == "__main__":
    main()
