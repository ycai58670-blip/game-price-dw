import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from enrich_rating_sources import attach_sources, metacritic_url

class SourceTests(unittest.TestCase):
    def test_metacritic_url(self):
        self.assertEqual(metacritic_url("/game/hades/"), "https://www.metacritic.com/game/hades/")
        self.assertIsNone(metacritic_url("https://evil.example/game/hades/"))
        self.assertIsNone(metacritic_url("//www.metacritic.com/game/hades/"))
        self.assertIsNone(metacritic_url("https://www.metacritic.com@evil.example/game/hades/"))
        self.assertIsNone(metacritic_url("/game/hades/../"))
    def test_exact_quote_preserves_original_score(self):
        row = dict(game_id="1", deal_id="A", steam_app_id="10", metacritic_score=95, deal_value_index=90)
        raw = [dict(gameID="1", dealID="A", steamAppID="10", metacriticScore=95, metacriticLink="/game/hades/"),
               dict(gameID="1", dealID="B", steamAppID="10", metacriticScore=91, metacriticLink="/game/other/")]
        attach_sources([row], raw)
        self.assertEqual(row["metacritic_source_url"], "https://www.metacritic.com/game/hades/")
        self.assertEqual(row["steam_source_url"], "https://store.steampowered.com/app/10/#app_reviews_hash")
        self.assertEqual(row["deal_value_index"],90)
        self.assertEqual(row["metacritic_score"],95)
    def test_conflicts_and_missing(self):
        rows = [dict(game_id="1", deal_id="A", steam_app_id="10", metacritic_score=95),
                dict(game_id="1", deal_id="B", steam_app_id="20", metacritic_score=95)]
        attach_sources(rows, [])
        self.assertTrue(all(not r["steam_source_url"] and not r["metacritic_source_url"] for r in rows))
        raw = [dict(gameID="1", dealID="A", steamAppID="10", metacriticScore=90, metacriticLink="/game/wrong/")]
        attach_sources([rows[0]], raw)
        self.assertIsNone(rows[0]["metacritic_source_url"])
if __name__ == "__main__":
    unittest.main()
