"""The settings page: every setting described, changes kept in the archive over settings.toml, bad values refused."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kept.core import config, settings
from kept.store import archive
from kept.viewer import settings_page


class SettingsPageTest(unittest.TestCase):
    def test_a_failing_check_is_its_own_row_and_the_others_still_answer(self):  # bug pattern 1, 87-SLOW-PLACES
        from kept.core import catalog, registry

        def broken(_settings):
            raise RuntimeError("made-up failure")

        made_up = registry.Plugin("made-up-health", "Made up", contributes={"kept.health": (broken,)})
        with (
            registry.trial(made_up),
            mock.patch("kept.steps.gpu.devices", return_value=[]),
            self.assertLogs("kept.catalog", "ERROR"),
        ):
            items = catalog.health()
        failed = [i for i in items if "made-up failure" in i["detail"]]
        self.assertEqual([i["state"] for i in failed], ["warn"])
        self.assertIn("Telegram connection", {i["what"] for i in items})  # the others came all the same

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = config.OUTPUT_DIR, settings.SETTINGS_FILE
        config.OUTPUT_DIR = Path(self.tmp.name)
        settings.SETTINGS_FILE = Path(self.tmp.name) / "settings.toml"  # none unless a test writes one
        self.db = archive.connect()

    def tearDown(self):
        self.db.close()
        config.OUTPUT_DIR, settings.SETTINGS_FILE = self.saved
        self.tmp.cleanup()

    def test_every_setting_of_the_code_is_described_once(self):
        self.assertEqual(sorted(settings_page.dataclass_names()), sorted(settings_page.SETTINGS))
        for name, spec in settings_page.SETTINGS.items():
            self.assertIn(name.partition(".")[0], settings_page.SECTIONS, name)
            self.assertIn(spec["applies"], settings_page.APPLIES, name)
            self.assertTrue(spec.get("label"), name)

    def test_a_change_is_kept_in_the_archive_and_read_over_the_file(self):
        settings.SETTINGS_FILE.write_text("[transcripts]\nwhisper_batch = 8\n", encoding="utf-8")
        self.assertEqual(settings.load().transcripts.whisper_batch, 8)  # from the file
        self.assertEqual(settings_page.state(self.db, "transcripts.whisper_batch")["source"], "file")
        st = settings_page.change(self.db, "transcripts.whisper_batch", 24)
        self.db.commit()
        self.assertEqual((st["value"], st["source"]), (24, "page"))
        self.assertEqual(settings.load().transcripts.whisper_batch, 24)  # the page wins
        self.assertEqual(
            settings.SETTINGS_FILE.read_text(encoding="utf-8"), "[transcripts]\nwhisper_batch = 8\n"
        )  # never written
        st = settings_page.change(self.db, "transcripts.whisper_batch", None, reset=True)
        self.db.commit()
        self.assertEqual((st["value"], st["source"]), (8, "file"))  # back to the file
        self.assertEqual(st["default"], 16)

    def test_without_settings_toml_the_defaults_and_the_page_are_all(self):
        self.assertFalse(settings.SETTINGS_FILE.exists())
        settings_page.change(self.db, "links.x_threads", False)
        self.db.commit()
        self.assertFalse(settings.load().links.x_threads)
        self.assertTrue(settings.load(with_page=False).links.x_threads)
        self.assertFalse(settings.SETTINGS_FILE.exists())  # the page never creates it

    def test_bad_values_are_refused_with_the_reason(self):
        cases = [
            ("transcripts.whisper_batch", 0, "between 1 and 64"),
            ("transcripts.whisper_backend", "cuda", "one of vulkan, cpu"),
            ("links.stories", "yes", "on or off"),
            ("transcripts.sources", ["x", "magic"], "only x, fxembed, whisper"),
            ("links.mirrors", [{"name": "bad", "match": "(", "mirror": "https://example.com/"}], "pattern of"),
            ("links.translations", [{"language": "russian"}], "two-letter"),
            ("throttle.download_bytes_per_second", -1, "between 0 and"),
        ]
        for name, value, reason in cases:
            with self.assertRaises(settings_page.Invalid) as caught:
                settings_page.change(self.db, name, value)
            self.assertIn(reason, str(caught.exception), name)
        self.assertEqual(settings.page_changes(self.db), {})  # nothing kept

    def test_your_own_look_is_kept_and_served_after_kepts(self):  # Q317, Q318
        from kept.viewer import viewer

        for rules, reason in (
            ([{"name": "x", "selector": ".a", "css": ""}], "a selector and its CSS"),
            ([{"name": "x", "selector": ".a", "css": "color: red; }"}], "braces do not pair"),
            ([{"name": "x", "selector": ".a { }", "css": "color: red;"}], "braces do not pair"),
            ([{"name": "x", "selector": ".a", "css": "</style><script>"}], "with no <"),
        ):
            with self.assertRaises(settings_page.Invalid) as caught:
                settings_page.change(self.db, "viewer.styles", rules)
            self.assertIn(reason, str(caught.exception))
        small = settings_page.SETTINGS["viewer.styles"]["presets"][0]
        off = {"name": "Off for now", "selector": ".lp-desc", "css": "display: none;", "on": False}
        settings_page.change(self.db, "viewer.styles", [small, off])
        self.db.commit()
        self.assertEqual([(r.name, r.on) for r in settings.load().viewer.styles], [(small["name"], True), (off["name"], False)])  # fmt: skip
        served = viewer.user_styles().decode()
        self.assertIn(".link-preview .lp-media.large {\nfloat: right;", served)
        self.assertNotIn(".lp-desc", served)  # a rule off is not served
        self.assertIn(b'<link rel="stylesheet" href="/api/styles.css">', viewer.page("A page", "<p>made-up</p>"))

    def test_lists_and_rules_round_trip(self):
        rule = {
            "name": "Example",
            "match": r"https?://example\.com/(?P<id>\d+)",
            "mirror": "https://mirror.example/{id}",
            "refresh_original": False,
        }
        settings_page.change(self.db, "links.mirrors", [rule])
        settings_page.change(self.db, "links.translations", [{"language": "EN", "label": "English"}])
        settings_page.change(self.db, "transcripts.sources", ["whisper", "x"])
        self.db.commit()
        current = settings.load()
        self.assertEqual([r.name for r in current.links.mirrors], ["Example"])
        self.assertEqual(current.links.translations[0].language, "en")
        self.assertEqual(current.transcripts.sources, ("whisper", "x"))
        self.assertEqual(
            settings_page.mirror_test("https://example.com/42"),
            [{"rule": "Example", "mirror": "https://mirror.example/42"}],
        )

    def test_the_catalog_describes_every_setting(self):
        """GET /api/settings: what <kept-settings> draws (every setting, its default in words, its state)."""
        with (
            mock.patch("kept.steps.gpu.devices", return_value=[{"name": "Made-up GPU", "type": "dedicated"}]),
            mock.patch.object(settings, "PROGRAM_FILE", Path(self.tmp.name) / "no-program-settings.toml"),
        ):
            found = settings_page.catalog_json(self.db)
        described = {s["name"]: s for section in found["sections"] for s in section["settings"]}
        self.assertEqual(sorted(described), sorted(settings_page.SETTINGS))  # each once
        self.assertEqual([s["key"] for s in found["sections"]], list(settings_page.SECTIONS))
        self.assertEqual(described["transcripts.whisper_workers"]["default_text"], "1 run")  # not "1 runs"
        self.assertEqual(described["throttle.download_bytes_per_second"]["scale"], 1 << 20)
        self.assertIn([0, "Made-up GPU · dedicated"], described["transcripts.whisper_gpu_device"]["choices"])
        self.assertEqual(described["transcripts.sources"]["options"][0][0], "x")
        self.assertEqual(described["links.x_threads"]["state"]["source"], "default")
        self.assertTrue(next(s for s in found["sections"] if s["key"] == "throttle")["advanced"])  # folded
        self.assertEqual([(f["key"], f["exists"]) for f in found["files"]], [("program", False), ("data", False)])
        self.assertIn("<kept-settings>", settings_page.page_html())

    def test_the_program_file_then_the_data_file_then_the_page(self):
        program = Path(self.tmp.name) / "program-settings.toml"
        program.write_text(
            "[viewer]\nport = 8800\nname = 'kept.localhost'\n[ocr]\nvideo_frames = 2\n[data]\nfolder = 'E:/k'\n",
            encoding="utf-8",
        )
        settings.SETTINGS_FILE.write_text("[viewer]\nport = 8900\n", encoding="utf-8")
        with mock.patch.object(settings, "PROGRAM_FILE", program):
            current = settings.load()
            self.assertEqual(
                (current.viewer.port, current.viewer.name, current.ocr.video_frames), (8900, "kept.localhost", 2)
            )  # data over program
            self.assertEqual(settings_page.state(self.db, "viewer.port")["file"], "data")
            self.assertEqual(settings_page.state(self.db, "viewer.name")["file"], "program")
            self.assertNotIn("data", settings.file_values())  # config's alone
            settings_page.change(self.db, "viewer.port", 9000)
            self.db.commit()
            self.assertEqual(settings.load().viewer.url(), "http://kept.localhost:9000")  # the page over both

    def test_the_viewer_stays_on_this_pc(self):
        for host in ("0.0.0.0", "192.168.1.5", "example.com"):
            with self.assertRaises(settings_page.Invalid, msg=host):
                settings_page.change(self.db, "viewer.host", host)
        settings_page.change(self.db, "viewer.host", "127.0.0.2")
        self.db.commit()
        self.assertEqual(settings.load().viewer.host, "127.0.0.2")

    def test_the_vision_questions_are_shown_and_edited_here(self):
        from kept.steps.ocr import ocr, vision

        with mock.patch("kept.steps.gpu.devices", return_value=[]):
            found = settings_page.catalog_json(self.db)
        prompt = next(
            s for section in found["sections"] for s in section["settings"] if s["name"] == "ocr.vision_text_prompt"
        )
        self.assertEqual(prompt["kind"], "prompt")  # a text box
        self.assertIn("join lines that only wrap", prompt["state"]["value"])  # the wording, in full
        with self.assertRaises(settings_page.Invalid):
            settings_page.change(self.db, "ocr.vision_text_prompt", "   ")  # never an empty question
        settings_page.change(self.db, "ocr.vision_text_prompt", 'Read every made-up word into "text".')
        self.db.commit()
        current = settings.load()
        self.assertEqual(vision.prompts_of(current.ocr)["text"], 'Read every made-up word into "text".')
        self.assertEqual(vision.prompts_of(current.ocr)["description"], vision.VISION_DESCRIPTION_PROMPT)
        with mock.patch.object(
            vision.VisionEngine, "__init__", lambda self, key, prompts=None: setattr(self, "prompts", prompts)
        ):
            engine = ocr.make_engine("vision-4b", current)
        self.assertEqual(engine.prompts["text"], 'Read every made-up word into "text".')  # what the engine asks

    def test_this_pc_gives_the_commands_that_fix_a_problem(self):
        from kept.steps.ocr import ocr

        missing = ocr.Unavailable(
            "Windows has no OCR language installed", ocr.ADMIN_POWERSHELL, ocr.install_commands(("ru", "en-US"))
        )
        with (
            mock.patch.object(config, "BIN_DIR", Path(self.tmp.name) / "bin"),
            mock.patch("kept.steps.gpu.devices", return_value=[]),
            mock.patch("kept.steps.ocr.ocr.WindowsEngine", side_effect=missing),
        ):
            items = {item["what"]: item for item in settings_page.health()}
        self.assertEqual(items["Whisper on the GPU"]["commands"], ["scripts\\build-whisper.cmd vulkan"])
        self.assertEqual(items["Whisper on the GPU"]["where"], ocr.PROJECT_CMD)
        self.assertEqual(items["Windows OCR"]["detail"], "Windows has no OCR language installed")
        self.assertEqual(items["Windows OCR"]["where"], ocr.ADMIN_POWERSHELL)
        self.assertEqual(
            items["Windows OCR"]["commands"],
            [
                "dism /Online /Add-Capability /CapabilityName:Language.OCR~~~ru-RU~0.0.1.0",
                "dism /Online /Add-Capability /CapabilityName:Language.OCR~~~en-US~0.0.1.0",
            ],
        )
        self.assertNotIn("commands", items["the data's settings.toml"])  # nothing to fix there


if __name__ == "__main__":
    unittest.main()
