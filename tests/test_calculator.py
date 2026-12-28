import unittest

from silent_execution.calculator import CalculationError, calculate


class TestCalculator(unittest.TestCase):
    def test_calculations(self):
        cases = {
            "2+3*4": "14", "(2+3)×4": "20", "7÷2": "3.5", "0.1+0.2": "0.3", "1/3*3": "1",
            "200*15%": "30", "2^10": "1024", "-3−2": "-5", "007+1": "8", "10.05*100": "1005",
            "1000000*1000000": "1000000000000", "0*5": "0", "0.00": "0",
        }
        for expression, expected in cases.items():
            with self.subTest(expression):
                self.assertEqual(calculate(expression), expected)

    def test_rejected_inputs(self):
        for expression in ("", "2+", "1/0", "0^-1", "5//2", "(1", "1 2", "9^9^9", "(-1)^0.5", "1,5",
                           "__import__('os')", "abs(1)", "2(3)", "()", "1" * 121):
            with self.subTest(expression), self.assertRaises(CalculationError):
                calculate(expression)


if __name__ == "__main__":
    unittest.main()
