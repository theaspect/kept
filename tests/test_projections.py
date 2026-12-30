"""Resources and their projections (D236): producers as ranked services, the strength rule (a weaker one skips what
one at least as strong made; a stronger one still comes; a stronger one's failure leaves the weaker one going),
versions, an error asked again a day later, a text kept once. Made-up producers and texts."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, registry
from kept.store import archive, projections
from kept.store.projections import ERROR, OK, TEXT, UNAVAILABLE, Producer

SMALL = Producer("summary", "small", 1, "1", title="a small model")
BIG = Producer("summary", "big", 2, "1")
REMOTE = Producer("summary", "remote", 3, "1", takes=(TEXT, "item"))
OCR = Producer("ocr", "reader", 1, "1", takes=("file",))


class ProjectionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR
        config.OUTPUT_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        self.db.row_factory = sqlite3.Row
        self.one = projections.remember_text(self.db, "A made-up post about bikes", "en")
        self.two = projections.remember_text(self.db, "Another made-up post")

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR = self.saved
        self.tmp.cleanup()

    def left(self, producer: Producer) -> list[str]:
        return projections.left(self.db, producer, TEXT, [self.one, self.two], "ru")

    def test_producers_are_services_strongest_first(self):
        with registry.trial(
            registry.Plugin("made-up-models", "Made-up models", services={projections.SERVICE: (projections.service(SMALL), projections.service(BIG))}),
            registry.Plugin("made-up-remote", "Made-up remote", services={projections.SERVICE: (projections.service(REMOTE), projections.service(OCR))}),
        ):  # fmt: skip
            self.assertEqual([p.name for p in projections.producers("summary")], ["remote", "big", "small"])
            self.assertEqual([p.name for p in projections.producers("summary", takes="item")], ["remote"])
            self.assertEqual([p.name for p in projections.producers("ocr")], ["reader"])

    def test_a_text_is_kept_once(self):
        again = projections.remember_text(self.db, "  A made-up post about bikes \n")
        self.assertEqual(again, self.one)
        self.assertEqual(self.db.execute("SELECT count(*) FROM texts").fetchone()[0], 2)
        self.assertEqual(
            self.db.execute("SELECT language FROM texts WHERE text_hash = ?", (self.one,)).fetchone()[0], "en"
        )
        self.assertEqual(projections.text_of(self.db, self.one), "A made-up post about bikes")

    def test_a_weaker_one_skips_what_one_at_least_as_strong_made(self):  # "более простую можно пропустить"
        self.assertEqual(self.left(SMALL), [self.one, self.two])
        projections.keep(self.db, BIG, TEXT, self.one, OK, "Пост про велосипеды", language="ru")
        self.assertEqual(self.left(SMALL), [self.two])  # big made it: small skips it
        self.assertEqual(self.left(BIG), [self.two])  # its own, settled
        self.assertEqual(self.left(REMOTE), [self.one, self.two])  # a stronger one still comes
        projections.keep(self.db, REMOTE, TEXT, self.one, OK, "Пост о велосипедах", language="ru")
        made = projections.made(self.db, TEXT, self.one, "summary", "ru")
        self.assertEqual([(m["producer"], m["value"]) for m in made],
                         [("remote", "Пост о велосипедах"), ("big", "Пост про велосипеды")])  # both kept, strongest first  # fmt: skip

    def test_a_stronger_ones_failure_leaves_the_weaker_going(self):
        projections.keep(self.db, REMOTE, TEXT, self.one, UNAVAILABLE, detail="no translation", language="ru")
        projections.keep(self.db, REMOTE, TEXT, self.two, ERROR, detail="HTTP 503", language="ru")
        self.assertEqual(self.left(BIG), [self.one, self.two])
        self.assertEqual(self.left(REMOTE), [])  # its "none" never asked again, its error not within a day

    def test_an_error_is_asked_again_a_day_later_and_a_new_version_makes_it_again(self):
        projections.keep(self.db, BIG, TEXT, self.one, ERROR, detail="the server stopped", language="ru")
        projections.keep(self.db, BIG, TEXT, self.two, UNAVAILABLE, language="ru")
        self.assertEqual(self.left(BIG), [])
        self.db.execute("UPDATE projections SET made_at = '2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.left(BIG), [self.one])  # the error, a day later; never the unavailable
        newer = Producer("summary", "big", 2, "2")
        self.assertEqual(self.left(newer), [self.one, self.two])  # a new version: both again
        projections.keep(self.db, newer, TEXT, self.one, OK, "перевод", language="ru")
        rows = self.db.execute("SELECT version, status FROM projections WHERE resource_key = ?", (self.one,)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [("2", "ok")])  # its answer replaced, one row a producer

    def test_an_answer_replaced_by_another_is_kept_in_the_history(self):  # D252: every article version stays
        page = "https://example.com/a"
        projections.keep(self.db, BIG, "page", page, OK, "the first answer")
        projections.keep(self.db, BIG, "page", page, OK, "the first answer")  # the same again: nothing to keep
        projections.keep(self.db, BIG, "page", page, OK, "the second answer")
        projections.keep(self.db, BIG, "page", page, UNAVAILABLE)  # none now: the answer before it was kept already
        earlier = [h["value"] for h in projections.history(self.db, "page", page, "summary")]
        self.assertEqual(earlier, ["the first answer", "the second answer"])

    def test_languages_and_kinds_stay_apart(self):
        projections.keep(self.db, BIG, TEXT, self.one, OK, "перевод", language="ru")
        self.assertEqual(projections.left(self.db, BIG, TEXT, [self.one], "de"), [self.one])
        self.assertEqual(projections.made(self.db, TEXT, self.one, "ocr", "ru"), [])
        with self.assertRaises(ValueError):
            projections.keep(self.db, BIG, TEXT, self.one, "maybe")


if __name__ == "__main__":
    unittest.main()
