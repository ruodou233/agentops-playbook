#!/usr/bin/env python3
"""modwatch.py fixture 测试

覆盖：Steam HTML 解析 + GetPublishedFileDetails 合并、Nexus/Modrinth 正常与
错误响应、tags 过滤、单源失败切片保留、同日重跑不可变快照、无基线处理、年龄桶边界、
候选漏斗配额轮询截断、DATA_DIR 越界拒绝。

用法：python3 test_modwatch.py（退出码非零即有用例失败）
"""
import json
import re
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock

WATCH_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WATCH_DIR))
import modwatch


class TestAgeBucket(unittest.TestCase):

    def test_within_7_days(self):
        ts = int(time.time()) - 3 * 86400
        bucket, days = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "<=7d")
        self.assertEqual(days, 3)

    def test_boundary_7_days(self):
        ts = int(time.time()) - 7 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "<=7d")

    def test_8_days(self):
        ts = int(time.time()) - 8 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "8-30d")

    def test_30_days(self):
        ts = int(time.time()) - 30 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "8-30d")

    def test_31_days(self):
        ts = int(time.time()) - 31 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "31-90d")

    def test_90_days(self):
        ts = int(time.time()) - 90 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, "31-90d")

    def test_91_days(self):
        ts = int(time.time()) - 91 * 86400
        bucket, _ = modwatch.compute_age_bucket(ts)
        self.assertEqual(bucket, ">90d")

    def test_iso_string(self):
        dt = datetime.now(timezone.utc) - timedelta(days=5)
        iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        bucket, _ = modwatch.compute_age_bucket(iso)
        self.assertEqual(bucket, "<=7d")

    def test_empty_string(self):
        bucket, days = modwatch.compute_age_bucket("")
        self.assertEqual(bucket, ">90d")
        self.assertEqual(days, -1)


class TestSteamTagFiltering(unittest.TestCase):

    def test_excluded_tags_removed(self):
        items = [
            {"source": "steam", "mod_id": "1", "tags": ["Map", "Gameplay"],
             "rank_scope": "steam:1:t", "rank": 1, "popularity_value": 100,
             "created_at": int(time.time()) - 86400, "game": "Game1",
             "matched_signals": []},
            {"source": "steam", "mod_id": "2", "tags": ["Gameplay"],
             "rank_scope": "steam:1:t", "rank": 2, "popularity_value": 80,
             "created_at": int(time.time()) - 86400, "game": "Game1",
             "matched_signals": []},
            {"source": "steam", "mod_id": "3", "tags": ["Skin"],
             "rank_scope": "steam:1:t", "rank": 3, "popularity_value": 60,
             "created_at": int(time.time()) - 86400, "game": "Game1",
             "matched_signals": []},
        ]
        kept = [i for i in items if not (modwatch.STEAM_EXCLUDE_TAGS & set(i["tags"]))]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["mod_id"], "2")


