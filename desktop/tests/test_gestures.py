"""Check the seated rig, including pose continuity and input arbitration."""
from pathlib import Path
import unittest

import numpy as np

from bapet.gestures import CLIP_GROUPS, GESTURES, SOURCES, SeatedGestures
from bapet.models import parse_model


class TestSeatedGestures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        asset = Path(__file__).resolve().parents[2] / "HimariLive/assets/Himari.glb"
        parsed = parse_model(asset)
        cls.model = parsed.model
        cls.idle, cls.walk, *_ = parsed.animations
        cls.baked = cls.model.bake(cls.idle)

    def setUp(self):
        self.g = SeatedGestures.for_model(self.model, self.idle)

    def test_rig_guard(self):
        self.assertIsNone(SeatedGestures.for_model(self.model, self.walk))
        self.assertIsNone(SeatedGestures.for_model(self.model, None))

    def test_wait_and_shuffle(self):
        sequence = []
        for _ in range(len(GESTURES)*3):
            self.g.advance(25., can_start=False)
            self.assertFalse(self.g.active)
            self.g.advance(25., can_start=True)
            sequence.append(self.g.action)
            self.g.advance(10., can_start=True)
            self.assertFalse(self.g.active)
        for i in range(0, len(sequence), len(GESTURES)):
            self.assertEqual(set(sequence[i:i+len(GESTURES)]), set(GESTURES))
        self.assertTrue(all(a != b for a, b in zip(sequence, sequence[1:])))

    def test_hover_requires_dwell_and_exit(self):
        self.g.advance(.3, can_start=True, hover_side=-1)
        self.assertFalse(self.g.active)
        self.g.advance(.4, can_start=True, hover_side=-1)
        self.assertEqual((self.g.action, self.g.side), ('peek', -1))
        self.g.advance(24., can_start=True, hover_side=-1)
        self.g.advance(.9, can_start=True, hover_side=-1)
        self.assertFalse(self.g.active)
        self.g.advance(.1, can_start=True, hover_side=0)
        self.g.advance(.9, can_start=True, hover_side=1)
        self.assertEqual((self.g.action, self.g.side), ('peek', 1))

    def test_animation_loop_and_arm_lengths(self):
        base, _ = self.baked.sample(2.34)
        original = base.copy()
        for key, (_, duration) in GESTURES.items():
            with self.subTest(key=key):
                self.g.begin(key, 1)
                moves = []
                for t in np.linspace(0., duration, 45):
                    self.g.elapsed = t
                    world, cloth = self.g.pose(base, 1.)
                    self.assertTrue(np.isfinite(world).all())
                    self.assertTrue(all(0. <= k <= 1.0001 for k in cloth))
                    moves.append(np.max(abs(world[:, :3, 3] - original[:, :3, 3])))
                    for _, shoulder, elbow, hand, *_ in self.g.arms:
                        def lengths(pose):
                            chain = pose[[shoulder, elbow, hand], :3, 3]
                            return np.linalg.norm(np.diff(chain, axis=0), axis=1)
                        np.testing.assert_allclose(lengths(world), lengths(original), atol=.0001)
                self.assertLess(max(moves[0], moves[-1]), .00001)
                self.assertGreater(max(moves), .04)
                np.testing.assert_array_equal(original, base)

    def test_clip_groups_and_sources(self):
        self.assertCountEqual([name for group in CLIP_GROUPS.values() for name in group],
                              self.model.animation_names)
        self.assertEqual({key: clip.name for key, clip in self.g.clips.items()}, SOURCES)
        self.assertEqual(tuple(GESTURES), self.g.actions)

    def test_moving_idle_keeps_seat_and_hands_stable(self):
        anchors = [i for i, n in enumerate(self.model.nodes) if n.name in ('bone_wheelchair', 'Bip001 Pelvis')]
        self.assertEqual(len(anchors), 2)
        hands = [i for arm in self.g.arms for i in (arm[2], *arm[-1])]
        for key in ('giggle', 'glance', 'idea', 'warm', 'stretch', 'hide'):
            for side, start in ((-1, 0.), (1, 7.25)):
                with self.subTest(key=key, side=side):
                    self.g.begin(key, side)
                    positions = []
                    for t in np.arange(0., GESTURES[key][1], 1/30):
                        self.g.elapsed = t
                        base, _ = self.baked.sample(start + t)
                        world, _ = self.g.pose(base, 1.)
                        np.testing.assert_array_equal(world[anchors], base[anchors])
                        positions.append(world[hands, :3, 3])
                    steps = np.linalg.norm(np.diff(positions, axis=0), axis=2)
                    self.assertLess(steps.max(), .03)

    def test_blanket_follows_hands_and_feet_and_releases(self):
        base, _ = self.baked.sample(4.)
        for key, phase, index in [('tuck', 2., 0), ('hide', 3., 0), ('feet', .89, 1), ('feet', 1.62, 2)]:
            self.g.begin(key)
            self.g.advance(phase, can_start=True)
            world, cloth = self.g.pose(base, 1.)
            self.assertGreater(cloth[index], .9)
            self.g.interrupt()
            self.assertFalse(self.g.active)
            self.assertEqual(self.g.pose(base, 0.)[1], cloth)
            self.assertAlmostEqual(self.g.pose(base, .5)[1][index], cloth[index]*.5)
            self.assertEqual(self.g.pose(base, 1.)[1], (0., 0., 0.))
