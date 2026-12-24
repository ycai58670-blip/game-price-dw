import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from enrich_rawg import cohort, lookup_verified, refresh, export_sidecar, load_cache
from datetime import datetime, timezone
import json

def deal(gid, name, steam):
    return {"game_id":gid, "name":name, "steam_app_id":steam,
            "steam_rating_pct":95, "deal_value_index":88}
def rawg(rid, name):
    return {"id":rid, "name":name, "slug":"example", "rating":4.25, "ratings_count":100,
            "platforms":[{"platform":{"name":"PC"}}], "genres":[{"name":"Action"}],
            "publishers":[{"name":"Publisher"}]}
class MockApi:
    used=0
    def get(self, endpoint, **params):
        self.used+=1
        if endpoint=="games":
            return {"results":[rawg(99, "Game"),rawg(100,"Wrong")]}
        if endpoint=="games/99/stores":
            return {"results":[{"url":"https://store.steampowered.com/app/123/"}]}
        if endpoint=="games/99":
            return rawg(99,"Game")
        raise AssertionError(endpoint)

class TestRawgWeb(unittest.TestCase):
    def test_strict_match(self):
        c=cohort({"deals":[deal(1,"Game",123),deal(2,"Game Deluxe Edition",""),deal(3,"Game",456)]})
        self.assertEqual(lookup_verified(MockApi(),c["1"])["rating"],4.25)
        self.assertIsNone(lookup_verified(MockApi(),c["2"]))
        self.assertIsNone(lookup_verified(MockApi(),c["3"]))
    def test_refresh_and_no_change_to_deals(self):
        source={"snapshot_date":"2026-12-21","run_id":"test","deals":[deal(1,"Game",123),deal(2,"Game Gold Edition","")]}
        current=cohort(source)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"catalog.json"; out=Path(td)/"rawg.json"
            cache=load_cache(path)
            api=MockApi()
            refresh(api,current,cache,path,20,30,{})
            self.assertEqual(api.used,3)
            refresh(api,current,cache,path,20,30,{})
            self.assertEqual(api.used,3)
            export_sidecar(source,current,cache,out)
            result=json.loads(out.read_text())
            self.assertEqual(list(result["games"]),["1"])
            self.assertEqual(result["games"]["1"]["scope"],"PRODUCT")
            self.assertEqual(source["deals"][0]["deal_value_index"],88)
            changed=cohort({"deals":[deal(1,"Game 2",123)]})
            export_sidecar(source,changed,cache,out)
            self.assertEqual(json.loads(out.read_text())["games"],{})
    def test_manual_reference_scope(self):
        source={"snapshot_date":"2026-12-21","run_id":"test","deals":[deal(2,"Game Gold Edition","")]}
        current=cohort(source)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"catalog.json"; out=Path(td)/"rawg.json"
            cache=load_cache(path)
            manual={"2":{"game_id":"2","source_title":"Game Gold Edition","rawg_id":"99",
                         "rawg_title":"Game","scope":"BASE_REFERENCE","evidence":"verified example"}}
            refresh(MockApi(),current,cache,path,20,30,manual)
            export_sidecar(source,current,cache,out)
            self.assertEqual(json.loads(out.read_text())["games"]["2"]["scope"],"BASE_REFERENCE")
    def test_conflicting_source_ids(self):
        self.assertEqual(cohort({"deals":[deal(1,"Game",123),deal(1,"Game",456)]}),{})
if __name__=="__main__":
    unittest.main()
