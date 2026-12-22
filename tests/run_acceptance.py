import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ODS = ROOT / "tests" / "fixtures" / "pipeline" / "ods"


def write_parquet_partition(table, snapshot_date, run_id, filename, frame):
    output_dir = FIXTURE_ODS / table / f"snapshot_date={snapshot_date}" / f"run_id={run_id}"
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(output_dir / filename, index=False)


def build_fixtures():
    if FIXTURE_ODS.exists():
        shutil.rmtree(FIXTURE_ODS)

    base_rows = []
    for number in range(1, 21):
        base_rows.append({
            "dealID": f"deal-{number}", "gameID": f"game-{number}", "storeID": "1",
            "steamAppID": str(1000 + number), "title": f"Game {number}", "internalName": f"GAME_{number}",
            "salePrice": "5.00", "normalPrice": "20.00", "isOnSale": "1", "savings": "75.0",
            "metacriticScore": "80", "steamRatingText": "Very Positive", "steamRatingPercent": "90",
            "steamRatingCount": "1000", "dealRating": "8.5", "releaseDate": "1500000000", "lastChange": "1700000000",
        })

    runs = [
        ("2026-01-01", "run_a", base_rows, True),
        ("2026-01-02", "run_b", base_rows[:-4], True),
        ("2026-01-03", "run_invalid", base_rows[:-8], False),
        ("2026-01-04", "run_c", base_rows[:-5] + [base_rows[-1]], True),
    ]
    manifest_rows = []
    for snapshot_date, run_id, rows, valid in runs:
        deals = pd.DataFrame(rows)
        deals["snapshot_date"] = snapshot_date
        deals["run_id"] = run_id
        deals["ingested_at_utc"] = f"{snapshot_date}T12:00:00+00:00"
        write_parquet_partition("deals", snapshot_date, run_id, "deals.parquet", deals)
        manifest_rows.append({
            "snapshot_date": snapshot_date, "run_id": run_id,
            "started_at_utc": f"{snapshot_date}T12:00:00+00:00",
            "finished_at_utc": f"{snapshot_date}T12:01:00+00:00",
            "request_success": True, "manifest_status": "VALID" if valid else "INVALID",
            "pages_requested": 1, "pages_fetched": 1, "total_pages_reported": 0,
            "row_count": len(rows), "stores_request_success": True, "store_count": 1,
            "deal_store_count": 1, "unknown_deal_store_count": 0,
            "total_pages_header_present": True, "query_on_sale": True,
            "query_sort_by": "DealRating", "error_type": None,
        })
    manifests = pd.DataFrame(manifest_rows)
    for row in manifests.to_dict("records"):
        write_parquet_partition(
            "run_manifests", row["snapshot_date"], row["run_id"], "run_manifests.parquet", pd.DataFrame([row])
        )

    write_parquet_partition("stores", "2026-01-01", "run_a", "stores.parquet", pd.DataFrame([{
        "storeID": "1", "storeName": "Steam", "isActive": "1", "ingested_at_utc": "2026-01-01T12:00:00+00:00",
    }]))
    write_parquet_partition("fx_rates", "2026-01-01", "run_a", "fx_rates.parquet", pd.DataFrame([
        {"date": "2026-01-01", "quote": currency, "rate": rate, "ingested_at_utc": "2026-01-01T12:00:00+00:00"}
        for currency, rate in [("CNY", 7.0), ("EUR", 0.9), ("GBP", 0.8)]
    ]))

    verification_rows = []
    for number, status, count in [(17, "ACTIVE", 1), (18, "NO_ACTIVE_DEAL", 1), (19, "UNRESOLVED", 3)]:
        event_id = hashlib.md5(f"1:game-{number}:run_a:run_b".encode()).hexdigest()
        for attempt in range(count):
            verification_rows.append({
                "snapshot_date": "2026-01-02", "run_id": f"verification-{number}-{attempt}",
                "checked_at_utc": f"2026-01-02T13:0{attempt}:00+00:00",
                "task_id": event_id, "missing_event_id": event_id, "deal_id": f"deal-{number}",
                "store_id": "1", "game_id": f"game-{number}", "last_listed_at": "2026-01-01",
                "first_missing_at": "2026-01-02", "source_snapshot_run_id": "run_b",
                "request_status": "SUCCESS" if status != "UNRESOLVED" else "REQUEST_FAILED",
                "promotion_status": status, "sale_price_usd": None, "normal_price_usd": None,
                "evidence_source": "FIXTURE",
            })
    verification_frame = pd.DataFrame(verification_rows)
    write_parquet_partition("verifications", "2026-01-02", "verification_fixture", "verifications.parquet", verification_frame)


