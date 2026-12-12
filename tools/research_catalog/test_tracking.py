import os
from pathlib import Path
import tempfile
import unittest

from src.db.research_icon_catalog import ResearchCatalog, ResearchEntry
from src.event_managers_and_notifiers.research_tracker import ResearchTracker
from src.game_readers.research_queue_reader import QueueObservation
from tools.research_catalog.recording_fixtures import build_catalog
from tools.research_catalog.replay import Replay


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker = ResearchTracker()
        self.first, self.second, self.third = [
            ResearchEntry("锻炉", name, seconds, name.encode())
            for name, seconds in (("A", 60), ("B", 10), ("C", 15))
        ]
        self.ring = frozenset(range(30))

    def observe(self, now, slots, progress, ring=None):
        obs = QueueObservation(b"title", slots, progress, self.ring if ring is None else ring)
        self.tracker.update(now, obs)
        return self.tracker.update(now, obs)

    def test_game_clock_pause_unknown_and_calibration(self):
        self.observe(20, (self.first, self.second), 0.5)
        for now in (21, 21, 49):
            self.assertEqual(self.tracker.update(now, None), ((self.first, 50),))
        self.assertEqual(self.tracker.update(51, None), ((self.second, 60),))
        self.assertEqual(self.observe(51, (self.second,), 0.6), ((self.second, 55),))
        self.assertFalse(self.tracker.update(55, None))
        self.observe(100, (self.first, None, self.third), 0)
        self.assertFalse(self.tracker.update(161, None))

    def test_full_snapshot_and_conservative_idle(self):
        self.observe(0, (self.first, self.second, self.third), 0)
        self.observe(2, (self.first, self.third), 0.03)
        self.assertEqual(self.tracker.tracks[0].end, 60)
        self.assertEqual(self.observe(3, (self.third,), 0), ((self.third, 18),))
        self.assertEqual(self.tracker.update(4, None), ((self.third, 18),))
        self.assertEqual(self.observe(5, (), None, frozenset(range(40, 80))), ((self.third, 18),))
        self.observe(6, (self.third,), 0.2)
        self.assertFalse(self.observe(7, (), None))

    def test_visible_head_blocks_early_prediction(self):
        self.observe(0, (self.first, self.second), 0)
        self.assertEqual(self.observe(61, (self.first, self.second), 1)[0][0], self.first)
        self.assertEqual(self.observe(62, (self.second,), 0)[0][0], self.second)
        self.assertFalse(self.tracker.update(0, None))

    def test_confirmed_idle_on_return_and_single_bad_frame(self):
        self.observe(0, (self.first,), 0)
        self.tracker.update(3, None)
        idle = QueueObservation(b"title", (), None, self.ring)
        self.assertTrue(self.tracker.update(4, idle))
        self.tracker.update(5, None)
        self.assertFalse(self.observe(6, (), None))


@unittest.skipUnless(os.environ.get("SC2_RECORDINGS_DIR"), "未指定外部录像目录")
class RecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SC2_RECORDINGS_DIR"])
        with tempfile.TemporaryDirectory() as folder:
            cls.entries = build_catalog(cls.root, Path(folder) / "reference.sc2icons").entries()

    def run_clip(self, tag, seed=None):
        replay = Replay(next(self.root.glob(f"*_{tag}.mp4")), self.entries)
        if seed is not None:
            obs = QueueObservation(b"other", (seed,), 0, frozenset())
            replay.tracker.update(0, obs)
            replay.tracker.update(0, obs)
        history = []
        try:
            while True:
                packet = replay.step()
                if packet is None:
                    break
                _, second, active = packet
                history.append((second, {
                    entry.building: (tuple(item.name if item else None for item in track.slots), end)
                    for (entry, end), track in zip(active, replay.tracker.tracks)
                }))
        finally:
            replay.close()
        return history

    def test_five_slots_parallel_and_cancel_last(self):
        frames = self.run_clip("233616")
        self.assertEqual(len(frames[14][1]["科技实验室"][0]), 5)
        self.assertEqual(set(frames[32][1]), {"科技实验室", "军械库"})
        self.assertEqual(len(frames[57][1]["科技实验室"][0]), 2)
        self.assertEqual(set(frames[-1][1]), {"军械库"})

    def test_middle_and_head_cancel_hidden_promotion(self):
        frames = self.run_clip("000905")
        for number, slots in ((36, ("A", "B", "C", "D")), (72, ("A", "B", "D")),
                              (112, ("B", "D")), (208, ("B", "D")), (348, ("D",)),
                              (360, ("D",))):
            self.assertEqual(frames[number][1]["机械研究所"][0], slots)
        self.assertEqual(set(frames[208][1]), {"机械研究所", "锻炉"})
        second, state = frames[360]
        self.assertLess(state["机械研究所"][1] - second, 60)

    def test_known_durations_and_nonresearch_selections(self):
        frames = self.run_clip("002040")
        self.assertEqual(frames[20][1]["锻炉"][0], ("橙色60", "蓝色10"))
        self.assertTrue(all(set(state) <= {"锻炉", "舰队航标"} for _, state in frames))
        self.assertEqual(set(frames[158][1]), {"锻炉", "舰队航标"})
        changes = []
        previous = None
        for second, state in frames:
            head = state["锻炉"][0][0] if "锻炉" in state else None
            if previous != head:
                changes.append((head, second))
                previous = head
        self.assertEqual([name for name, _ in changes], ["橙色60", "蓝色10", None])
        for (_, second), expected in zip(changes, (2, 62, 72)):
            self.assertLessEqual(abs(second - expected), 1)

    def test_multiselect_never_starts_research(self):
        for tag in ("002239", "002503"):
            self.assertFalse(any(state for _, state in self.run_clip(tag)))
            seed = next(entry for entry in self.entries if entry.name == "橙色60")
            for _, state in self.run_clip(tag, seed):
                self.assertEqual(state, {"锻炉": (("橙色60",), 60)})

    @unittest.skipUnless(os.environ.get("SC2_RESEARCH_CATALOG"), "未指定工程站录入图库")
    def test_infected_engineering_bay_catalog(self):
        entries = ResearchCatalog.read_entries(os.environ["SC2_RESEARCH_CATALOG"])
        replay = Replay(next(self.root.glob("*_235546.mp4")), entries)
        checkpoints = {
            48: ("步兵武器1", "步兵护甲1", "再生型钢板", "钙化装甲"),
            80: ("步兵武器1", "步兵护甲1", "钙化装甲"),
            132: ("步兵护甲1", "钙化装甲"),
        }
        try:
            for number in range(182):
                _, second, active = replay.step()
                if number in checkpoints:
                    self.assertEqual(len(active), 1)
                    track, = replay.tracker.tracks
                    self.assertEqual(tuple(item.name for item in track.slots), checkpoints[number])
                    self.assertEqual(track.slots[0].building, "被感染的工程站")
                    remaining = track.end - second
                    self.assertLessEqual(abs(remaining - {48: 156, 80: 150, 132: 159}[number]), 1)
        finally:
            replay.close()
