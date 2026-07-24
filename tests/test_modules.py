import unittest

from ux_agent.services.accessibility import normalize_level


class ModuleTests(unittest.TestCase):
    def test_normalize_level_returns_standard_values(self) -> None:
        self.assertEqual(normalize_level("aa"), "AA")
        self.assertEqual(normalize_level("AAA"), "AAA")
        self.assertEqual(normalize_level("A"), "A")


if __name__ == "__main__":
    unittest.main()
