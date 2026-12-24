"""Audit a frozen promo snapshot and existing RAWG evidence without network access."""

import argparse
import hashlib
import json
import re
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from enrich_rating_sources import load_ods_rows, metacritic_url, score
from extract_rawg import build_input, name_key, norm, read_csv

EDITION = re.compile(
    r"\s+(?:(?:digital|super|deluxe|gold|ultimate|standard|collectors?|complete|premium|"
    r"legends|legendary|definitive|enhanced|special|anniversary|elite|originals|platinum|"
    r"game of the year|year \d+|ragnarok|ragnark|karakuri|voidfarer|fighterz|the princes|"
    r"goty|1 year|dirt master)\s+)+edition$|\s+(?:deluxe|ultimate|goty)$"
)
BUNDLE = re.compile(r"\b(?:bundle|collection|anthology|trilogy|duology|franchise pack|double pack|4 pack|complete the set)\b")
ADDON = re.compile(r"\b(?:dlc|season pass|expansion(?: pass| pack)?|upgrade pack|add on|soundtrack)\b")
KNOWN_ADDONS = {norm(name) for name in (
    "Crusader Kings II: The Old Gods", "Destiny 2: Beyond Light", "Destiny 2: Lightfall",
    "Destiny 2: Shadowkeep", "Destiny 2: The Final Shape", "Destiny 2: The Witch Queen",
    "Layers of Fear: Inheritance", "Monster Hunter Rise: Sunbreak", "Monster Hunter World: Iceborne",
    "Victoria II: Heart of Darkness", "XCOM 2: War of the Chosen", "XCOM: Enemy Within",
)}
KNOWN_BUNDLES = {norm(name) for name in (
    "All Cossacks and American Conquest", "Assassins Creed Modern Revolutions Pack",
    "Assassins Creed Mythology Pack",
    "Assassins Creed Valhalla and Immortals Fenyx Rising Valhalla and Immortals Fenyx Rising Pack",
    "Fallout 4: Game of the Year Edition and The Elder Scrolls V: Skyrim Anniversary Edition",
    "Far Cry Gold Pack", "Monster Energy Supercross 25 X Monster Jam Showdown - Dirt Master Edition",
)}


def product_type(title):
    key = name_key(re.sub(r"\s*\((?:ubisoft|uplay)\)\s*$", "", title, flags=re.I))
    if key in KNOWN_BUNDLES or BUNDLE.search(key):
        return "bundle"
    if key in KNOWN_ADDONS or ADDON.search(key):
        return "addon"
    if re.search(r"\b(?:standard edition|base game)$", key):
        return "standard_unmarked"
    if EDITION.search(key):
        return "edition"
    if re.search(r"\b(?:remaster(?:ed)?|remake|game creator|demo|trial)$", key):
        return "other"
    return "standard_unmarked"


