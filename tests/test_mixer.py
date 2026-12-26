import unittest
from app.audio.mixer import mix_blocks, apply_gain, apply_pan

class TestMixer(unittest.TestCase):
    def test_apply_gain(self):
        samples = [0.1, 0.2, 0.3]
        # Unity gain
        self.assertEqual(apply_gain(samples, 1.0), [0.1, 0.2, 0.3])
        # Half gain
        self.assertEqual(apply_gain(samples, 0.5), [0.05, 0.1, 0.15])
        # Zero gain
        self.assertEqual(apply_gain(samples, 0.0), [0.0, 0.0, 0.0])

    def test_apply_pan(self):
        samples = [0.5, 0.5, 0.5, 0.5] # L=0.5, R=0.5
        
        # Center (0.0) -> L_gain=0.707, R_gain=0.707
        result = apply_pan(samples, 0.0)
        expected = [0.5 * 0.70710678, 0.5 * 0.70710678, 0.5 * 0.70710678, 0.5 * 0.70710678]
        for r, e in zip(result, expected):
            self.assertAlmostEqual(r, e, places=6)
            
        # Hard-left (-1.0) -> L_gain=1.0, R_gain=0.0
        result = apply_pan(samples, -1.0)
        # Check L values are 0.5, R values are near 0.0
        self.assertAlmostEqual(result[0], 0.5)
        self.assertAlmostEqual(result[1], 0.0, places=7)
        self.assertAlmostEqual(result[2], 0.5)
        self.assertAlmostEqual(result[3], 0.0, places=7)
        
        # Hard-right (1.0) -> L_gain=0.0, R_gain=1.0
        result = apply_pan(samples, 1.0)
        self.assertAlmostEqual(result[0], 0.0, places=7)
        self.assertAlmostEqual(result[1], 0.5)
        self.assertAlmostEqual(result[2], 0.0, places=7)
        self.assertAlmostEqual(result[3], 0.5)

        # Invalid pan
        with self.assertRaises(ValueError):
            apply_pan(samples, 1.1)
        
        # Odd length
        with self.assertRaises(ValueError):
            apply_pan([0.1, 0.2, 0.3], 0.0)

    def test_silence(self):
        blocks = [[0.0, 0.0], [0.0, 0.0]]
        self.assertEqual(mix_blocks(blocks), [0.0, 0.0])

    def test_two_source_addition(self):
        blocks = [[0.1, 0.2], [0.3, 0.4]]
        result = mix_blocks(blocks)
        expected = [0.4, 0.6]
        for r, e in zip(result, expected):
            self.assertAlmostEqual(r, e, places=7)

    def test_incompatible_lengths(self):
        blocks = [[0.1], [0.1, 0.2]]
        with self.assertRaises(ValueError):
            mix_blocks(blocks)

if __name__ == '__main__':
    unittest.main()
