import json
import unittest
from pathlib import Path

from ux_agent.services.extract import extract_facts, extract_internal_links, normalize_url
from ux_agent.services.crawler import classify_template, select_sample
from ux_agent.services.fetch_driver import _looks_like_challenge, _looks_like_empty_shell

FIXTURE = """
<!DOCTYPE html>
<html lang="en">
<head>
  <title>Golden Moon Hotel | Pearl River Resort</title>
  <meta name="description" content="Stay at Golden Moon Hotel.">
  <meta name="robots" content="index, follow">
  <link rel="canonical" href="/hotels/golden-moon">
  <meta property="og:title" content="Golden Moon Hotel">
  <script type="application/ld+json">{"@context":"https://schema.org","@type":"Hotel"}</script>
</head>
<body>
  <h1>Golden Moon Hotel</h1>
  <a href="/rooms">Rooms</a>
  <a href="https://external.com">External</a>
  <a href="#">Empty</a>
  <a href="javascript:void(0)">JS</a>
  <a href="/book">Check Availability</a>
  <img src="a.jpg" alt="room"><img src="b.jpg" loading="lazy">
  <form><input type="text"><input type="submit"></form>
  <p>Call (601) 555-1234 about our cancellation policy.</p>
  <a href="/privacy">Privacy Policy</a>
  <script src="/wp-content/x.js"></script>
</body></html>
"""

BASE = "https://www.pearlriverresort.com/hotels/golden-moon"


class ExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.facts = extract_facts(BASE, FIXTURE, fetch_ms=100.0)

    def test_link_classification(self) -> None:
        links = self.facts["links"]
        self.assertEqual(links["internal"], 3)  # /rooms, /book, /privacy
        self.assertEqual(links["external"], 1)
        self.assertEqual(links["empty"], 1)
        self.assertEqual(links["javascript"], 1)

    def test_cta_and_images_and_trust(self) -> None:
        self.assertTrue(self.facts["cta"]["detected"])
        self.assertEqual(self.facts["cta"]["examples"], ["Check Availability"])
        self.assertEqual(self.facts["images"]["missing_alt"], 1)
        self.assertEqual(self.facts["images"]["lazy_loaded"], 1)
        self.assertTrue(self.facts["contact_signals"]["phone_present"])
        self.assertTrue(self.facts["trust_signals"]["cancellation_policy"])
        self.assertIn("WordPress", self.facts["tech_fingerprint"])
        self.assertEqual(self.facts["json_ld_types"], ["Hotel"])

    def test_canonical_is_absolutized(self) -> None:
        self.assertEqual(self.facts["canonical"], "https://www.pearlriverresort.com/hotels/golden-moon")

    def test_internal_links_normalized_and_same_host(self) -> None:
        links = extract_internal_links(BASE, FIXTURE)
        self.assertIn("https://www.pearlriverresort.com/rooms", links)
        self.assertNotIn("https://external.com", links)


class NormalizeTests(unittest.TestCase):
    def test_root_and_trailing_slash(self) -> None:
        self.assertEqual(normalize_url("https://host"), "https://host/")
        self.assertEqual(normalize_url("https://host/"), "https://host/")
        self.assertEqual(normalize_url("https://host/x/"), "https://host/x")
        self.assertEqual(normalize_url("https://host/x#f"), "https://host/x")


class ClassifyAndSampleTests(unittest.TestCase):
    def test_classify_template(self) -> None:
        self.assertEqual(classify_template("https://h.com/", "Home"), "home")
        self.assertEqual(classify_template("https://h.com/offers/spring", None), "offers")
        self.assertEqual(classify_template("https://h.com/dining/steakhouse", None), "dining")
        self.assertEqual(classify_template("https://h.com/gaming/sportsbook", None), "booking-entry")
        self.assertEqual(classify_template("https://h.com/random", None), "other")

    def test_sample_is_template_representative(self) -> None:
        pages = [
            {"url": "u1", "template": "home", "inlinks": 10},
            {"url": "u2", "template": "dining", "inlinks": 5},
            {"url": "u3", "template": "dining", "inlinks": 2},
            {"url": "u4", "template": "offers", "inlinks": 8},
        ]
        sample = select_sample(pages, sample_size=3)
        self.assertEqual(len(sample), 3)
        # highest-inlink dining page (u2) preferred over u3
        self.assertIn("u2", sample)
        self.assertNotIn("u3", sample)


class FetchHeuristicTests(unittest.TestCase):
    def test_challenge_and_empty_shell_detection(self) -> None:
        self.assertTrue(_looks_like_challenge("<html><body>Checking your browser...</body></html>"))
        self.assertFalse(_looks_like_challenge(FIXTURE))
        self.assertTrue(_looks_like_empty_shell("<html><body><div id='root'></div></body></html>"))
        full_page = "<html><body><p>" + " ".join(["word"] * 200) + "</p></body></html>"
        self.assertFalse(_looks_like_empty_shell(full_page))


class SchemaExampleTests(unittest.TestCase):
    def test_example_validates_against_schema(self) -> None:
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed")
        root = Path(__file__).resolve().parents[1] / "schema"
        schema = json.loads((root / "findings.schema.json").read_text())
        example = json.loads((root / "EXAMPLE.json").read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(example)


if __name__ == "__main__":
    unittest.main()