def run_isolated_transform():
    project = Path(tempfile.mkdtemp(prefix="game_price_acceptance_"))
    shutil.copytree(ROOT / "sql", project / "sql")
    shutil.copy(ROOT / "src" / "transform.py", project / "transform.py")
    shutil.copy(ROOT / "src" / "export_web.py", project / "export_web.py")
    shutil.copytree(FIXTURE_ODS, project / "data" / "ods")
    env = {**os.environ, "PYTHONPATH": str(ROOT / ".acceptance_runtime")}
    command = [sys.executable, str(project / "transform.py")]
    result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
    print("COMMAND:", " ".join(command))
    print("RETURN CODE:", result.returncode)
    print(result.stdout)
    print(result.stderr)
    if result.returncode != 0:
        raise RuntimeError("Isolated transform failed")

    con = duckdb.connect(str(project / "data" / "game_price_dw.duckdb"), read_only=True)
    try:
        states = dict(con.execute("SELECT game_id, lifecycle_status FROM ads_deal_lifecycle").fetchall())
        expected = {
            "game-17": "ACTIVE_OFF_CHART",
            "game-18": "NO_ACTIVE_DEAL",
            "game-19": "UNRESOLVED",
            "game-20": "ACTIVE",
        }
        actual = {game_id: states.get(game_id) for game_id in expected}
        print("EXPECTED STATES:", expected)
        print("ACTUAL STATES:", actual)
        if actual != expected:
            raise AssertionError(f"Lifecycle states mismatch: {actual}")
        quality = con.execute("""
            SELECT verification_valid_response_rate_pct,
                   missing_event_verification_coverage_pct,
                   verified_still_on_sale_share_pct,
                   all_missing_events_still_on_sale_lower_bound_pct
            FROM ads_data_quality_metrics
        """).fetchone()
        expected_quality = (40.0, 75.0, 50.0, 25.0)
        print("EXPECTED VERIFICATION METRICS:", expected_quality)
        print("ACTUAL VERIFICATION METRICS:", quality)
        if quality != expected_quality:
            raise AssertionError(f"Verification metric formula mismatch: {quality}")
        invalid_runs = con.execute("SELECT COUNT(*) FROM dwd_run_manifest WHERE manifest_status='INVALID'").fetchone()[0]
        if invalid_runs != 1:
            raise AssertionError(f"Expected one invalid manifest, found {invalid_runs}")
        export_count = len(list((project / "data" / "ads_export").glob("*.csv")))
        print("EXPORT FILE COUNT:", export_count)
        if export_count != len(list((ROOT / "sql" / "05_exports").glob("*.sql"))):
            raise AssertionError("Export count does not match SQL file count")
        first_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in (project / "data" / "ads_export").glob("*.csv")}
    finally:
        con.close()

    repeated = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
    if repeated.returncode != 0:
        raise AssertionError(f"Repeated transform failed: {repeated.stderr}")
    repeated_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in (project / "data" / "ads_export").glob("*.csv")}
    if first_hashes != repeated_hashes:
        print("CHANGED EXPORTS:", sorted(name for name in first_hashes if first_hashes[name] != repeated_hashes.get(name)))
        raise AssertionError("Repeated transform changed exports")
    print("REPEATED TRANSFORM IDEMPOTENCE: PASS")

    candidate_code = (
        "import sys; sys.path.insert(0, " + repr(str(ROOT / "src")) + "); "
        "from verify_missing_deals import load_candidates; "
        "print(load_candidates(50)[['game_id','missing_event_id']].to_json(orient='records'))"
    )
    candidates = subprocess.run([sys.executable, "-c", candidate_code], cwd=project,
                                env=env, capture_output=True, text=True)
    if candidates.returncode != 0:
        raise AssertionError(f"Historical event query failed: {candidates.stderr}")
    candidate_rows = json.loads(candidates.stdout.strip().splitlines()[-1])
    candidate_games = {row["game_id"] for row in candidate_rows}
    if candidate_games != {"game-16"}:
        raise AssertionError(f"Expected only game-16 for verification, got {candidate_games}")
    print("HISTORICAL OPEN EVENT AND BUDGET FILTER: PASS")

    empty_project = Path(tempfile.mkdtemp(prefix="game_price_empty_verification_"))
    shutil.copytree(FIXTURE_ODS, empty_project / "data" / "ods", ignore=shutil.ignore_patterns("verifications"))
    empty_result = subprocess.run([sys.executable, "-c", candidate_code], cwd=empty_project,
                                  env=env, capture_output=True, text=True)
    if empty_result.returncode != 0:
        raise AssertionError(f"Empty verification history failed: {empty_result.stderr}")
    empty_rows = json.loads(empty_result.stdout.strip().splitlines()[-1])
    if {row["game_id"] for row in empty_rows} != {"game-16", "game-17", "game-18", "game-19"}:
        raise AssertionError(f"Unexpected empty-history candidates: {empty_rows}")
    print("EMPTY VERIFICATION HISTORY: PASS")

    marker = project / "data" / "ads_export" / "sentinel.csv"
    marker.write_text("keep\n", encoding="utf-8")
    failure_sql = project / "sql" / "04_dq" / "zz_acceptance_failure.sql"
    failure_sql.write_text("SELECT 'intentional_failure' AS check_name, 'ERROR' AS severity, 1 AS failed_rows;\n", encoding="utf-8")
    failed = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
    if failed.returncode == 0 or marker.read_text(encoding="utf-8") != "keep\n":
        raise AssertionError("DQ failure did not preserve existing exports")
    print("DQ EXPORT PROTECTION: PASS")
    return project