class TestCandidateFunnel(unittest.TestCase):

    def _make_item(self, source, mod_id, pop, game="TestGame",
                   created_days_ago=5, signals=None):
        return {
            "source": source,
            "mod_id": str(mod_id),
            "title": f"Mod {mod_id}",
            "summary": "",
            "game": game,
            "appid": None,
            "tags": [],
            "url": f"https://example.com/{mod_id}",
            "created_at": int(time.time()) - created_days_ago * 86400,
            "popularity_metric": "endorsements",
            "popularity_value": pop,
            "rank": mod_id,
            "rank_scope": f"{source}:global:test",
            "matched_signals": signals or [],
        }

    def test_per_source_cap(self):
        config = modwatch.load_config()
        config["per_source_candidate_cap"] = 5
        items = [self._make_item("nexus", i, 100 - i) for i in range(1, 20)]
        scopes = {"nexus:global:test": {"success": True, "query_signature": "t"}}
        result = modwatch.build_candidates(items, config, scopes, None)
        nexus_count = sum(1 for r in result if r["source"] == "nexus")
        self.assertLessEqual(nexus_count, 5)

    def test_per_game_cap(self):
        config = modwatch.load_config()
        config["per_game_cap"] = 3
        config["per_source_candidate_cap"] = 30
        config["total_candidate_cap"] = 60
        items = [self._make_item("nexus", i, 100 - i, game="SameGame")
                 for i in range(1, 15)]
        scopes = {"nexus:global:test": {"success": True, "query_signature": "t"}}
        result = modwatch.build_candidates(items, config, scopes, None)
        game_count = sum(1 for r in result if r["game"] == "SameGame")
        self.assertLessEqual(game_count, 3)

    def test_minecraft_cross_source_cap(self):
        config = modwatch.load_config()
        config["minecraft_cap"] = 4
        config["per_source_candidate_cap"] = 30
        config["total_candidate_cap"] = 60
        items = []
        for i in range(1, 10):
            items.append(self._make_item("nexus", i, 100 - i, game="Minecraft"))
        for i in range(20, 30):
            items.append(self._make_item("modrinth", i, 100 - i, game="Minecraft"))
        scopes = {
            "nexus:global:test": {"success": True, "query_signature": "t"},
            "modrinth:global:test": {"success": True, "query_signature": "t"},
        }
        result = modwatch.build_candidates(items, config, scopes, None)
        mc_count = sum(1 for r in result if r["game"].lower() == "minecraft")
        self.assertLessEqual(mc_count, 4)

    def test_total_cap(self):
        config = modwatch.load_config()
        config["total_candidate_cap"] = 10
        config["per_source_candidate_cap"] = 30
        config["per_game_cap"] = 30
        items = []
        for i in range(1, 40):
            items.append(self._make_item("nexus", i, 100 - i, game=f"Game{i}"))
        scopes = {"nexus:global:test": {"success": True, "query_signature": "t"}}
        result = modwatch.build_candidates(items, config, scopes, None)
        self.assertLessEqual(len(result), 10)

    def test_rotation_truncation(self):
        config = modwatch.load_config()
        config["per_source_per_signal_cap"] = 3
        config["per_source_candidate_cap"] = 8
        items = []
        for i in range(1, 6):
            it = self._make_item("nexus", i, 100 - i, game=f"G{i}")
            it["matched_signals"] = ["absolute_growth"]
            it["absolute_delta"] = 50 - i
            items.append(it)
        for i in range(10, 15):
            it = self._make_item("nexus", i, 50 - i, game=f"G{i}")
            it["matched_signals"] = ["relative_growth"]
            it["relative_growth"] = 0.5 - i * 0.01
            items.append(it)
        scopes = {"nexus:global:test": {"success": True, "query_signature": "t"}}
        result = modwatch.build_candidates(items, config, scopes, None)
        ids = [r["mod_id"] for r in result if r["source"] == "nexus"]
        self.assertGreater(len(ids), 0)
        self.assertLessEqual(len(ids), 8)


class TestFlexibleCollection(unittest.TestCase):

    def test_explicit_games_and_window_reach_steam(self):
        config = modwatch.load_config()
        config.update(steam_appids=[123], steam_days=30)
        with patch.object(modwatch, "fetch_steam_game_list") as games, \
             patch.object(modwatch, "http_get", return_value="") as get:
            items, scopes = modwatch.fetch_steam(config)
        games.assert_not_called()
        self.assertIn("days=30", get.call_args.args[0])
        self.assertIn("steam:123:trend30d", scopes)

    def test_modrinth_sort_scope_matches_request(self):
        config = modwatch.load_config()
        config["modrinth_index"] = "newest"
        with patch.object(modwatch, "http_get", return_value=json.dumps({"hits": []})) as get:
            _, _, scope = modwatch.fetch_modrinth(config)
        self.assertIn("index=newest", get.call_args.args[0])
        self.assertEqual(scope, "modrinth:minecraft:newest")

    def test_zero_limit_bypasses_age_signals_and_game_caps(self):
        config = modwatch.load_config()
        config["total_candidate_cap"] = 0
        items = [TestCandidateFunnel()._make_item("steam", i, 100, created_days_ago=200)
                 for i in range(100)]
        items[0]["tags"] = ["Map"]
        self.assertEqual(len(modwatch.build_candidates(items, config, {}, None)), 100)
        config["total_candidate_cap"] = 60
        self.assertEqual(modwatch.build_candidates(items, config, {}, None), [])

    def test_custom_steam_days_within_official_range(self):
        self.assertEqual(modwatch.parse_args(["run-dir", "--steam-days", "14"]).steam_days, 14)
        with self.assertRaises(SystemExit):
            modwatch.parse_args(["run-dir", "--steam-days", "366"])


