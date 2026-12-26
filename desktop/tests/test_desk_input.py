import unittest

from HimariLive.desk_input import HandActivity, KEYBOARD, MOUSE


class HandActivityTests(unittest.TestCase):
    def test_pauses_keep_last_device(self):
        hand = HandActivity()
        self.assertEqual(hand.state(0), (0, 0, False))
        hand.event(MOUSE, 1)
        self.assertEqual(hand.state(1), (0, 2, True))
        for seconds in (.1, .86, 1, 10, 300, 3600):
            self.assertEqual(hand.state(1 + seconds), (0, 0, True))
        hand.event(MOUSE, 3602)
        self.assertEqual(hand.state(3602), (0, 2, True))
        hand.event(KEYBOARD, 3603)
        self.assertEqual(hand.state(3603), (1, 1, False))
        self.assertEqual(hand.state(7200), (1, 0, False))
        hand.event(MOUSE, 7201)
        self.assertEqual(hand.state(7201), (1, 2, True))

    def test_last_event_wins_within_one_frame(self):
        hand = HandActivity()
        hand.event(KEYBOARD, 1)
        hand.event(MOUSE, 1.002)
        self.assertTrue(hand.state(1.003)[2])
        hand.event(KEYBOARD, 1.004)
        self.assertEqual(hand.state(1.005), (2, 1, False))
        hand.event(KEYBOARD, 1.006)
        self.assertEqual(hand.state(1.007), (2, 1, False))
        hand.event(MOUSE, 1.008)
        self.assertEqual(hand.state(1.009), (2, 2, True))
        self.assertEqual(hand.state(600), (2, 0, True))
