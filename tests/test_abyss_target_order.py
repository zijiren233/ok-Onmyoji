import unittest
from itertools import product

from tests._support import requires_ok
from tests.test_abyss_shadows import _fake_task


@requires_ok
class AbyssTargetOrderTest(unittest.TestCase):
    def _task(self, monsters, selection="跨区优先高血量"):
        task = _fake_task()
        task.config.update({"Target Selection": selection, "After Round": "退出", "Low HP Skip": 0})
        task.events = []
        task._ledger_load = lambda: None
        task._close_report_if_open = lambda: None
        task.enter_region = lambda region: task.events.append(("book", region)) or True
        task.wait_assembly = lambda: 'ready'

        def alive(region):
            task.selected = region
            task.events.append(("report", region))
            return [task.CARDS[index] for index in monsters.get(region, {})]

        def fight(card, key, **kwargs):
            task.events.append(("fight", key))
            return "ok", 100

        task._alive_cards = alive
        task._report_card_hp = lambda card: monsters[task.selected][card['idx']]
        task.fight_card = fight
        return task

    def _fights(self, task):
        return [key for kind, key in task.events if kind == "fight"]

    def test_custom_order_from_book_and_on_resume(self):
        order = ["孔雀暗域", "白藏主暗域", "神龙暗域", "黑豹暗域"]
        for resume in (None, ("scene", "黑豹暗域")):
            with self.subTest(resume=resume):
                task = self._task({}, "按卡位")
                task.config["Region Order"] = "孔雀暗域、白藏主 -> 孔雀"
                self.assertTrue(task._hunt_loop(resume))
                self.assertEqual([r for event, r in task.events if event == "report"], order)
                self.assertEqual([r for event, r in task.events if event == "book"],
                                 [order[0]] if resume is None else [])

    def test_regional_order_compares_only_within_same_type_and_region(self):
        task = self._task({"神龙暗域": {0: 100, 3: 45, 4: 70, 5: 50}, "孔雀暗域": {5: 95}},
                          "区内优先高血量")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["神龙暗域#6", "神龙暗域#5", "神龙暗域#4", "神龙暗域#1", "孔雀暗域#6"])

    def test_cross_region_stops_on_eighty_percent_in_current_type(self):
        task = self._task({"孔雀暗域": {0: 100, 5: 79}, "神龙暗域": {5: 80}, "白藏主暗域": {5: 100}})
        task.config["Region Order"] = "孔雀→神龙"
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.events[:4], [("book", "孔雀暗域"), ("report", "孔雀暗域"),
                                          ("report", "神龙暗域"), ("fight", "神龙暗域#6")])
        self.assertEqual(self._fights(task), ["神龙暗域#6", "白藏主暗域#6", "孔雀暗域#1"])

    def test_cross_region_uses_highest_known_hp_or_first_unknown(self):
        task = self._task({"神龙暗域": {3: None, 4: 48}, "孔雀暗域": {3: 71, 4: 71}, "白藏主暗域": {3: None}})
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["孔雀暗域#4", "孔雀暗域#5", "神龙暗域#5", "神龙暗域#4"])

    def test_deferred_card_from_previous_run_is_swept_after_healthy_cards(self):
        task = self._task({"神龙暗域": {0: 95, 5: 10}})
        task.config["Low HP Skip"] = 30
        task._ledger.rec("神龙暗域#6", "boss")["hp"] = 10
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["神龙暗域#1", "神龙暗域#6"])

    def test_report_failure_during_cross_region_search_aborts_before_combat(self):
        task = self._task({"神龙暗域": {5: 70}})
        alive = task._alive_cards
        task._alive_cards = lambda r: None if r == "孔雀暗域" else alive(r)
        self.assertFalse(task._hunt_loop())
        self.assertFalse(self._fights(task))
        self.assertFalse(task._ledger.data["p1_done"])

    def test_activity_end_and_disable_interrupt_cross_region_comparison(self):
        from ok import TaskDisabledException

        for interrupt in ("finish", "disable"):
            with self.subTest(interrupt=interrupt):
                task = self._task({"神龙暗域": {5: 78}, "孔雀暗域": {5: 95}})
                def interrupt_after_read(card):
                    if interrupt == "finish":
                        task._finish = True
                    else:
                        task._enabled = False
                    return 78

                task._report_card_hp = interrupt_after_read
                if interrupt == "finish":
                    self.assertTrue(task._hunt_loop())
                else:
                    with self.assertRaises(TaskDisabledException):
                        task._hunt_loop()
                    self.assertFalse(task._ledger.data["p1_done"])
                self.assertEqual(task.events, [("book", "神龙暗域"), ("report", "神龙暗域")])

    def test_low_hp_in_detail_defers_the_target_even_with_high_report_hp(self):
        task = self._task({"神龙暗域": {5: 100}, "孔雀暗域": {5: 89}})
        task.config["Low HP Skip"] = 30
        calls = []
        def fight(card, key, defer_hp, **kwargs):
            calls.append((key, defer_hp))
            if key == "神龙暗域#6" and defer_hp:
                return "deferred", 10
            return "ok", 100

        task.fight_card = fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(calls, [("神龙暗域#6", True), ("孔雀暗域#6", True), ("神龙暗域#6", False)])

    def test_threshold_bounds_and_legacy_config(self):
        task = _fake_task()
        task.config.pop("Cross Region HP")
        self.assertEqual(task._cross_region_hp(), 80)
        for value, expected in ((None, 80), ("", 80), ("invalid", 80), (float("nan"), 80),
                                (float("inf"), 80), (-10, 0), (0, 0), ("96", 96), (100, 100), (230, 100)):
            with self.subTest(value=value):
                task.config["Cross Region HP"] = value
                self.assertEqual(task._cross_region_hp(), expected)

    def test_settings_follow_the_selected_stage_and_mode(self):
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask
        from types import SimpleNamespace

        task = AbyssShadowsTask(SimpleNamespace(scene=None), None)
        self.assertEqual(task.default_config["Cross Region HP"], 80)
        self.assertIs(task.default_config["Help Low HP First"], False)
        self.assertEqual(task.config_type["Cross Region HP"], {"min": 0, "max": 100})
        cross = task.config_type["Target Selection"]["sub_configs"]
        self.assertEqual(cross, {"跨区优先高血量": ["Cross Region HP"]})
        help_modes = task.config_type["After Round"]["sub_configs"]
        self.assertEqual(set(help_modes), {"帮打", "回打达标", "回打达标后帮打"})
        self.assertTrue(all(children == ["Help Low HP First"] for children in help_modes.values()))

    def test_cross_region_target_matches_reference_over_thresholds_and_hp_combinations(self):
        regions = ("黑豹暗域", "孔雀暗域", "神龙暗域")
        monsters = {region: {} for region in regions}
        task = self._task(monsters)
        def capture(region, card, **kwargs):
            task.events.append(("fight", region))
            task._finish = True

        task._fight_once = capture
        for values in product((None, 0, 79, 80, 100), repeat=3):
            for region, hp in zip(regions, values, strict=True):
                monsters[region][5] = hp
            for threshold in (0, 79, 80, 100):
                with self.subTest(hp=values, threshold=threshold):
                    task.events.clear()
                    task._finish = False
                    task.config["Cross Region HP"] = threshold
                    task._round_visit(regions, True, set(), "boss")
                    high = [i for i, hp in enumerate(values) if hp is not None and hp >= threshold]
                    known = [hp for hp in values if hp is not None]
                    best = high[0] if high else values.index(max(known, default=None))
                    stops_after = high[0] + 1 if high else len(regions)
                    self.assertEqual(task.events, [("report", r) for r in regions[:stops_after]]
                                     + [("fight", regions[best])])

    def test_help_order_matches_reference_including_caps_and_unknown_hp(self):
        region = "神龙暗域"
        task = _fake_task()
        task.config.update({"Help Low HP First": True, "Refight Cap": 1})
        task._ledger.fought(f"{region}#5", "general", 30, reward=True)
        task._ledger.close_type("elite", 6)
        # 直接按索引列出各级别，检验实际调度在名额用尽时仍可帮打。
        for hp in product((None, 0, 50, 100), repeat=3):
            values = (*hp, 40, 0, 1)
            task._report_card_hp = lambda card: values[card['idx']]
            for skip_elite in (False, True):
                task.config["Elite Tier"] = "不打" if skip_elite else "2档"
                with self.subTest(hp=hp, skip_elite=skip_elite):
                    expected = []
                    if not skip_elite:
                        for value in (0, 50, 100, None):
                            expected.extend(i for i, item in enumerate(hp) if item == value)
                    expected += [3, 5]
                    actual = task._pick_help(task.CARDS[::-1], region)
                    self.assertEqual([card['idx'] for card in actual], expected)

    def test_help_refreshes_remaining_cards_between_fights(self):
        region = "神龙暗域"
        monsters = {region: {0: 20, 1: 50, 2: 70}}
        task = self._task(monsters)
        task.config.update({"Help Low HP First": True, "Refight Cap": 1, "After Round": "帮打"})
        task._ledger.data["p1_done"] = True
        def fight(card, key, **kwargs):
            task.events.append(("fight", key))
            if card['idx'] == 0:
                monsters[region][2] = 5
            return "ok", 100

        task.fight_card = fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), [f"{region}#1", f"{region}#3", f"{region}#2"])
        self.assertEqual(task._ledger.used("elite"), 3)

    def test_legacy_help_uses_slots_without_reading_health(self):
        task = self._task({"孔雀暗域": {0: None, 1: 2}})
        task.config.pop("Help Low HP First")
        task.config.update({"Refight Cap": 1, "After Round": "帮打"})
        task._ledger.data["p1_done"] = True
        task._report_card_hp = lambda card: self.fail("默认帮打不应读取血量")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["孔雀暗域#1", "孔雀暗域#2"])