def run_isolated_three_step_workflow():
    project = Path(tempfile.mkdtemp(prefix="game_price_three_step_"))
    workflow_code = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(ROOT / 'src')!r})
        import extract
        import verify_missing_deals

        fail_second_page = False
        def fake_fetch(url, params=None, max_retries=3):
            global fail_second_page
            params = params or {{}}
            if url.endswith('/stores'):
                return [{{'storeID':'1','storeName':'Steam','isActive':'1'}}], {{}}
            if url.endswith('/deals') and 'pageNumber' in params:
                if fail_second_page and params['pageNumber'] == 1:
                    raise RuntimeError('fixture page failure')
                headers = {{'X-Total-Page-Count': '1' if fail_second_page else '0'}}
                deal = {{'dealID':'fixture-deal','gameID':'fixture-game','storeID':'1','title':'Fixture Game',
                         'salePrice':'5','normalPrice':'10','isOnSale':'1','savings':'50','dealRating':'8',
                         'steamRatingCount':'100','steamRatingPercent':'90','releaseDate':'1500000000',
                         'steamAppID':'123','internalName':'FIXTURE_GAME','metacriticScore':'80',
                         'steamRatingText':'Very Positive','lastChange':'1700000000'}}
                return [deal], headers
            if 'frankfurter' in url:
                return [{{'date':'2026-01-01','quote':'CNY','rate':7}},
                        {{'date':'2026-01-01','quote':'EUR','rate':0.9}},
                        {{'date':'2026-01-01','quote':'GBP','rate':0.8}}], {{}}
            raise AssertionError(url)

        extract.fetch_json = fake_fetch
        extract.run_extract(max_pages=2)
        extract.run_extract(max_pages=2)
        fail_second_page = True
        try:
            extract.run_extract(max_pages=2)
        except RuntimeError:
            pass
        else:
            raise AssertionError('partial pagination did not fail extraction')
        verify_missing_deals.fetch_json = fake_fetch
        verify_missing_deals.run_verification(max_requests=50)
    """)
    env = {**os.environ, "PYTHONPATH": str(ROOT / ".acceptance_runtime")}
    command = [sys.executable, "-c", workflow_code]
    result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(f"Isolated three-step pipeline failed: {result.stderr}")
    manifests = list((project / "data" / "ods" / "run_manifests").rglob("*.parquet"))
    deals = list((project / "data" / "ods" / "deals").rglob("*.parquet"))
    verifications = list((project / "data" / "ods" / "verifications").rglob("*.parquet"))
    if len(manifests) != 3 or len(deals) != 2 or len(verifications) != 1:
        raise AssertionError("Isolated extract/verify did not preserve immutable run behavior")
    manifest_rows = duckdb.connect().execute(
        f"SELECT run_id, manifest_status FROM read_parquet('{(project / 'data' / 'ods' / 'run_manifests' / '**' / '*.parquet').as_posix()}', union_by_name=true) ORDER BY started_at_utc"
    ).fetchall()
    if [status for _, status in manifest_rows] != ["VALID", "VALID", "INVALID"]:
        raise AssertionError(f"Unexpected isolated manifest statuses: {manifest_rows}")
    print("ISOLATED EXTRACT -> VERIFY -> TRANSFORM INPUTS: PASS", manifest_rows)
    shutil.copytree(ROOT / "sql", project / "sql")
    shutil.copy(ROOT / "src" / "transform.py", project / "transform.py")
    shutil.copy(ROOT / "src" / "export_web.py", project / "export_web.py")
    transform = subprocess.run([sys.executable, str(project / "transform.py")], cwd=project,
                               env=env, capture_output=True, text=True)
    if transform.returncode != 0:
        raise AssertionError(f"Isolated workflow transform failed: {transform.stderr}")
    print("ISOLATED WORKFLOW TRANSFORM: PASS")


def run_status_mapping_regression():
    sys.path.insert(0, str(ROOT / "src"))
    from verify_missing_deals import classify_detail

    observed_active = classify_detail({"gameInfo": {"salePrice": "5.00", "retailPrice": "10.00"}})
    observed_regular_price = classify_detail({"gameInfo": {"salePrice": "10.00", "retailPrice": "10.00"}})
    explicit_no_active = classify_detail({"gameInfo": {"salePrice": "10.00", "retailPrice": "10.00", "isOnSale": "0"}})
    invalid = classify_detail({"gameInfo": {"salePrice": "10.00"}})
    expected = ["ACTIVE", "UNRESOLVED", "NO_ACTIVE_DEAL", "UNRESOLVED"]
    actual = [observed_active[0], observed_regular_price[0], explicit_no_active[0], invalid[0]]
    print("EXPECTED STATUS MAPPING:", expected)
    print("ACTUAL STATUS MAPPING:", actual)
    if actual != expected:
        raise AssertionError(f"Unsafe detail status mapping: {actual}")


def run_null_denominator_regression():
    project = Path(tempfile.mkdtemp(prefix="game_price_empty_metrics_"))
    shutil.copytree(ROOT / "sql", project / "sql")
    shutil.copy(ROOT / "src" / "transform.py", project / "transform.py")
    shutil.copy(ROOT / "src" / "export_web.py", project / "export_web.py")
    shutil.copytree(FIXTURE_ODS, project / "data" / "ods", ignore=shutil.ignore_patterns("verifications"))
    empty = project / "data" / "ods" / "verifications" / "snapshot_date=2026-01-04" / "run_id=empty"
    empty.mkdir(parents=True)
    columns = ["snapshot_date", "run_id", "checked_at_utc", "task_id", "missing_event_id", "deal_id", "store_id", "game_id", "last_listed_at", "first_missing_at", "source_snapshot_run_id", "request_status", "promotion_status", "sale_price_usd", "normal_price_usd", "evidence_source"]
    pd.DataFrame({column: pd.Series(dtype="object") for column in columns}).to_parquet(empty / "verifications.parquet", index=False)
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    result = subprocess.run([sys.executable, str(project / "transform.py")], cwd=project, env=env,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(f"Empty denominator transform failed: {result.stderr}")
    con = duckdb.connect(str(project / "data" / "game_price_dw.duckdb"), read_only=True)
    try:
        values = con.execute("""
            SELECT verification_valid_response_rate_pct,
                   missing_event_verification_coverage_pct,
                   verified_still_on_sale_share_pct,
                   all_missing_events_still_on_sale_lower_bound_pct
            FROM ads_data_quality_metrics
        """).fetchone()
    finally:
        con.close()
    print("ZERO-DENOMINATOR METRICS:", values)
    if values != (None, 0.0, None, 0.0):
        raise AssertionError(f"Unexpected zero-denominator values: {values}")


if __name__ == "__main__":
    build_fixtures()
    run_status_mapping_regression()
    run_isolated_transform()
    run_isolated_three_step_workflow()
    run_null_denominator_regression()
