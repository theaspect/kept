"""X posts translated (Q161, D141): every post and liked post not in a language of the translation tabs gets its
translation from FxEmbed once (a like not previewed yet in its preview's request), kept as a projection of its text
by the producer `grok` (D246): the card shows it as a tab beside the text, the search finds the post by it, and this
PC's models leave it alone. Made-up exports and answers; no network."""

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
from kept.extensions.translate import translate
from kept.sources.x import importer, post_translations, previews
from kept.store import archive, projections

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

    def grok(self, x_id):
        """The post's projections by Grok: [(status, value)]."""
        chat, message = self.place(x_id)
        key = projections.text_key(post_translations.text_of(self.db, chat, message))
        return [
            tuple(r)
            for r in self.db.execute(
                "SELECT status, value FROM projections WHERE resource_key = ? AND producer = 'grok' AND language = 'ru'",
                (key,),
            )
        ]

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
        self.assertEqual(self.grok(GERMAN), [("ok", "Придуманный пост")])
        raw = json.loads(
            self.db.execute(
                "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
            ).fetchone()[0]
        )
        tabs = translate.translations_of(self.db, raw)  # the Translation module's tabs, every producer's
        self.assertEqual([(t["name"], t["text"]) for t in tabs], [("🇷🇺 Russian · Grok", "Придуманный пост")])
        self.assertIn("from German by X (Grok), through FxEmbed", tabs[0]["tip"])
        text = post_translations.text_of(self.db, chat, message)
        self.assertNotIn(text, [w.text for w in translate.wanted(self.db, translate.producer("4b"), ["ru"])])
        found = self.db.execute(
            "SELECT chat_id, message_id FROM message_search WHERE message_search MATCH ?", ('"Придуманный пост"',)
        ).fetchall()
        self.assertIn((chat, message), [tuple(r) for r in found])  # the search finds it by its translation

    def test_no_translation_given_is_kept_and_not_asked_again(self):
        step = post_translations.TranslationStep((RU,))
        with mock.patch.object(previews, "ask", return_value=("ok", "", answer(GERMAN, "x", "de"))):
            step.keep(self.db, step.process(self.db, step.pending(self.db)))
        self.assertEqual(self.grok(GERMAN), [("unavailable", None)])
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
        self.assertEqual(self.grok(LIKED), [("ok", "Придуманный лайк")])
        self.assertNotIn(LIKED, [w.payload[2] for w in post_translations.TranslationStep((RU,)).pending(self.db)])

    def test_grok_answers_kept_as_captures_become_projections(self):
        """Schema 48 (D246): 1.3.0 kept each answer as a capture `x_translation`; each becomes Grok's projection of
        the post's text (a later "none" leaves a translation; an error is asked again), and the post's word index
        is made again once, its translation in the `translation` column."""
        from kept.transitional import archive_0048_grok_projections as upgrade

        def capture(x_id, status, raw, captured_at):
            chat, message = self.place(x_id)
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, raw) "
                "VALUES (?, ?, ?, 'x_translation', ?, ?, ?, ?)",
                (chat, message, f"https://api.fxtwitter.com/2/status/{x_id}?lang=ru",
                 f"https://x.com/i/web/status/{x_id}", captured_at, status, json.dumps(raw) if raw else None),
            )  # fmt: skip

        said = {"text": "Придуманный пост", "source_lang": "de", "source_lang_en": "German", "provider": "Grok"}
        capture(GERMAN, "ok", {"language": "ru", "label": "🇷🇺 Russian", "translation": said}, "2026-01-02T09:30:15Z")
        capture(GERMAN, "unavailable", None, "2026-01-03T09:30:15Z")  # later, none: the translation stays
        capture(LIKED, "error", None, "2026-01-02T09:30:15Z")
        self.db.execute("PRAGMA derived.user_version = 2")  # its word index made before
        self.db.commit()
        upgrade._upgrade(self.db)
        self.db.commit()
        self.assertEqual(self.grok(GERMAN), [("ok", "Придуманный пост")])
        self.assertEqual(self.grok(LIKED), [])  # an error: asked again
        self.assertEqual(
            self.db.execute("SELECT made_at, detail FROM projections WHERE producer = 'grok'").fetchone()[:],
            ("2026-01-02T09:30:15Z", "from German by X (Grok), through FxEmbed"),
        )
        self.db.close()
        self.db = archive.connect()  # the word index of the posts translated, made again once
        chat, message = self.place(GERMAN)
        found = self.db.execute(
            "SELECT chat_id, message_id FROM message_search WHERE message_search MATCH ?",
            ('translation : "Придуманный пост"',),
        ).fetchall()
        self.assertEqual([tuple(r) for r in found], [(chat, message)])

    def test_grok_answers_kept_as_captures_are_removed_once_projections(self):
        """Archive 61 (45-TRANSLATION step 5c.12): Grok's old answers, read by nothing since they became
        projections, are removed; the other captures stay."""
        from kept.transitional import archive_0061_drop_grok_captures as upgrade

        chat, message = self.place(GERMAN)
        for kind in ("x_translation", "x_post"):
            self.db.execute(
                "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status) "
                "VALUES (?, ?, 'https://example.com/a', ?, 'https://example.com/a', '2026-01-02T09:30:15Z', 'ok')",
                (chat, message, kind),
            )
        upgrade._upgrade(self.db)
        kinds = self.db.execute("SELECT kind FROM link_captures").fetchall()
        self.assertEqual([k for (k,) in kinds], ["x_post"])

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