def load_inputs(db, work, sidecar_path, cache_path):
    frozen = read_csv(work / "matches.csv")
    day, run = frozen[0]["snapshot_date"], frozen[0]["run_id"]
    if work.name != day:
        raise ValueError("Experiment directory date differs from the evidence")
    games = pd.DataFrame(build_input(db, day)).set_index("game_id")
    matches = pd.DataFrame(frozen).set_index("game_id")
    if not matches.index.is_unique or set(matches.index) != set(games.index):
        raise ValueError("RAWG experiment and warehouse contain different products")
    if set(matches["snapshot_date"]) != {day} or set(matches["run_id"]) != {run} or set(games["run_id"]) != {run}:
        raise ValueError("Warehouse and RAWG experiment batches differ")
    for field in ("game_title", "steam_app_id"):
        if not games[field].eq(matches[field]).all():
            raise ValueError(f"Frozen RAWG identity differs in {field}")

    with duckdb.connect(str(db), read_only=True) as con:
        prices = con.execute("""
            SELECT game_id, MEDIAN(normal_price_usd) AS original_price
            FROM dwd_deal_daily_snapshot
            WHERE snapshot_date = CAST(? AS DATE) AND run_id = ?
            GROUP BY game_id
        """, [day, run]).fetchdf().set_index("game_id")
        ads = con.execute("""
            SELECT d.game_id, d.deal_id, d.store_id, d.sale_price_usd AS price,
                   a.raw_steam_rating_pct AS raw, a.bayesian_rating AS bayes,
                   a.steam_rating_count AS review_count, a.deal_value_index AS m1,
                   ROUND(0.60 * a.raw_steam_rating_pct
                       + 0.40 * GREATEST(0.0, LEAST(100.0, a.discount_pct)), 2) AS m0,
                   GREATEST(0.0, LEAST(100.0, a.discount_pct)) AS discount
            FROM dwd_deal_daily_snapshot d
            JOIN ads_top_value_deals a USING (snapshot_date, deal_id)
            WHERE d.snapshot_date = CAST(? AS DATE) AND d.run_id = ?
        """, [day, run]).fetchdf()
    if ads["deal_id"].duplicated().any():
        raise ValueError("Ambiguous ADS offer match")
    if not np.allclose(ads["m1"], (0.60 * ads["bayes"] + 0.40 * ads["discount"]).round(2), atol=0.010001):
        raise ValueError("Expected the current 60/40 ADS formula")
    games = games.join(prices)
    games["product_type"] = games["game_title"].map(product_type)
    games["original_band"] = pd.cut(games.original_price, [-np.inf, 20, 40, np.inf],
                                    right=False, labels=["under_20", "20_to_under_40", "40_plus"]).astype(object).fillna("unknown")
    games["release_year"] = games.release_date.str.slice(0, 4).replace("", "unknown")
    for field in ("steam_rating_pct", "steam_rating_count", "metacritic_score"):
        games[field] = pd.to_numeric(games[field], errors="coerce")
    games["steam"] = games.steam_rating_pct.between(0, 100) & games.steam_rating_count.gt(0)
    games["mc"] = games.metacritic_score.between(1, 100)
    games["has_app_id"] = games.steam_app_id.ne("")
    games["steam_count_band"] = pd.cut(games.steam_rating_count.fillna(0), [-1, 0, 49, 99, 999, np.inf],
                                       labels=["none_or_unknown", "1_49", "50_99", "100_999", "1000_plus"])

    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8-sig"))
    cache = json.loads(cache_path.read_text(encoding="utf-8-sig"))["games"]
    if (sidecar["snapshot_date"], sidecar["run_id"]) != (day, run):
        raise ValueError("RAWG sidecar belongs to a different batch")
    public = sidecar["games"]
    if not set(public) <= set(games.index):
        raise ValueError("Unknown product in RAWG sidecar")
    direct_ids = [entry["rawg_id"] for entry in public.values() if entry["scope"] == "PRODUCT"]
    if len(set(direct_ids)) != len(direct_ids):
        raise ValueError("Conflicting verified direct RAWG entity IDs")
    evidence = []
    for gid, row in games.iterrows():
        match = matches.loc[gid]
        entry = cache.get(gid, {})
        checked = entry.get("identity") == {
            "name_key": name_key(row.game_title), "steam_app_id": row.steam_app_id
        } and bool(entry.get("checked_at"))
        data = public.get(gid, {})
        if data and (not checked or entry["rawg"] != data):
            raise ValueError(f"Published RAWG record lacks matching cached evidence: {gid}")
        scope = data.get("scope")
        verified = match.match_status in {"VERIFIED_STEAM_ID", "VERIFIED_MANUAL", "BASE_VERIFIED_MANUAL"}
        if verified and data and str(match.rawg_id) != str(data["rawg_id"]):
            raise ValueError(f"Conflicting verified RAWG mappings: {gid}")
        status = match.match_status
        if scope == "PRODUCT":
            status = "DIRECT_VERIFIED"
        elif scope == "BASE_REFERENCE":
            status = "BASE_VERIFIED"
        elif checked and status == "NOT_QUERIED":
            status = "CHECKED_NOT_PUBLISHED"
        rating = data.get("rating") if data else match.rawg_rating
        count = data.get("rating_count") if data else match.rawg_rating_count
        evidence.append(dict(
            game_id=gid, status=status, queried=bool(checked or match.queried == "1"),
            rawg_id=data.get("rawg_id", match.rawg_id), rawg_name=data.get("rawg_name", match.rawg_name),
            rawg_rating=rating, rawg_count=count, rawg_url=data.get("source_url", match.rawg_url),
            rawg_observed_at=data.get("observed_at", match.rawg_fetched_at_utc),
            genres="|".join(data["genres"]) if data else match.rawg_genres,
            evidence=data.get("match_method", match.match_reason),
        ))
    games = games.join(pd.DataFrame(evidence).set_index("game_id"))
    for field in ("rawg_rating", "rawg_count"):
        games[field] = pd.to_numeric(games[field], errors="coerce")
    valid_rating = games.rawg_rating.gt(0) & games.rawg_rating.le(5) & games.rawg_count.gt(0)
    games["direct_verified"] = games.status.isin(["DIRECT_VERIFIED", "VERIFIED_STEAM_ID", "VERIFIED_MANUAL"])
    games["rawg_direct"] = games.direct_verified & valid_rating
    games["rawg_state"] = np.select(
        [games.rawg_direct, games.direct_verified, ~games.queried],
        ["verified_rated", "verified_unrated", "not_queried"], default="unresolved",
    )
    games["base_candidate_rated"] = games.status.eq("BASE_CANDIDATE") & valid_rating
    raw = load_ods_rows(day, run)
    if raw:
        links = {}
        for row in raw:
            n, url = score(row["metacriticScore"]), metacritic_url(row["metacriticLink"])
            if n is not None and url:
                links.setdefault((str(row["gameID"]), n), set()).add(url)
        sources = [sorted(links.get((gid, row.metacritic_score), [])) for gid, row in games.iterrows()]
        games["mc_source_count"] = [len(urls) for urls in sources]
        games["mc_source_urls"] = ["|".join(urls) for urls in sources]
    return games, ads


