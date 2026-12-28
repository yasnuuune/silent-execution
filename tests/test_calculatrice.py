import unittest

from silent_execution.calculatrice import ErreurCalcul, calculer


class TestCalculatrice(unittest.TestCase):
    def test_calculs(self):
        cas = {
            "2+3*4": "14", "(2+3)×4": "20", "7÷2": "3.5", "0,1+0,2": "0.3", "1/3*3": "1",
            "200*15%": "30", "2^10": "1024", "-3−2": "-5", "007+1": "8", "10.05*100": "1005",
            "1000000*1000000": "1000000000000", "0*5": "0", "0.00": "0",
        }
        for expression, attendu in cas.items():
            with self.subTest(expression):
                self.assertEqual(calculer(expression), attendu)

    def test_entrees_refusees(self):
        for expression in ("", "2+", "1/0", "0^-1", "5//2", "(1", "1 2", "9^9^9", "(-1)^0,5",
                           "__import__('os')", "abs(1)", "2(3)", "()", "1" * 121):
            with self.subTest(expression), self.assertRaises(ErreurCalcul):
                calculer(expression)


if __name__ == "__main__":
    unittest.main()
