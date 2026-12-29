"""X posts translated (Q161, D141): every post and liked post not in a language of the translation tabs gets its
translation from FxEmbed once (a like not previewed yet in its preview's request), the card shows it as a tab beside
the text, and the search finds the post by it. Made-up exports and answers; no network."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import x_export as fx
from kept.core import config
from kept.core.settings import LinkSettings, Settings, Translation
from kept.sources.x import importer, post_translations, previews
from kept.store import archive

RU = Translation("ru", "🇷🇺 Russian")
GERMAN, RUSSIAN, BARE = fx.snowflake(1609502400 + 1), fx.snowflake(1609502400 + 2), fx.snowflake(1609502400 + 3)
LIKED = fx.snowflake(1609502400 + 9)


def tweet(x_id, text, lang):
    return {**fx.tweet(x_id, 1609502400, text), "lang": lang}


def answer(x_id, text, lang, translated=None):
    found = {
        "type": "status",
        "id": x_id,
        "url": f"https://x.com/someone/status/{x_id}",
        "text": text,
        "lang": lang,
        "created_timestamp": 1609502400,
        "author": {"name": "Some One", "screen_name": "someone"},
    }
    if translated:
        found["translation"] = {
            "text": translated,
            "source_lang": lang,
            "source_lang_en": "German",
            "target_lang": "ru",
            "provider": "Grok",
        }
    return found


class XTranslationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, config.DATA_DIR
        config.OUTPUT_DIR = config.DATA_DIR = Path(self.tmp.name)
        self.db = archive.connect()
        tweets = [
            tweet(GERMAN, "Ein ausgedachter Beitrag über das Wetter", "de"),
            tweet(RUSSIAN, "Придуманный пост о погоде", "ru"),
            tweet(BARE, "https://t.co/madeup", "zxx"),
        ]
        likes = [
            {
                "tweetId": LIKED,
                "fullText": "Ein ausgedachter gelikter Beitrag",
                "expandedUrl": "https://twitter.com/i/web/status/1",
            }
        ]
        zip_path = fx.make(Path(self.tmp.name) / "twitter-made-up.zip", 1767236400, tweets, likes, [], media={})
        importer.run(zip_path, with_media=False, say=lambda _: None)

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, config.DATA_DIR = self.saved
        self.tmp.cleanup()

    def place(self, x_id):
        return self.db.execute(
            "SELECT chat_id, message_id FROM latest_versions WHERE json_extract(raw, '$.x_id') = ?", (x_id,)
        ).fetchone()

    def test_a_post_not_in_russian_is_translated_once(self):
        step = post_translations.TranslationStep((RU,))
        self.assertEqual([w.payload[2] for w in step.pending(self.db)], [GERMAN])  # not Russian, not the bare link,
        asked = []  # not the like before its preview

        def ask(x_id, language=""):
            asked.append((x_id, language))
            return "ok", "", answer(x_id, "Ein ausgedachter Beitrag über das Wetter", "de", "Придуманный пост")

        with mock.patch.object(previews, "ask", side_effect=ask):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        self.assertEqual(asked, [(GERMAN, "ru")])
        self.assertEqual(step.pending(self.db), [])
        self.assertEqual(post_translations.TranslationStep((RU,)).pending(self.db), [])  # a later run: none either
        chat, message = self.place(GERMAN)
        caps = self.db.execute(
            "SELECT * FROM link_captures WHERE chat_id = ? AND message_id = ?", (chat, message)
        ).fetchall()
        notes = post_translations.capture_parts({}, caps, lambda u: None)[2]
        self.assertEqual(
            [(n["name"], n["text"]) for n in notes], [("🇷🇺 Russian · Grok", "Придуманный пост")]
        )  # beside this PC's (Q278: "b")
        self.assertIn("from German by X (Grok)", notes[0]["tip"])
        found = self.db.execute(
            "SELECT chat_id, message_id FROM message_search WHERE message_search MATCH ?", ('"Придуманный пост"',)
        ).fetchall()
        self.assertIn((chat, message), [tuple(r) for r in found])  # the search finds it by its translation

    def test_no_translation_given_is_kept_and_not_asked_again(self):
        step = post_translations.TranslationStep((RU,))
        with mock.patch.object(previews, "ask", return_value=("ok", "", answer(GERMAN, "x", "de"))):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        status = self.db.execute("SELECT status FROM link_captures WHERE kind = 'x_translation'").fetchone()[0]
        self.assertEqual(status, "unavailable")
        self.assertEqual(post_translations.TranslationStep((RU,)).pending(self.db), [])

    def test_a_like_is_translated_with_its_preview(self):
        preview = previews.PreviewStep(language=RU)
        asked = []

        def ask(x_id, language=""):
            asked.append(language)
            return "ok", "", answer(x_id, "Ein ausgedachter gelikter Beitrag, ganz", "de", "Придуманный лайк")

        with mock.patch.object(previews, "ask", side_effect=ask):
            preview.keep(self.db, preview.process(self.db, preview.pending(self.db)))
        self.assertEqual(asked, ["ru"])  # one request: preview and translation
        chat, message = self.place(LIKED)
        raw = json.loads(
            self.db.execute(
                "SELECT raw FROM link_captures WHERE chat_id = ? AND message_id = ? AND kind = 'x_translation'",
                (chat, message),
            ).fetchone()[0]
        )
        self.assertEqual(raw["translation"]["text"], "Придуманный лайк")
        self.assertNotIn(LIKED, [w.payload[2] for w in post_translations.TranslationStep((RU,)).pending(self.db)])

    def test_which_posts_need_one(self):
        self.assertTrue(post_translations.needs("de", "", "ru"))
        self.assertFalse(post_translations.needs("ru", "", "ru"))
        self.assertFalse(post_translations.needs("zxx", "", "ru"))
        self.assertFalse(post_translations.needs(None, "Придуманный пост о погоде, довольно длинный", "ru"))
        self.assertTrue(post_translations.needs(None, "A made-up post about the weather", "ru"))
        self.assertFalse(post_translations.needs(None, "  ", "ru"))

    def test_the_steps_by_settings(self):
        def names(s):
            return [step.name for step in previews.steps(s)]

        self.assertEqual(names(Settings()), ["x-previews", "x-files", "x-translations"])
        self.assertEqual(names(Settings(links=LinkSettings(x_previews=False))), ["x-translations"])
        self.assertEqual(names(Settings(links=LinkSettings(x_previews=False, translations=()))), [])


if __name__ == "__main__":
    unittest.main()
