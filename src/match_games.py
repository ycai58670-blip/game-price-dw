"""Conservative product matching and separate base-game references; no network."""
import argparse
import json
from collections import Counter
from pathlib import Path
from extract_rawg import DEFAULT_WORK, game_file, name_key, title_info, read_csv, write_csv, valid_date

DIRECT = {"VERIFIED_STEAM_ID", "VERIFIED_MANUAL"}
BASE = {"BASE_VERIFIED_MANUAL"}
PROBABLE = {"PROBABLE"}
BASE_CANDIDATES = {"BASE_CANDIDATE"}

def evidence(row, c):
    kind, base = title_info(row["game_title"])
    sid = row.get("steam_app_id", "")
    ids = c.get("steam_ids", [])
    a,b = valid_date(row.get("release_date")), valid_date(c.get("released"))
    return {
        "title_exact": bool(name_key(row["game_title"])) and name_key(row["game_title"]) == name_key(c.get("name")),
        "base_exact": kind == "EDITION" and base == name_key(c.get("name")),
        "date_close": bool(a and b and abs((a-b).days) <= 7),
        "date_conflict": bool(a and b and abs((a-b).days) > 7),
        "pc": any(p.casefold() == "pc" for p in c.get("platforms", [])),
        "steam_id_match": bool(sid and sid in ids),
        "steam_id_conflict": bool(sid and ids and sid not in ids),
    }

def classify(row, record, manual):
    if record is None:
        return "NOT_QUERIED", None, "No completed search", []
    if record["status"] != "SEARCHED":
        return record["status"], None, "No usable source title", []
    candidates = record["candidates"]
    evid = [(c, evidence(row, c)) for c in candidates]
    kind, _ = title_info(row["game_title"])
    conflict = any(str(row.get(k)) == "1" for k in ["title_conflict", "appid_conflict", "release_conflict"])
    if manual:
        action = manual["decision"].strip().upper()
        if action == "REJECT":
            return "REJECTED", None, "Manual rejection", evid
        if action:
            found = [(c,e) for c,e in evid if str(c["rawg_id"]) == manual["rawg_id"]]
            if len(found) != 1 or not manual["evidence"].strip():
                raise ValueError(f"Missing candidate/evidence for {row['game_id']}")
            c,e = found[0]
            if action == "ACCEPT_DIRECT":
                if e["base_exact"] and not e["title_exact"]:
                    raise ValueError("Base game cannot be accepted as an edition's direct rating")
                return "VERIFIED_MANUAL", c, manual["evidence"], evid
            if action == "ACCEPT_BASE" and kind == "EDITION":
                # Reviewer may verify aliases using independent evidence.
                return "BASE_VERIFIED_MANUAL", c, manual["evidence"], evid
            raise ValueError(f"Invalid decision for {row['game_id']}: {action}")
    verified = [c for c,e in evid if e["steam_id_match"] and e["title_exact"]]
    if (len(verified) == 1 and sum(e["steam_id_match"] for c,e in evid) == 1
            and not conflict and kind != "COMPLEX_PRODUCT"):
        return "VERIFIED_STEAM_ID", verified[0], "Exact Steam product link + normalized product name", evid
    exact = [c for c,e in evid if e["title_exact"]]
    probable = [c for c,e in evid if e["title_exact"] and e["date_close"]
                and e["pc"] and not e["steam_id_conflict"]]
    if len(probable) == 1 and len(exact) == 1 and not conflict and kind != "COMPLEX_PRODUCT":
        return "PROBABLE", probable[0], "Exact name + date within 7 days + PC, among returned candidates; unverified", evid
    base_exact = [(c,e) for c,e in evid if e["base_exact"]]
    if kind == "EDITION" and not conflict and not exact and len(base_exact) == 1:
        c,e = base_exact[0]
        if e["pc"]:
            # Edition launch date and Steam ID can differ from its base title.
            # Thus even exact base name is only a candidate, never a verified rating.
            return "BASE_CANDIDATE", c, "Edition suffix removed; unique exact base title + PC among returned candidates; manual review required", evid
    if not candidates:
        return "NO_CANDIDATE", None, "No candidates returned", evid
    reason = "Bundle/DLC/collection or other multi-content product; no automatic inheritance" if kind == "COMPLEX_PRODUCT" else "Insufficient or ambiguous matching evidence"
    return "REVIEW_REQUIRED", None, reason, evid

