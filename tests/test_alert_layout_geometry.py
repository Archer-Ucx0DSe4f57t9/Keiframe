import unittest

from src.presentation_modules import alert_layout as layout


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.old = layout.legacy_positions({})
        self.data = layout.normalize({})

    def test_nine_anchors_roundtrip_odd_sizes(self):
        for anchor in layout.ANCHORS:
            for screen in ((1920, 1080), (2560, 1440), (3840, 2160), (1441, 901)):
                rect = (220, 150, 173, 41)
                rule = layout.capture(rect, screen, anchor)
                self.assertEqual(layout.place(rule, screen, rect[2:]), rect)
                self.assertEqual(rule["anchor_mode"], "manual")

    def test_right_margin_and_temporary_clamp(self):
        rule = layout.capture((1800, 40, 90, 32), (1920, 1080))
        self.assertEqual(rule, layout.position("top_right", -30, 40))
        self.assertEqual(layout.place(rule, (2560, 1440), (90, 32)), (2440, 40, 90, 32))
        self.assertEqual(layout.place(rule, (120, 50), (100, 32))[:2], (0, 18))
        self.assertEqual(layout.place(rule, (3840, 2160), (100, 32))[:2], (3710, 40))

    def test_legacy_unknown_and_invalid_entries(self):
        old = layout.legacy_positions({"TOAST_OFFSET_X": 3240, "TOAST_OFFSET_Y": 2010})
        self.assertEqual(layout.rule_for(self.data, old, "map"), layout.position("top_left", 3240, 2010))
        self.assertEqual(layout.normalize({"version": 2}), self.data)
        raw = layout.defaults()
        raw["positions"]["map"]["dx"] = True
        raw["positions"]["mutator"]["anchor"] = []
        raw["follow"].update(artifact="map", enemy_composition=None)
        result = layout.normalize(raw)
        self.assertEqual(set(result["positions"]), {"common", "supply"})
        self.assertEqual(result["follow"], layout.FOLLOW)
        raw["positions"]["common"]["dx"] = 4
        self.assertEqual(result["positions"]["common"]["dx"], 0)

    def test_bottom_stack_grows_up_and_collapses(self):
        self.data["positions"]["common"] = layout.position("bottom_right", -30, -40)
        rows = [layout.Row(s, "", w, h) for s, w, h in (
            ("map_variant", 120, 40), ("artifact", 90, 50), ("enemy_composition", 250, 36))]
        groups, rects = layout.arrange(rows, self.data, self.old, (1920, 1080))
        self.assertEqual(groups["common"], (1640, 914, 250, 126))
        self.assertEqual(rects[rows[0].key], (1770, 1000, 120, 40))
        self.assertEqual(rects[rows[1].key], (1800, 950, 90, 50))
        self.assertEqual(rects[rows[2].key], (1640, 914, 250, 36))
        _, rects = layout.arrange(rows[1:], self.data, self.old, (1920, 1080))
        self.assertEqual(rects[rows[1].key][1], 990)

    def test_countdown_split_and_fixed_mutator_slots(self):
        rows = [layout.Row("countdown", "custom_cd_3", 90, 32),
                layout.Row("map", "map_event_2", 80, 32),
                layout.Row("mutator", "A", 80, 32, 2)]
        _, rects = layout.arrange(rows, self.data, self.old, (1920, 1080))
        self.assertEqual(rects[rows[0].key][1], 572)
        self.assertEqual(rects[rows[2].key][1], 388)
        self.data["follow"]["countdown"] = None
        self.data["positions"]["countdown"] = layout.position("top", 0, 14)
        _, rects = layout.arrange(rows, self.data, self.old, (1920, 1080))
        self.assertEqual(rects[rows[0].key][:2], (915, 14))
        self.assertEqual(rects[rows[1].key][:2], (19, 540))
