"""Translation on this PC (D237): which texts are worth it, a text met twice translated once, a stronger producer's
translation left alone, long texts in chunks, the translation kept as a projection, shown as a tab and found by the
search; off or without its model, no step and its circle says why. Made-up messages; no model runs: a fake server."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import components, config, settings
from kept.extensions.translate import module, translate
from kept.sources.telegram import raw_messages, translatable
from kept.store import archive, projections
from kept.store.projections import OK, TEXT

CHAT, OTHER = -1001111111111, -1002222222222
ENGLISH = "A made-up post about riding bikes along the river every morning"
RUSSIAN = "Выдуманный пост о поездках на велосипеде вдоль реки каждое утро"
TITLE = "A made-up guide to mending a garden fence on a weekend"
DESCRIPTION = "Five made-up steps, a few tools and about ten minutes of your time"


def message(chat: int, number: int, text: str) -> dict:
    return {
        "@type": "message", "id": number << 20, "chat_id": chat, "date": 1767225600 + number, "edit_date": 0,
        "is_outgoing": False, "sender_id": {"@type": "messageSenderChat", "chat_id": chat},
        "content": {"@type": "messageText", "text": {"@type": "formattedText", "text": text, "entities": []}},
    }  # fmt: skip


class FakeEngine:
    def __init__(self, size="4b"):
        self.producer = translate.producer(size)
        self.asked = []

    def translate(self, text, language):
        self.asked.append((text, language))
        return f"[{language}] {text}"

    def close(self):
        pass


class TranslateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        for chat, number, text in ((CHAT, 1, ENGLISH), (OTHER, 7, ENGLISH), (CHAT, 2, RUSSIAN), (CHAT, 3, "ok thanks")):
            raw_messages.record(self.db, message(chat, number, text), "history")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def step(self, engine=None):
        return translate.TranslateStep(engine or FakeEngine(), settings.load().links.translations)

    def test_which_texts_are_worth_it(self):
        self.assertTrue(translate.worth(ENGLISH, "ru"))
        self.assertFalse(translate.worth(RUSSIAN, "ru"))  # in Russian already
        self.assertTrue(translate.worth(RUSSIAN, "en"))
        self.assertFalse(translate.worth("ok thanks", "ru"))  # under three words
        self.assertFalse(translate.worth("https://example.com/a #cats @someone", "ru"))  # links and tags alone

    def test_a_text_met_twice_is_translated_once(self):
        found = translate.wanted(self.db, translate.producer("4b"), ["ru"])
        self.assertEqual(
            [(w.text, sorted(w.subjects)) for w in found], [(ENGLISH, [(OTHER, 7 << 20), (CHAT, 1 << 20)])]
        )

    def test_kept_shown_as_a_tab_and_found_by_the_search(self):
        engine = FakeEngine()
        step = self.step(engine)
        work = step.pending(self.db)
        self.assertEqual(len(work), 1)
        step.keep(self.db, step.process(self.db, work))
        self.assertEqual(engine.asked, [(ENGLISH, "ru")])
        key = projections.text_key(ENGLISH)
        made = projections.made(self.db, TEXT, key, translate.KIND, "ru")
        self.assertEqual([(m["producer"], m["value"]) for m in made], [("qwen-4b", f"[ru] {ENGLISH}")])
        tabs = translate.translations_of(self.db, message(OTHER, 7, ENGLISH))
        self.assertEqual([t["name"] for t in tabs], ["🇷🇺 Russian · this PC"])
        self.assertEqual(translate.texts_of_message(self.db, CHAT, 1 << 20), [f"[ru] {ENGLISH}"])
        self.assertEqual(self.step().pending(self.db), [])  # done: never again

    def capture(self, number: int, kind: str, preview: dict) -> None:
        self.db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
            "VALUES (?, ?, 'https://example.com/a', ?, 'https://example.com/a', '2026-01-02T09:30:15Z', 'ok', ?)",
            (CHAT, number << 20, kind, json.dumps(preview)),
        )

    def test_a_previews_title_and_description_are_translated_and_shown_as_its_tab(self):
        """Step 3b: the preview the card shows first (Telegram's own, else a captured one), its title and description
        two texts; a caption's preview and a link FxEmbed translated are left out."""
        own = {"@type": "linkPreview", "url": "https://example.com/a", "site_name": "Example", "title": TITLE,
               "description": {"@type": "formattedText", "text": DESCRIPTION, "entities": []}}  # fmt: skip
        with_own = message(CHAT, 10, "https://example.com/a")
        with_own["content"]["link_preview"] = own
        caption = message(CHAT, 11, "a picture")
        caption["content"] = {"@type": "messagePhoto", "caption": with_own["content"]["text"]}
        fxembed = message(CHAT, 13, "https://example.com/a")
        fxembed["content"]["link_preview"] = {**own, "title": "Another made-up title for a page about boats"}
        for m in (with_own, caption, message(CHAT, 12, "https://example.com/a"), fxembed):
            raw_messages.record(self.db, m, "history")
        mirror = {**own, "title": "A mirror's made-up title of the same page", "description": None}
        self.capture(11, "link_preview", {**own, "title": "A caption's made-up preview title here"})
        self.capture(12, "mirror_preview", mirror)
        self.capture(13, "translation", own)
        self.db.commit()

        supplied = sorted((m >> 20, text) for _, m, text in translatable.previews(self.db, ["ru"]))
        self.assertEqual(supplied, [(10, TITLE), (10, DESCRIPTION), (12, mirror["title"])])

        engine = FakeEngine()
        step = self.step(engine)
        step.keep(self.db, step.process(self.db, step.pending(self.db)))
        self.assertIn((DESCRIPTION, "ru"), engine.asked)
        tabs = translate.translations_of(self.db, json.loads(json.dumps(with_own)))
        preview = next(t["preview"] for t in tabs if "preview" in t)
        self.assertEqual(preview["title"], f"[ru] {TITLE}")
        self.assertEqual(preview["description"]["text"], f"[ru] {DESCRIPTION}")
        self.assertEqual(preview["site_name"], "Example")  # the rest as it was
        mirrored = translate.translations_of(self.db, message(CHAT, 12, "https://example.com/a"))
        self.assertEqual([t["preview"]["title"] for t in mirrored], [f"[ru] {mirror['title']}"])
        self.assertIn(f"[ru] {DESCRIPTION}", translate.texts_of_message(self.db, CHAT, 10 << 20))  # found by search

    def test_a_stronger_translation_is_left_alone(self):
        stronger = projections.Producer(translate.KIND, "grok", 3, "1")
        projections.keep(self.db, stronger, TEXT, projections.text_key(ENGLISH), OK, "перевод", language="ru")
        self.assertEqual(translate.wanted(self.db, translate.producer("4b"), ["ru"]), [])
        self.assertEqual(translate.wanted(self.db, translate.producer("0.8b"), ["ru"]), [])

    def test_a_long_text_goes_in_chunks(self):
        long = "\n\n".join(f"Paragraph {i}: " + "words " * 60 for i in range(12))
        parts = translate.chunks(long, size=800)
        self.assertTrue(all(len(p) <= 800 for p in parts))
        self.assertEqual("".join(parts).replace("\n", "").replace(" ", ""), long.replace("\n", "").replace(" ", ""))

        class Server:
            said = []

            def chat(self, messages, max_tokens):
                Server.said.append(messages[1]["content"])
                return "перевод"

        engine = translate.Engine.__new__(translate.Engine)
        engine._server = Server()
        self.assertEqual(engine.translate("\n\n".join(["one two three"] * 2), "ru"), "перевод")  # one chunk
        with mock.patch.object(translate, "CHUNK", 20):
            self.assertEqual(engine.translate("a b c d e f\n\ng h i j k l\n\nm n o p q r", "ru").count("перевод"), 3)

    def test_off_or_without_its_model_no_step_and_its_circle_says_why(self):
        current = settings.load()
        off = current.with_section("translation", module.TranslationSettings(enabled=False))
        self.assertEqual(module._steps(off), [])
        self.assertEqual(components.state(module.COMPONENT, off).why, "off in Settings (Translation)")
        with mock.patch.object(
            translate, "missing", return_value="Qwen3.5-4B is not downloaded (Settings, Data and models)"
        ):
            self.assertEqual(module._steps(current), [])
            self.assertEqual(
                components.off("translate")(current, None), "Qwen3.5-4B is not downloaded (Settings, Data and models)"
            )

    def test_it_takes_turns_on_the_card_with_text_in_pictures_and_grok_stays_last(self):
        """Q289 a (D241): of the same rank neither waits for the other's whole work; X's translations still last."""
        from kept.sources.x.post_translations import TranslationStep as GrokStep
        from kept.steps.ocr.ocr import OcrStep

        self.assertEqual(translate.TranslateStep.rank, OcrStep.rank)
        self.assertGreater(GrokStep.rank, translate.TranslateStep.rank)


if __name__ == "__main__":
    unittest.main()
