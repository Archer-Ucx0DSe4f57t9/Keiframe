import unittest

import numpy as np

from tools.supply_sampling import candidate as c
from tools.supply_sampling.optimize_series import split
from tools.supply_sampling.recorded_series import REGRESSION, SEQUENCE, transition_frames


class SupplySeriesTests(unittest.TestCase):
    def test_state_order_and_split(self):
        self.assertEqual(len(SEQUENCE), 70)
        for start in range(10, 70, 14):
            self.assertEqual(tuple(SEQUENCE[start:start+4]), REGRESSION)
        bright = [{"background": "bright", "state": i+1} for i in range(70)]
        self.assertEqual(sum(split(r) == "development" for r in bright), 29)
        self.assertEqual(sum(split(r) == "bright_holdout" for r in bright), 25)
        self.assertTrue(all(split(dict(r, background="dark")) == "dark_holdout" for r in bright))

    def test_visual_alignment_tracks_drifting_transition_times(self):
        starts = [14]
        for i in range(69):
            starts.append(starts[-1] + (39, 41, 43)[i % 3])
        frames = np.zeros((starts[-1] + 40, 37, 122, 3), np.uint8)
        for i, (a, b) in enumerate(zip(starts, starts[1:]+[len(frames)])):
            x = 22 + 3*(i % 8)
            frames[a:b, 15:27, x:x+2] = 255
        self.assertEqual(transition_frames(frames, 1), starts)

    def test_missing_or_shifted_text_start_rejects_before_classification(self):
        for origin in (None, 1.5, 17):
            self.assertIsNone(c.read_anchored([], origin, None, (3, 8)))


if __name__ == "__main__":
    unittest.main()
