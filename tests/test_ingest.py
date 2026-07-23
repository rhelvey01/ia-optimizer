import unittest
from pathlib import Path

from ux_agent.services.ingest import classify_template, ingest_screaming_frog

ASSET = Path(__file__).resolve().parents[1] / "assets" / "Pearl River Resort live site crawl 7.16.26.xlsx"


class ClassifyTests(unittest.TestCase):
    def test_classify_template(self) -> None:
        self.assertEqual(classify_template("https://h.com/", "Home"), "home")
        self.assertEqual(classify_template("https://h.com/dining/steakhouse", None), "dining")
        self.assertEqual(classify_template("https://h.com/gaming/sportsbook", None), "booking-entry")
        self.assertEqual(classify_template("https://h.com/silver-star/rooms", None), "room-detail")
        self.assertEqual(classify_template("https://h.com/misc", None), "other")


@unittest.skipUnless(ASSET.exists(), "sample Screaming Frog export not present")
class IngestScreamingFrogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.result = ingest_screaming_frog(ASSET)

    def test_parses_all_rows(self) -> None:
        self.assertEqual(len(self.result["pages"]), 44)
        self.assertEqual(self.result["domain"], "www.pearlriverresort.com")

    def test_page_record_shape(self) -> None:
        home = next(p for p in self.result["pages"] if p["template"] == "home")
        self.assertEqual(home["status"], 200)
        self.assertTrue(home["facts"]["title"])
        self.assertGreater(home["facts"]["content"]["word_count"], 0)
        self.assertEqual(home["facts"]["seo"]["indexability"], "Indexable")

    def test_missing_h1_signal_is_captured(self) -> None:
        # 14 of 44 pages have no H1 in this export — a real, rule-able signal.
        no_h1 = sum(
            1 for p in self.result["pages"]
            if not any(h["level"] == 1 for h in p["facts"]["headings"])
        )
        self.assertEqual(no_h1, 14)


if __name__ == "__main__":
    unittest.main()