def group_counts(g):
    return dict(
        products=len(g), steam_missing=int((~g.steam).sum()), mc_missing=int((~g.mc).sum()),
        rawg_queried=int(g.queried.sum()), rawg_not_queried=int((~g.queried).sum()),
        rawg_verified_rated=int(g.rawg_direct.sum()),
        rawg_verified_unrated=int(g.rawg_state.eq("verified_unrated").sum()),
        rawg_unresolved=int(g.rawg_state.eq("unresolved").sum()),
        rated_base_candidates=int(g.base_candidate_rated.sum()),
    )


def pairwise(games, out):
    pairs = [
        ("steam_rawg", "steam_rating_pct", "rawg_rating", games.steam & games.rawg_direct),
        ("steam_mc", "steam_rating_pct", "metacritic_score", games.steam & games.mc),
        ("rawg_mc", "rawg_rating", "metacritic_score", games.rawg_direct & games.mc),
    ]
    correlations, distributions, differences = [], [], []
    for pair, x, y, mask in pairs:
        rows = games.loc[mask].copy()
        scopes = [("all", rows)]
        for field in ("steam_count_band", "product_type"):
            if pair != "rawg_mc" or field != "steam_count_band":
                scopes.extend((f"{field}={key}", group) for key, group in rows.groupby(field, observed=True))
        for key, group in rows.assign(genre=rows.genres.str.split("|")).explode("genre").groupby("genre"):
            if key:
                scopes.append((f"rawg_genre={key}", group))
        for scope, group in scopes:
            enough = len(group) >= 5 and group[x].nunique() >= 2 and group[y].nunique() >= 2
            correlations.append(dict(pair=pair, scope=scope, n=len(group),
                                     pearson=group[x].corr(group[y]) if enough else None,
                                     spearman=group[x].corr(group[y], method="spearman") if enough else None))
        for field in (x, y, "steam_rating_count", "rawg_count"):
            if field == "rawg_count" and "rawg" not in pair:
                continue
            v = rows[field].dropna()
            if not v.empty:
                distributions.append(dict(pair=pair, field=field, n=len(v), mean=v.mean(),
                                          min=v.min(), q25=v.quantile(.25), median=v.median(),
                                          q75=v.quantile(.75), max=v.max()))
        # Signed difference of percentile ranks within this paired cohort.
        rows["rank_gap_pp"] = 100 * (rows[x].rank(pct=True) - rows[y].rank(pct=True))
        for gid, row in rows.iterrows():
            differences.append(dict(pair=pair, game_id=gid, game_title=row.game_title,
                                    left_score=row[x], right_score=row[y], rank_gap_pp=row.rank_gap_pp))
    for filename, values in (("correlations", correlations), ("score_distributions", distributions),
                             ("rank_disagreements", differences)):
        pd.DataFrame(values).to_csv(out / f"{filename}.csv", index=False, encoding="utf-8-sig")