def run(work):
    rows = read_csv(work / "input_games.csv")
    manual_path = work / "review_decisions.csv"
    fields = ["game_id", "rawg_id", "decision", "evidence"]
    if not manual_path.exists():
        write_csv(manual_path, [], fields)
    decisions = {}
    for r in read_csv(manual_path):
        gid = r["game_id"]
        if not r["decision"].strip():
            continue
        if gid in decisions:
            raise ValueError(f"Duplicate review for {gid}")
        decisions[gid] = r
    if set(decisions) - {r["game_id"] for r in rows}:
        raise ValueError("Manual review contains unknown game IDs")
    matches, audit = [], []
    for r in rows:
        path = game_file(work, r["game_id"])
        rec = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        status, selected, reason, evid = classify(r, rec, decisions.get(r["game_id"]))
        kind, base = title_info(r["game_title"])
        for c,e in evid:
            audit.append({"game_id": r["game_id"], "game_title": r["game_title"],
                          "product_kind": kind, "base_title": base,
                          "source_steam_app_id": r["steam_app_id"],
                          "source_release_date": r["release_date"], "status": status,
                          "rawg_id": c["rawg_id"], "rawg_name": c["name"],
                          "rawg_release": c["released"], "rawg_rating": c["rating"],
                          "rawg_rating_count": c["ratings_count"],
                          "rawg_steam_ids": "|".join(c["steam_ids"]),
                          "rawg_url": c["source_url"],
                          "search_stages": "|".join(c.get("search_stages", [])), **e})
        m = {**r, "product_kind": kind, "base_title": base, "match_status": status, "match_reason": reason,
             "queried": int(rec is not None and rec.get("status") == "SEARCHED"),
             "rawg_fetched_at_utc": (rec or {}).get("fetched_at_utc", ""),
             "rawg_id": "", "rawg_name": "", "rawg_rating": "", "rawg_rating_count": "",
             "rawg_genres": "", "rawg_release_date": "", "rawg_url": "",
             "rating_scope": "", "direct_rating": "", "direct_rating_count": "",
             "base_reference_rating": "", "base_reference_count": ""}
        if selected:
            m.update(rawg_id=selected["rawg_id"], rawg_name=selected["name"],
                     rawg_rating=selected["rating"], rawg_rating_count=selected["ratings_count"],
                     rawg_genres="|".join(selected["genres"]), rawg_release_date=selected["released"],
                     rawg_url=selected["source_url"])
            if status in DIRECT:
                m.update(rating_scope="PRODUCT_VERIFIED", direct_rating=selected["rating"], direct_rating_count=selected["ratings_count"])
            elif status in BASE:
                m.update(rating_scope="BASE_REFERENCE_VERIFIED", base_reference_rating=selected["rating"], base_reference_count=selected["ratings_count"])
            else:
                m["rating_scope"] = "UNVERIFIED_CANDIDATE"
        matches.append(m)
    # Multiple direct source products to one RAWG ID must be reviewed.
    # Several recognized editions may legitimately refer to one base game.
    counts = Counter(m["rawg_id"] for m in matches if m["rawg_id"] and m["match_status"] in DIRECT | PROBABLE)
    for m in matches:
        if m["match_status"] in DIRECT | PROBABLE and counts[m["rawg_id"]] > 1:
            m.update(match_status="ID_COLLISION_REVIEW", match_reason="Same RAWG ID for distinct direct product IDs",
                     rating_scope="UNVERIFIED_CANDIDATE", direct_rating="", direct_rating_count="")
    write_csv(work / "matches.csv", matches, list(matches[0]))
    status_by_id = {m["game_id"]:m["match_status"] for m in matches}
    for item in audit:
        item["status"] = status_by_id[item["game_id"]]
    audit_fields = ["game_id","game_title","product_kind","base_title","source_steam_app_id","source_release_date","status",
                    "rawg_id","rawg_name","rawg_release","rawg_rating","rawg_rating_count",
                    "rawg_steam_ids","rawg_url","search_stages","title_exact","base_exact","date_close","date_conflict","pc",
                    "steam_id_match","steam_id_conflict"]
    write_csv(work / "candidate_audit.csv", audit, audit_fields)
    queue = [m for m in matches if m["match_status"] in {"BASE_CANDIDATE","PROBABLE","REVIEW_REQUIRED","ID_COLLISION_REVIEW"}]
    review_fields = ["game_id","game_title","product_kind","base_title","match_status","rawg_id","rawg_name","rawg_rating","rawg_rating_count","rawg_url","match_reason"]
    write_csv(work/"review_queue.csv", queue, review_fields)
    print(dict(Counter(m["match_status"] for m in matches)))

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--date", default="2026-12-21")
    p.add_argument("--work", default=DEFAULT_WORK)
    a = p.parse_args()
    run(Path(a.work)/a.date)
