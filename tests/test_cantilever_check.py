import unittest
from aerostudio import cantilever_check as check


class CantileverCheckTests(unittest.TestCase):
    def test_held_out_result(self):
        result = check.held_out_check()
        self.assertAlmostEqual(result.predicted_mm, 2.4707, places=3)
        self.assertEqual(result.measured_mm, 4.77)
        self.assertAlmostEqual(result.error_percent, -48.202, places=2)

    def test_laminate_modulus(self):
        self.assertAlmostEqual(
            check.equivalent_modulus_pa() / 1e9, 2.180220625, places=6
        )


if __name__ == "__main__":
    unittest.main()