def compare_rankings(games, ads, out):
    rankings = {}
    for method in ("m0", "m1"):
        ranked = ads.sort_values([method, "price", "game_id", "store_id", "deal_id"],
                                 ascending=[False, True, True, True, True]).drop_duplicates("game_id")
        ranked = ranked.set_index("game_id")
        rankings[method] = ranked.assign(rank=np.arange(1, len(ranked) + 1))
    result = rankings["m0"][["rank", "m0", "deal_id", "price", "discount", "review_count"]].add_prefix("m0_").join(
        rankings["m1"][["rank", "m1", "deal_id", "price", "discount", "review_count"]].add_prefix("m1_"),
        validate="one_to_one",
    ).rename(columns={"m0_m0": "m0_score", "m1_m1": "m1_score"})
    result = games[["game_title", "product_type", "genres", "steam_rating_pct"]].join(result, how="inner")
    result["rank_change_m1_minus_m0"] = result.m1_rank - result.m0_rank
    result.sort_values("m1_rank").to_csv(out / "strategy_rankings.csv", encoding="utf-8-sig")
    metrics, composition = [], []
    for k in (10, 50, 100):
        first, second = rankings["m0"].head(k), rankings["m1"].head(k)
        a, b = set(first.index), set(second.index)
        metrics.append(dict(k=k, overlap=len(a & b), jaccard=len(a & b) / len(a | b),
                            new_m1=len(b - a), m0_under50=int(first.review_count.lt(50).sum()),
                            m1_under50=int(second.review_count.lt(50).sum())))
        for method, ids in (("m0", a), ("m1", b)):
            top = games.loc[sorted(ids)]
            for group, sub in top.groupby("product_type"):
                composition.append(dict(k=k, method=method, dimension="product_type", group=group, n=len(sub), top_share=len(sub)/len(ids)))
            # RAWG genres are partial and multi-label. Retain the unknown denominator.
            verified_genres = top.genres.where(top.direct_verified & top.genres.ne(""), "unknown")
            for group, n in verified_genres.str.split("|").explode().value_counts().items():
                composition.append(dict(k=k, method=method, dimension="rawg_genre", group=group, n=n, top_share=n/len(ids)))
    pd.DataFrame(metrics).to_csv(out / "strategy_top_k.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(composition).to_csv(out / "strategy_composition.csv", index=False, encoding="utf-8-sig")
    return result, rankings


def calibration_check(games, out):
    rows = games.loc[games.rawg_direct & games.steam].copy()
    if len(rows) < 15:
        return
    # Each product is predicted with coefficients learned on other products only.
    # This is an internal small-sample diagnostic with fixed, deterministic folds.
    ids = sorted(rows.index, key=lambda gid: hashlib.sha256(gid.encode()).digest())
    rows["fold"] = pd.Series({gid: i % 5 for i, gid in enumerate(ids)})
    rows["prediction"] = np.nan
    rows["train_mean"] = np.nan
    for fold in range(5):
        test = rows.fold.eq(fold)
        train = rows.loc[~test]
        if train.rawg_rating.nunique() < 2:
            return
        fit = stats.linregress(train.rawg_rating, train.steam_rating_pct)
        rows.loc[test, "prediction"] = (fit.intercept + fit.slope * rows.loc[test, "rawg_rating"]).clip(0, 100)
        rows.loc[test, "train_mean"] = train.steam_rating_pct.mean()
    rows[["game_title", "fold", "steam_rating_pct", "rawg_rating", "prediction", "train_mean"]].to_csv(
        out / "calibration_internal.csv", encoding="utf-8-sig"
    )
    return rows.prediction


def fusion_sensitivity(ads, m1_ranking, prediction, out):
    if prediction is None:
        return
    # Illustrative 50/50 blend, only on verified products with a held-out prediction.
    offers = ads.copy()
    estimates = offers.game_id.map(prediction)
    new_q = (offers.bayes + estimates) / 2
    offers["m3"] = (0.60 * new_q + 0.40 * offers.discount).round(2).where(estimates.notna(), offers.m1)
    m3 = offers.sort_values(["m3", "price", "game_id", "store_id", "deal_id"],
                            ascending=[False, True, True, True, True]).drop_duplicates("game_id").set_index("game_id")
    result = m3[["m3"]].assign(m3_rank=np.arange(1, len(m3) + 1)).join(
        m1_ranking[["m1", "rank"]].rename(columns={"rank": "m1_rank"}), validate="one_to_one"
    )
    result["has_oof_rawg_prediction"] = result.index.isin(prediction.index)
    result.to_csv(out / "fusion_sensitivity.csv", encoding="utf-8-sig")


def run(args):
    games, ads = load_inputs(args.db, args.work, args.sidecar, args.cache)
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    games.to_csv(out / "products.csv", encoding="utf-8-sig")
    combos = pd.MultiIndex.from_product(
        [[False, True], [False, True], ["verified_rated", "verified_unrated", "unresolved", "not_queried"]],
        names=["steam", "mc", "rawg_state"],
    )
    games.groupby(list(combos.names)).size().reindex(combos, fill_value=0).rename("products").to_csv(out / "coverage_combinations.csv")
    summary = []
    for scope, group in [("all", games), ("steam_missing", games[~games.steam]),
                         ("both_missing", games[~games.steam & ~games.mc])]:
        summary.append(dict(scope=scope, **group_counts(group)))
    pd.DataFrame(summary).to_csv(out / "coverage_summary.csv", index=False)
    grouped = []
    for field in ("product_type", "original_band", "release_year", "has_app_id", "steam_count_band"):
        for value, group in games.groupby(field, observed=True):
            grouped.append(dict(dimension=field, group=value, **group_counts(group)))
    pd.DataFrame(grouped).to_csv(out / "coverage_segments.csv", index=False)
    associations = []
    for field in ("product_type", "original_band", "release_year", "has_app_id", "steam_count_band"):
        for event in ("steam", "mc", "queried"):
            tab = pd.crosstab(games[field], games[event])
            test = stats.chi2_contingency(tab, correction=False)
            associations.append(dict(dimension=field, flag=event, n=len(games), chi2=test.statistic,
                                     p_value=test.pvalue, cramer_v=np.sqrt(test.statistic/len(games)),
                                     below_5_expected=int((test.expected_freq < 5).sum()),
                                     min_expected=test.expected_freq.min()))
    pd.DataFrame(associations).to_csv(out / "coverage_associations.csv", index=False)
    pairwise(games, out)
    result, ranks = compare_rankings(games, ads, out)
    fusion_sensitivity(ads, ranks["m1"], calibration_check(games, out), out)
    print(pd.DataFrame(summary).to_string(index=False))
    print(f"Ranked products M0={len(ranks['m0'])}; M1={len(ranks['m1'])}; "
          f"mean absolute rank change={result.rank_change_m1_minus_m0.abs().mean():.2f}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=Path, default=Path("data/game_price_dw.duckdb"))
    p.add_argument("--work", type=Path, default=Path("data/tmp/rawg_experiment_v2/2026-12-21"))
    p.add_argument("--sidecar", type=Path, default=Path("web/public/data/rawg.json"))
    p.add_argument("--cache", type=Path, default=Path("data/rawg/catalog.json"))
    p.add_argument("--output", type=Path, default=Path("data/tmp/rating_strategy_audit/2026-12-21"))
    run(p.parse_args())
