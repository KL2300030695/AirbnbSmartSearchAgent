"""Regression tests for search filtering, ranking, API input and serialization."""
import json
import os
import tempfile
import unittest

import pandas as pd
from fastapi.testclient import TestClient

from agent import AirbnbSearchAgent
from api import app
from data_loader import AirbnbDataLoader
from query_parser import QueryParser
from scorer import WorkspaceScorer


class SearchRegressions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv = os.path.join(self.tmp.name, "listings.csv")
        pd.DataFrame([
            {"id": 1, "name": "Camden apartment", "neighbourhood": "Camden",
             "latitude": 51.54, "longitude": -0.14, "amenities": '["Wifi", "Workspace"]',
             "room_type": "Entire home", "property_type": "Apartment", "price": "£100"},
            {"id": 2, "name": "Islington apartment", "neighbourhood": "Islington",
             "latitude": 51.53, "longitude": -0.10, "amenities": '["Wifi"]',
             "room_type": "Entire home", "property_type": "Apartment", "price": "£120"},
        ]).to_csv(self.csv, index=False)
        self.agent = AirbnbSearchAgent(data_path=self.csv, use_llm=False)
        self.agent.initialize()

    def tearDown(self):
        self.tmp.cleanup()

    def test_location_without_matches_returns_empty(self):
        result = self.agent.search("apartment in Atlantis with wifi", quick_mode=True)
        self.assertTrue(result.empty)

    def test_named_location_does_not_get_overridden(self):
        parsed = QueryParser(use_llm=False).parse_query("apartment in Camden with wifi")
        self.assertEqual(parsed["location"]["area"], "camden")

    def test_results_json_serializable(self):
        result = self.agent.format_results(self.agent.search("Camden wifi", quick_mode=True))
        json.dumps(result, allow_nan=False)
        self.assertTrue(result)
        self.assertEqual(result[0]["id"], 1)

    def test_scoring_with_nondefault_index(self):
        df = self.agent.listings_df.copy()
        df.index = [40, 50]
        result = WorkspaceScorer().rank_listings(
            df.drop(columns=["has_workspace", "has_wifi"]),
            {"wifi_quality": 0.5, "quiet_workspace": 0.5}
        )
        self.assertEqual(len(result), 2)
        self.assertTrue(result["workspace_score"].notna().all())

    def test_invalid_coordinates_removed(self):
        data = pd.DataFrame([
            {"id": 1, "latitude": "not-number", "longitude": 1},
            {"id": 2, "latitude": 95, "longitude": 1},
            {"id": 3, "latitude": 51.54, "longitude": -0.14},
        ])
        data.to_csv(self.csv, index=False)
        loader = AirbnbDataLoader(self.csv)
        loader.load_data()
        self.assertEqual(len(loader.preprocess()), 1)

    def test_rule_parser_does_not_treat_amenity_as_area(self):
        parsed = QueryParser(use_llm=False).parse_query("apartment with wifi")
        self.assertFalse(parsed["location"].get("area"))

    def test_default_proximity_columns(self):
        df = self.agent.listings_df.drop(columns=["has_wifi", "has_workspace"]).copy()
        result = WorkspaceScorer().rank_listings(
            df, {"metro_proximity": 0.5, "grocery_proximity": 0.5}
        )
        self.assertTrue(result["workspace_score"].notna().all())

    def test_search_parameters_validated(self):
        client = TestClient(app)
        self.assertEqual(client.post("/search", json={"query": "", "top_k": 10}).status_code, 422)
        self.assertEqual(client.post("/search", json={"query": "wifi", "top_k": 0}).status_code, 422)
        self.assertEqual(client.get("/search", params={"query": "wifi", "top_k": -1}).status_code, 422)

    def test_image_proxy_denies_untrusted_hosts(self):
        client = TestClient(app)
        self.assertEqual(client.get("/image", params={"url": "https://example.com/image.jpg"}).status_code, 204)
        self.assertEqual(client.get("/image", params={"url": "http://a0.muscache.com/1.jpg"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
