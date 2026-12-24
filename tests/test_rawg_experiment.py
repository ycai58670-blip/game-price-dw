import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from extract_rawg import collect_one, title_info, atomic_json, game_file, norm, read_csv, steam_id_from_url, write_csv
from match_games import run as match, classify
from analyze_rating_coverage import run as analyze, ranks, pearson

def row(gid, name, sid, steam="", count="", meta=""):
    return dict(snapshot_date="2026-12-21", run_id="test", game_id=str(gid),
                game_title=name, title_conflict="0", steam_app_id=sid,
                appid_conflict="0", release_date="2020-01-01", release_conflict="0",
                steam_rating_pct=steam, steam_rating_count=count,
                metacritic_score=meta, metacritic_conflict="0", paid_quote_present="1")

def candidate(rid, name, sid="", rating=4.2):
    return dict(rawg_id=str(rid), name=name, released="2020-01-01", rating=rating,
                ratings_count=100, metacritic=80, platforms=["PC"], genres=["Action"],
                source_url="https://rawg.io/games/example",
                steam_ids=[sid] if sid else [], store_links_checked=bool(sid),
                store_links_truncated=False)

def rec(*c):
    return dict(status="SEARCHED", search_truncated=False, candidates=list(c))

class TestExperiment(unittest.TestCase):
    def test_match_and_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            rows = [row(1,"Game A","10","95","1000","80"),
                    row(2,"Game B","20","","",""),
                    row(3,"Game C","","","",""),
                    row(4,"Game D","","90","100",""),
                    row(5,"Game E","50","","","")]
            write_csv(w/"input_games.csv",rows,list(rows[0]))
            atomic_json(game_file(w,1),rec(candidate(100,"Game A","10",4.5)))
            atomic_json(game_file(w,2),rec(candidate(200,"Game B","20")))
            atomic_json(game_file(w,3),rec(candidate(300,"Game C")))
            atomic_json(game_file(w,4),rec(candidate(400,"Game D","",4.0)))
            with contextlib.redirect_stdout(io.StringIO()):
                match(w)
                analyze(w)
            s = json.loads((w/"summary.json").read_text())
            self.assertEqual(s["statuses"], {"VERIFIED_STEAM_ID":2,"PROBABLE":2,"NOT_QUERIED":1})
            all_ = s["primary_metrics"][0]
            self.assertEqual(all_["total_games"],5)
            self.assertEqual(all_["searched_games"],4)
            self.assertEqual(all_["rawg_valid_games"],2)
            self.assertEqual(all_["old_union_count"],2)
            self.assertEqual(all_["new_union_count"],3)
            self.assertEqual(s["primary_correlation"]["n_pairs"],1)
            self.assertIsNone(s["primary_correlation"]["pearson"])
            # Explicit manual review can include a previously probable game.
            write_csv(w/"review_decisions.csv",
                      [dict(game_id="3",rawg_id="300",decision="ACCEPT_DIRECT",evidence="manual test")],
                      ["game_id","rawg_id","decision","evidence"])
            with contextlib.redirect_stdout(io.StringIO()):
                match(w)
                analyze(w)
            self.assertEqual(json.loads((w/"summary.json").read_text())["primary_metrics"][0]["new_union_count"],4)
    def test_ambiguity_and_versions(self):
        r = row(1,"Game Deluxe","1")
        c = candidate(1,"Game","1")
        self.assertEqual(classify(r,rec(c),None)[0],"REVIEW_REQUIRED")
        r = row(1,"Game","1")
        self.assertEqual(classify(r,rec(candidate(1,"Game","2")),None)[0],"REVIEW_REQUIRED")
        self.assertEqual(classify(r,rec(candidate(1,"Game","1"),candidate(2,"Game","1")),None)[0],"REVIEW_REQUIRED")
        self.assertNotEqual(norm("Game 2"),norm("Game"))
        self.assertNotEqual(norm("Game Remastered"),norm("Game"))
        self.assertIsNone(steam_id_from_url("https://example.com/app/123"))
        self.assertEqual(steam_id_from_url("https://store.steampowered.com/app/123/game/"),"123")
    def test_id_collision(self):
        with tempfile.TemporaryDirectory() as t:
            w = Path(t)
            rows = [row(1,"Game","1"),row(2,"Game","1")]
            write_csv(w/"input_games.csv",rows,list(rows[0]))
            for r in rows:
                atomic_json(game_file(w,r["game_id"]),rec(candidate(9,"Game","1")))
            with contextlib.redirect_stdout(io.StringIO()):
                match(w)
            self.assertEqual({r["match_status"] for r in read_csv(w/"matches.csv")},{"ID_COLLISION_REVIEW"})
    def test_edition_and_bundle(self):
        self.assertEqual(title_info("Watch_Dogs 2 Gold Edition"), ("EDITION", "watch dogs 2"))
        self.assertEqual(title_info("Ni no Kuni II: Revenant Kingdom - The Prince's Edition"), ("EDITION", "ni no kuni ii revenant kingdom"))
        self.assertEqual(title_info("Borderlands 3 Super Deluxe Edition (EPIC)"), ("EDITION", "borderlands 3"))
        self.assertEqual(title_info("Far Cry New Dawn Complete Bundle")[0], "COMPLEX_PRODUCT")
        self.assertEqual(title_info("Game 2 Remastered Deluxe Edition")[1], "game 2 remastered")
        r = row(1, "Sniper Elite 4 Deluxe Edition", "")
        c = candidate(9, "Sniper Elite 4")
        other = candidate(10, "Sniper Elite: Resistance")
        self.assertEqual(classify(r,rec(other,c),None)[0],"BASE_CANDIDATE")
        self.assertEqual(classify(r,rec(c,candidate(11,"Sniper Elite 4")),None)[0],"REVIEW_REQUIRED")
        self.assertEqual(classify(row(2,"Sniper Elite 4 Bundle",""),rec(c),None)[0],"REVIEW_REQUIRED")
        with self.assertRaises(ValueError):
            classify(r,rec(c),dict(decision="ACCEPT_DIRECT",rawg_id="9",evidence="wrong scope"))
        self.assertEqual(classify(r,rec(c),dict(decision="ACCEPT_BASE",rawg_id="9",evidence="reviewed base"))[0],"BASE_VERIFIED_MANUAL")
    def test_second_search(self):
        class MockClient:
            def __init__(self): self.queries=[]
            def get(self, endpoint, params):
                self.queries.append(params["search"])
                c = {"id": 101 if params["search"] == "watch dogs 2" else 102, "name": "Watch_Dogs 2" if params["search"] == "watch dogs 2" else "Gothic II: Gold Edition",
                     "platforms":[{"platform":{"name":"PC"}}]}
                return {"results":[c],"has_more":False}
        client = MockClient()
        r = row(1,"Watch_Dogs 2 Gold Edition","")
        record = collect_one(client,r)
        self.assertEqual(client.queries, ["Watch_Dogs 2 Gold Edition","watch dogs 2"])
        self.assertEqual(classify(r,record,None)[0],"BASE_CANDIDATE")
    def test_base_reference_not_direct_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            w=Path(td)
            rows=[row(1,"Game Gold Edition",""),row(2,"Game Deluxe Edition","")]
            write_csv(w/"input_games.csv",rows,list(rows[0]))
            for r in rows: atomic_json(game_file(w,r["game_id"]),rec(candidate(9,"Game")))
            with contextlib.redirect_stdout(io.StringIO()):
                match(w)
                analyze(w)
            s=json.loads((w/"summary.json").read_text())
            self.assertEqual(s["primary_metrics"][0]["rawg_valid_games"],0)
            m=next(r for r in read_csv(w/"rating_coverage.csv") if r["scope"]=="exploratory_product_and_base_candidates" and r["group"]=="all" and r["min_rawg_rating_count"]=="1")
            self.assertEqual(m["rawg_valid_games"],"2")
            self.assertEqual(m["distinct_rawg_base_ids"],"1")
            write_csv(w/"review_decisions.csv",[dict(game_id="1",rawg_id="9",decision="ACCEPT_BASE",evidence="verified base")],["game_id","rawg_id","decision","evidence"])
            with contextlib.redirect_stdout(io.StringIO()):
                match(w)
                analyze(w)
            result=read_csv(w/"matches.csv")[0]
            self.assertEqual(result["direct_rating"],"")
            self.assertEqual(result["base_reference_rating"],"4.2")
    def test_tie_ranks(self):
        self.assertEqual(ranks([1,2,2,4]),[1,2.5,2.5,4])
        self.assertEqual(pearson([1,2,3],[9,8,7]),-1)
        self.assertIsNone(pearson([1,1],[2,3]))
if __name__ == "__main__":
    unittest.main()