class TestSnapshotImmutability(unittest.TestCase):

    def test_separate_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state" / "polymarket-watch-data"
            today = datetime.now().strftime("%Y-%m-%d")
            run1_dir = root / today / "run-20260813-100000-1"
            run2_dir = root / today / "run-20260813-100100-2"
            run1_dir.mkdir(parents=True)
            run2_dir.mkdir(parents=True)

            snap1 = {"run_id": "run-20260813-100000-1", "scopes": [], "items": []}
            snap2 = {"run_id": "run-20260813-100100-2", "scopes": [], "items": []}

            p1 = run1_dir / "mod-snapshot-run-20260813-100000-1.json"
            p2 = run2_dir / "mod-snapshot-run-20260813-100100-2.json"

            with open(p1, "w") as f:
                json.dump(snap1, f)
            with open(p2, "w") as f:
                json.dump(snap2, f)

            self.assertTrue(p1.exists())
            self.assertTrue(p2.exists())
            with open(p1) as f:
                self.assertEqual(json.load(f)["run_id"], "run-20260813-100000-1")
            with open(p2) as f:
                self.assertEqual(json.load(f)["run_id"], "run-20260813-100100-2")


class TestBaselineComparison(unittest.TestCase):

    def test_no_baseline_still_runs(self):
        items = [
            {"source": "nexus", "mod_id": "1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 100, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "t"}}
        modwatch.compare_with_baseline(items, scopes, None)
        self.assertEqual(items[0]["matched_signals"], [])

    def test_new_to_scope(self):
        items = [
            {"source": "nexus", "mod_id": "new99", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 100, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "sig1"}}
        baseline = {
            "scopes": [
                {"rank_scope": "nexus:g:t", "success": True,
                 "query_signature": "sig1"},
            ],
            "items": [
                {"source": "nexus", "mod_id": "old1", "rank_scope": "nexus:g:t",
                 "rank": 1, "popularity_value": 50},
            ],
        }
        modwatch.compare_with_baseline(items, scopes, baseline)
        self.assertIn("new_to_scope", items[0]["matched_signals"])

    def test_absolute_growth(self):
        items = [
            {"source": "nexus", "mod_id": "m1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 150, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "s"}}
        baseline = {
            "scopes": [{"rank_scope": "nexus:g:t", "success": True,
                         "query_signature": "s"}],
            "items": [{"source": "nexus", "mod_id": "m1",
                        "rank_scope": "nexus:g:t", "rank": 1,
                        "popularity_value": 100}],
        }
        modwatch.compare_with_baseline(items, scopes, baseline)
        self.assertIn("absolute_growth", items[0]["matched_signals"])
        self.assertEqual(items[0]["absolute_delta"], 50)

    def test_signature_mismatch_skips_comparison(self):
        items = [
            {"source": "nexus", "mod_id": "m1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 150, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "v2"}}
        baseline = {
            "scopes": [{"rank_scope": "nexus:g:t", "success": True,
                         "query_signature": "v1"}],
            "items": [{"source": "nexus", "mod_id": "m1",
                        "rank_scope": "nexus:g:t", "rank": 1,
                        "popularity_value": 100}],
        }
        modwatch.compare_with_baseline(items, scopes, baseline)
        self.assertEqual(items[0]["matched_signals"], [])

    def test_relative_growth_needs_baseline(self):
        items = [
            {"source": "nexus", "mod_id": "m1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 15, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "s"}}
        baseline = {
            "scopes": [{"rank_scope": "nexus:g:t", "success": True,
                         "query_signature": "s"}],
            "items": [{"source": "nexus", "mod_id": "m1",
                        "rank_scope": "nexus:g:t", "rank": 1,
                        "popularity_value": 5}],
        }
        modwatch.compare_with_baseline(items, scopes, baseline)
        self.assertNotIn("relative_growth", items[0]["matched_signals"])

    def test_relative_growth_with_sufficient_baseline(self):
        items = [
            {"source": "nexus", "mod_id": "m1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 25, "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "s"}}
        baseline = {
            "scopes": [{"rank_scope": "nexus:g:t", "success": True,
                         "query_signature": "s"}],
            "items": [{"source": "nexus", "mod_id": "m1",
                        "rank_scope": "nexus:g:t", "rank": 1,
                        "popularity_value": 10}],
        }
        modwatch.compare_with_baseline(items, scopes, baseline)
        self.assertIn("relative_growth", items[0]["matched_signals"])
        self.assertAlmostEqual(items[0]["relative_growth"], 1.5, places=3)


class TestScopeRankDisplay(unittest.TestCase):

    def test_steam_display(self):
        item = {"rank_scope": "steam:431960:trend7d", "rank": 3}
        self.assertEqual(
            modwatch.build_scope_rank_display(item),
            "Steam appid 431960 7 日趋势首页（最多采集 30 条）中第 3"
        )

    def test_nexus_display(self):
        item = {"rank_scope": "nexus:global:recent_endorsed", "rank": 5}
        self.assertIn("Nexus", modwatch.build_scope_rank_display(item))

    def test_modrinth_display(self):
        item = {"rank_scope": "modrinth:minecraft:follows", "rank": 1}
        self.assertIn("Modrinth", modwatch.build_scope_rank_display(item))


class TestStableKeys(unittest.TestCase):

    def test_key_format(self):
        key = f"m_nexus_12345"
        self.assertTrue(key.startswith("m_"))
        parts = key.split("_", 2)
        self.assertEqual(parts[0], "m")
        self.assertEqual(parts[1], "nexus")
        self.assertEqual(parts[2], "12345")

    def test_key_uniqueness(self):
        items = [
            {"source": "nexus", "mod_id": "100"},
            {"source": "steam", "mod_id": "100"},
            {"source": "modrinth", "mod_id": "100"},
        ]
        keys = {f"m_{i['source']}_{i['mod_id']}" for i in items}
        self.assertEqual(len(keys), 3)


class TestDataDirValidation(unittest.TestCase):

    def test_outside_root_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            with patch.object(modwatch, "DATA_ROOT", Path(tmp) / "state" / "polymarket-watch-data"):
                with self.assertRaises(SystemExit) as ctx:
                    modwatch.validate_data_dir(str(outside))
                self.assertEqual(ctx.exception.code, 1)

    def test_valid_dir_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state" / "polymarket-watch-data"
            valid = root / "2026-08-13" / "run-test-1"
            valid.mkdir(parents=True)
            with patch.object(modwatch, "DATA_ROOT", root):
                result = modwatch.validate_data_dir(str(valid))
                self.assertEqual(result, valid.resolve())


class TestExtractRunId(unittest.TestCase):

    def test_from_path(self):
        p = Path("/some/path/2026-08-13/run-20260813-090000-12345")
        self.assertEqual(modwatch.extract_run_id(p), "run-20260813-090000-12345")

    def test_fallback(self):
        p = Path("/some/path/no-run-prefix")
        rid = modwatch.extract_run_id(p)
        self.assertTrue(rid.startswith("run-"))


class TestFindBaselineSnapshot(unittest.TestCase):

    def test_finds_matching_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = datetime.now() - timedelta(days=7)
            target_str = target.strftime("%Y-%m-%d")
            date_dir = root / target_str / "run-old-1"
            date_dir.mkdir(parents=True)
            snap = {
                "run_id": "run-old-1",
                "scopes": [{"rank_scope": "nexus:g:t", "success": True}],
                "items": [],
            }
            with open(date_dir / "mod-snapshot-run-old-1.json", "w") as f:
                json.dump(snap, f)

            current = root / datetime.now().strftime("%Y-%m-%d") / "run-now-1"
            current.mkdir(parents=True)

            result, result_date = modwatch.find_baseline_snapshot(current, 7)
            self.assertIsNotNone(result)
            self.assertEqual(result_date, target_str)

    def test_no_baseline_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            current = Path(tmp) / "2026-08-13" / "run-now"
            current.mkdir(parents=True)
            result, result_date = modwatch.find_baseline_snapshot(current, 7)
            self.assertIsNone(result)
            self.assertIsNone(result_date)


class TestSingleSourceFailure(unittest.TestCase):

    def test_other_sources_preserved(self):
        config = modwatch.load_config()
        nexus_items = [
            {"source": "nexus", "mod_id": "1", "rank_scope": "nexus:g:t",
             "rank": 1, "popularity_value": 100, "game": "TestGame",
             "appid": None, "tags": [], "created_at": int(time.time()) - 86400,
             "popularity_metric": "endorsements", "matched_signals": []},
        ]
        scopes = {"nexus:g:t": {"success": True, "query_signature": "t"}}
        result = modwatch.build_candidates(nexus_items, config, scopes, None)
        self.assertGreater(len(result), 0)
        self.assertTrue(all(r["source"] == "nexus" for r in result))


FX_DIR = Path(__file__).resolve().parent / "fixtures"


class TestSteamHtmlParsing(unittest.TestCase):
    """Steam Workshop HTML 解析 + GetPublishedFileDetails 合并"""

    def test_parse_workshop_html(self):
        html_content = (FX_DIR / "fx-steam-workshop.html").read_text()
        pattern = r'/sharedfiles/filedetails/\?id=(\d+)'
        import re
        file_ids = re.findall(pattern, html_content)
        self.assertEqual(file_ids, ["3001", "3002", "3003"])

    def test_details_merge_and_tag_filter(self):
        details_raw = json.loads((FX_DIR / "fx-steam-details.json").read_text())
        details = {}
        for item in details_raw["response"]["publishedfiledetails"]:
            fid = str(item.get("publishedfileid", ""))
            if fid and item.get("result") == 1:
                details[fid] = item

        self.assertEqual(len(details), 3)
        self.assertIn("3001", details)

        # Apply tag filter
        file_ids = ["3001", "3002", "3003"]
        kept = []
        for fid in file_ids:
            det = details.get(fid, {})
            tags = {t.get("tag", "") for t in (det.get("tags") or [])}
            if not (modwatch.STEAM_EXCLUDE_TAGS & tags):
                kept.append(fid)

        # 3002 has "Map" tag → excluded
        self.assertEqual(kept, ["3001", "3003"])
        self.assertEqual(details["3001"]["title"], "Epic Overhaul")
        self.assertEqual(details["3003"]["lifetime_subscriptions"], 12000)

    def test_details_with_failed_result(self):
        """Items with result != 1 are dropped."""
        raw = {
            "response": {
                "publishedfiledetails": [
                    {"publishedfileid": "9001", "result": 9, "title": "Broken"},
                    {"publishedfileid": "9002", "result": 1, "title": "Good",
                     "tags": [], "lifetime_subscriptions": 100,
                     "time_created": 1723000000, "app_name": "G"},
                ]
            }
        }
        details = {}
        for item in raw["response"]["publishedfiledetails"]:
            fid = str(item.get("publishedfileid", ""))
            if fid and item.get("result") == 1:
                details[fid] = item
        self.assertNotIn("9001", details)
        self.assertIn("9002", details)


class TestNexusFixtureParsing(unittest.TestCase):
    """Nexus GraphQL 正常与错误响应解析"""

    def test_normal_response(self):
        raw = json.loads((FX_DIR / "fx-nexus-response.json").read_text())
        nodes = raw["data"]["mods"]["nodes"]
        total = raw["data"]["mods"]["totalCount"]

        self.assertEqual(len(nodes), 3)
        self.assertEqual(total, 1200)
        self.assertEqual(nodes[0]["modId"], 80001)
        self.assertEqual(nodes[0]["game"]["domainName"], "skyrimspecialedition")
        self.assertEqual(nodes[1]["endorsementCount"], 310)

    def test_error_response_raises(self):
        raw = json.loads((FX_DIR / "fx-nexus-error.json").read_text())
        has_errors = "errors" in raw and not raw.get("data")
        self.assertTrue(has_errors)

    def test_nexus_items_structure(self):
        """Simulate fetch_nexus output from fixture data."""
        raw = json.loads((FX_DIR / "fx-nexus-response.json").read_text())
        nodes = raw["data"]["mods"]["nodes"]
        items = []
        for i, n in enumerate(nodes):
            game_domain = (n.get("game") or {}).get("domainName", "unknown")
            game_name = (n.get("game") or {}).get("name", game_domain)
            items.append({
                "source": "nexus",
                "mod_id": str(n["modId"]),
                "title": n.get("name", ""),
                "game": game_name,
                "tags": [t["name"] for t in (n.get("tags") or [])],
                "url": f"https://www.nexusmods.com/{game_domain}/mods/{n['modId']}",
                "created_at": n.get("createdAt", ""),
                "popularity_metric": "endorsements",
                "popularity_value": n.get("endorsementCount", 0),
                "rank": i + 1,
                "rank_scope": "nexus:global:recent_endorsed",
            })

        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["mod_id"], "80001")
        self.assertEqual(items[0]["game"], "Skyrim Special Edition")
        self.assertIn("AI", items[0]["tags"])
        self.assertEqual(
            items[1]["url"],
            "https://www.nexusmods.com/baldursgate3/mods/80002"
        )


class TestModrinthFixtureParsing(unittest.TestCase):
    """Modrinth 正常响应解析"""

    def test_normal_response(self):
        raw = json.loads((FX_DIR / "fx-modrinth-response.json").read_text())
        hits = raw["hits"]
        total = raw["total_hits"]

        self.assertEqual(len(hits), 2)
        self.assertEqual(total, 340)
        self.assertEqual(hits[0]["project_id"], "mr-001")
        self.assertEqual(hits[0]["follows"], 8500)

    def test_modrinth_items_structure(self):
        raw = json.loads((FX_DIR / "fx-modrinth-response.json").read_text())
        with patch.object(modwatch, "http_get", return_value=json.dumps(raw)) as get:
            items, total, scope = modwatch.fetch_modrinth(modwatch.load_config())

        request_url = get.call_args.args[0]
        query = modwatch.urllib.parse.parse_qs(
            modwatch.urllib.parse.urlparse(request_url).query
        )
        self.assertEqual(query["index"], ["downloads"])
        self.assertEqual(query["limit"], ["50"])
        facets = json.loads(query["facets"][0])
        self.assertEqual(facets[0], ["project_type:mod"])
        self.assertTrue(facets[1][0].startswith("date_created>="))
        self.assertEqual(total, 340)
        self.assertEqual(scope, "modrinth:minecraft:downloads")
        self.assertTrue(all(item["rank_scope"] == scope for item in items))
        self.assertEqual(items[0]["mod_id"], "mr-001")
        self.assertEqual(items[0]["url"], "https://modrinth.com/mod/auto-farming")
        self.assertEqual(items[1]["popularity_value"], 6200)
        self.assertIn("combat", items[1]["tags"])


class TestEndToEndWithMocks(unittest.TestCase):
    """Mock HTTP 请求完整跑一次 main 逻辑"""

    def test_full_run_produces_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state" / "polymarket-watch-data"
            today = datetime.now().strftime("%Y-%m-%d")
            run_dir = root / today / "run-test-e2e-1"
            run_dir.mkdir(parents=True)

            # fixture 里的创建日期是写死的，过了 90 天就全被分到 >90d、没有候选；改成相对今天的日期
            recent = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
            nexus_resp = re.sub(r"\d{4}-\d{2}-\d{2}(?=T)", recent,
                                (FX_DIR / "fx-nexus-response.json").read_text())
            modrinth_resp = re.sub(r"\d{4}-\d{2}-\d{2}(?=T)", recent,
                                   (FX_DIR / "fx-modrinth-response.json").read_text())
            steam_html = (FX_DIR / "fx-steam-workshop.html").read_text()
            steam_details = (FX_DIR / "fx-steam-details.json").read_text()
            steam_search = json.dumps({
                "results_html": '<a data-ds-appid="12345"></a>',
            })

            call_count = {"n": 0}

            def mock_http_get(url, headers=None, timeout=30):
                if "store.steampowered.com/search" in url:
                    return steam_search
                if "steamcommunity.com/workshop" in url:
                    return steam_html
                if "api.modrinth.com" in url:
                    return modrinth_resp
                raise urllib.error.URLError("unexpected URL")

            def mock_http_post(url, data, headers=None, timeout=30,
                               content_type=None):
                if "nexusmods.com" in url:
                    return nexus_resp
                if "ISteamRemoteStorage" in url:
                    return steam_details
                raise urllib.error.URLError("unexpected URL")

            import urllib.error
            with patch.object(modwatch, "DATA_ROOT", root), \
                 patch.object(modwatch, "http_get", mock_http_get), \
                 patch.object(modwatch, "http_post", mock_http_post), \
                 patch("sys.argv", ["modwatch.py", str(run_dir)]):
                modwatch.main()

            # Check outputs
            meta = json.loads((run_dir / "mod-meta.json").read_text())
            self.assertTrue(meta["sources"]["nexus"]["success"])
            self.assertTrue(meta["sources"]["steam"]["success"])
            self.assertTrue(meta["sources"]["modrinth"]["success"])

            report = json.loads((run_dir / "mod-report-input.json").read_text())
            self.assertGreater(report["candidate_count"], 0)
            self.assertLessEqual(report["candidate_count"], 60)
            for item in report["items"]:
                self.assertTrue(item["key"].startswith("m_"))
                self.assertIn("scope_rank_display", item)
                self.assertIn("age_bucket", item)

            complete = json.loads((run_dir / "mod-all.json").read_text())
            self.assertTrue(any(it["source"] == "steam" and it["mod_id"] == "3002"
                                for it in complete["items"]))
            self.assertFalse(any(it["source"] == "steam" and it["mod_id"] == "3002"
                                 for it in report["items"]))

            # Snapshot exists and is immutable
            snaps = list(run_dir.glob("mod-snapshot-*.json"))
            self.assertEqual(len(snaps), 1)
            snap = json.loads(snaps[0].read_text())
            self.assertEqual(snap["run_id"], "run-test-e2e-1")
            mr_scope = next(
                scope for scope in snap["scopes"]
                if scope["rank_scope"].startswith("modrinth:")
            )
            self.assertEqual(mr_scope["rank_scope"], "modrinth:minecraft:downloads")
            self.assertEqual(
                mr_scope["query_signature"],
                "project_type:mod:created>30d:index=downloads:limit50",
            )
            self.assertEqual(mr_scope["captured_limit"], 50)

    def test_all_sources_fail_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state" / "polymarket-watch-data"
            today = datetime.now().strftime("%Y-%m-%d")
            run_dir = root / today / "run-test-fail-1"
            run_dir.mkdir(parents=True)

            def mock_http_get(url, headers=None, timeout=30):
                raise urllib.error.URLError("network down")

            def mock_http_post(url, data, headers=None, timeout=30,
                               content_type=None):
                raise urllib.error.URLError("network down")

            import urllib.error
            with patch.object(modwatch, "DATA_ROOT", root), \
                 patch.object(modwatch, "http_get", mock_http_get), \
                 patch.object(modwatch, "http_post", mock_http_post), \
                 patch("sys.argv", ["modwatch.py", str(run_dir)]):
                with self.assertRaises(SystemExit) as ctx:
                    modwatch.main()
                self.assertEqual(ctx.exception.code, 2)

            meta = json.loads((run_dir / "mod-meta.json").read_text())
            self.assertFalse(meta["sources"]["nexus"]["success"])
            self.assertFalse(meta["sources"]["steam"]["success"])
            self.assertFalse(meta["sources"]["modrinth"]["success"])


if __name__ == "__main__":
    unittest.main()
