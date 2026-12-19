from hashlib import sha256
import json
from pathlib import Path
import unittest

import review


CONTRACTS = Path(__file__).parents[1] / "contracts"
FIXTURES = json.loads((CONTRACTS / "review.json").read_text(encoding="utf-8"))
ORIGINAL = FIXTURES["valid"][0]


class TestReview(unittest.TestCase):
    def test_log_count(self):
        task = json.loads((CONTRACTS / "log-count.json").read_text(encoding="utf-8"))
        spec = review.verify(ORIGINAL["review"].encode("utf-8"), ORIGINAL["review_sha256"])
        self.assertEqual(review.argv(spec), task["argv"])
        self.assertEqual({key: spec[key] for key in task["scope"]}, task["scope"])

    def test_review(self):
        for case in FIXTURES["valid"]:
            with self.subTest(case=case["name"]):
                raw = case["review"].encode("utf-8")
                spec = review.verify(raw, case["review_sha256"])
                self.assertEqual(review.argv(spec), case["argv"])
                if case != ORIGINAL:
                    with self.assertRaisesRegex(ValueError, "digest mismatch"):
                        review.verify(raw, ORIGINAL["review_sha256"])

    def test_invalid_even_with_matching_digest(self):
        for old, new in FIXTURES["reject"]:
            with self.subTest(old=old, new=new):
                raw = ORIGINAL["review"].replace(old, new, 1).encode("utf-8")
                with self.assertRaises(ValueError):
                    review.verify(raw, sha256(raw).hexdigest())
