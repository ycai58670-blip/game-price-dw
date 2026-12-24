"""Coverage + agreement, using one frozen source game per row. No network."""
import argparse
import math
from collections import Counter
from pathlib import Path
from extract_rawg import DEFAULT_WORK, atomic_json, read_csv, valid_steam, valid_meta, write_csv

def pct(n,d):
    return round(100*n/d, 4) if d else None

def steam(r):
    return valid_steam(r["steam_rating_pct"], r["steam_rating_count"])

def meta(r):
    return valid_meta(r["metacritic_score"])

DIRECT = {"VERIFIED_STEAM_ID", "VERIFIED_MANUAL"}
SCOPES = {
    "verified_product_only": DIRECT,
    "verified_plus_probable_product": DIRECT | {"PROBABLE"},
    "verified_product_plus_verified_base_reference": DIRECT | {"BASE_VERIFIED_MANUAL"},
    "exploratory_product_and_base_candidates": DIRECT | {"PROBABLE", "BASE_VERIFIED_MANUAL", "BASE_CANDIDATE"},
}

def rawg(r, scope, min_count=1):
    accepted = SCOPES[scope]
    if r["match_status"] not in accepted:
        return False
    try:
        return 0 < float(r["rawg_rating"]) <= 5 and int(r["rawg_rating_count"]) >= min_count
    except (ValueError, TypeError):
        return False

def pearson(xs, ys):
    if len(xs) < 2:
        return None
    mx, my = sum(xs)/len(xs), sum(ys)/len(ys)
    x, y = [v-mx for v in xs], [v-my for v in ys]
    den = math.sqrt(sum(v*v for v in x)*sum(v*v for v in y))
    return round(sum(a*b for a,b in zip(x,y))/den, 6) if den else None

def ranks(values):
    result = [0.0]*len(values)
    ordered = sorted(range(len(values)), key=values.__getitem__)
    i = 0
    while i < len(ordered):
        j = i+1
        while j < len(ordered) and values[ordered[j]] == values[ordered[i]]:
            j += 1
        for k in ordered[i:j]:
            result[k] = (i+1+j)/2
        i = j
    return result

def summarize(rows, scope, min_count=1):
    groups = {"all": rows, "steam_missing": [r for r in rows if not steam(r)],
              "both_missing": [r for r in rows if not steam(r) and not meta(r)],
              "steam_valid": [r for r in rows if steam(r)]}
    out = []
    accepted = SCOPES[scope]
    for group, rr in groups.items():
        n = len(rr)
        searched = sum(r["queried"] == "1" for r in rr)
        matched = sum(r["match_status"] in accepted for r in rr)
        rated = sum(rawg(r, scope, min_count) for r in rr)
        base_rated = [r for r in rr if r["match_status"] in {"BASE_CANDIDATE", "BASE_VERIFIED_MANUAL"} and rawg(r, scope, min_count)]
        old_union = sum(steam(r) or meta(r) for r in rr)
        new_union = sum(steam(r) or meta(r) or rawg(r, scope, min_count) for r in rr)
        out.append(dict(scope=scope, min_rawg_rating_count=min_count, group=group,
                        total_games=n, searched_games=searched, not_searched=n-searched,
                        accepted_matches=matched, rawg_valid_games=rated,
                        direct_or_candidate_product_rated=rated-len(base_rated),
                        base_reference_product_rows=len(base_rated),
                        distinct_rawg_base_ids=len({r["rawg_id"] for r in base_rated}),
                        steam_player_new_count=sum(not steam(r) and rawg(r, scope, min_count) for r in rr),
                        steam_player_union_pct=pct(sum(steam(r) or rawg(r, scope, min_count) for r in rr),n),
                        search_completion_pct=pct(searched,n),
                        match_rate_all_pct=pct(matched,n),
                        match_rate_searched_pct=pct(matched,searched),
                        rawg_coverage_or_recovery_pct=pct(rated,n),
                        rawg_coverage_searched_pct=pct(rated,searched),
                        steam_coverage_pct=pct(sum(steam(r) for r in rr),n),
                        metacritic_coverage_pct=pct(sum(meta(r) for r in rr),n),
                        old_union_count=old_union, new_union_count=new_union,
                        old_union_pct=pct(old_union,n), new_union_pct=pct(new_union,n),
                        increment_pp=pct(new_union-old_union,n)))
    # Only compare direct products; never compare edition Steam rating to RAWG base rating.
    paired = [r for r in rows if steam(r) and r["match_status"] in DIRECT | {"PROBABLE"}
              and rawg(r, scope, min_count)]
    paired = list({r["rawg_id"]:r for r in paired}.values())
    x = [float(r["steam_rating_pct"]) for r in paired]
    y = [float(r["rawg_rating"]) for r in paired]
    corr = {"scope": scope, "min_rawg_rating_count": min_count, "n_pairs": len(paired),
            "pearson": pearson(x,y), "spearman": pearson(ranks(x), ranks(y))}
    return out, corr

def run(work):
    rows = read_csv(work/"matches.csv")
    if len({r["game_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate game IDs: abort")
    if not rows:
        raise ValueError("No games")
    source = read_csv(work/"input_games.csv")
    if {r["game_id"] for r in rows} != {r["game_id"] for r in source}:
        raise ValueError("Input and match cohort differ")
    all_metrics, correlations = [], []
    for scope in SCOPES:
        for min_count in [1, 10, 50]:
            metrics, corr = summarize(rows, scope, min_count)
            all_metrics.extend(metrics)
            if scope in {"verified_product_only", "verified_plus_probable_product"}:
                correlations.append(corr)
    write_csv(work/"rating_coverage.csv", all_metrics, list(all_metrics[0]))
    write_csv(work/"rating_correlation.csv", correlations, list(correlations[0]))
    summary = {
        "snapshot_date": rows[0]["snapshot_date"],
        "run_id": rows[0]["run_id"], "total_games": len(rows),
        "statuses": dict(Counter(r["match_status"] for r in rows)),
        "primary_metrics": all_metrics[:4], "primary_correlation": correlations[0],
        "notes": ["RAWG is collected now; not a historical RAWG rating as of the source snapshot date.",
                  "Unqueried and unresolved games are not assumed to have no rating.",
                  "Verified direct product coverage is the primary metric; incomplete search does not prove missing RAWG data.",
                  "Base-reference scopes count source product rows with references, not direct product ratings. Distinct RAWG base IDs are also reported.",
                  "Candidate-based scopes are exploratory, not verified coverage.",
                  "Correlation is descriptive on the paired sample, not evidence of equivalent scales or recommendation accuracy."]
    }
    atomic_json(work/"summary.json", summary)
    import json
    print(json.dumps(summary, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--date", default="2026-12-21")
    p.add_argument("--work", default=DEFAULT_WORK)
    a = p.parse_args()
    run(Path(a.work)/a.date)
