"""Translation as a module of its own (D237): its settings ([translation]), its conditions and component (D239), its
circle "🌐 Translate", its producers (D236), its supply of message texts, its step, its tabs on the card and its column
of the word index, its job translating one article when asked (`kept translate article`, Q291). The languages are Settings > Links > Translation tabs, as X's Grok reads them."""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kept.core import components, registry
from kept.core.shapes import Action, Job, Param
from kept.extensions.translate import translate
from kept.store import projections

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.translate")

CHOICES = {"4b": "Qwen3.5-4B (better)", "0.8b": "Qwen3.5-0.8B (faster)", "none": "None: only X's Grok"}
ARTICLES = {  # Q291: "configurable but c for now, later when we have a bigger model we could switch to full translation"
    "asked": "When asked: the Translate button on an article's page",
    "all": "All, after every message and link preview",
}


@dataclass(frozen=True)
class TranslationSettings:
    """Translation on this PC (translate.py)."""

    enabled: bool = True
    model: str = "4b"  # Q279: "allow both, default is 4b"
    articles: str = "asked"  # Instant View articles: ARTICLES (Q291)


def parse_settings(values: dict[str, Any]) -> TranslationSettings:
    d = TranslationSettings()
    model, articles = str(values.get("model", d.model)), str(values.get("articles", d.articles))
    return TranslationSettings(
        bool(values.get("enabled", d.enabled)),
        model if model in CHOICES else d.model,
        articles if articles in ARTICLES else d.articles,
    )


def _on(settings: "Settings", chosen: dict | None) -> str:
    rules = settings.translation
    return "" if rules.enabled and rules.model in translate.MODELS else "off in Settings (Translation)"


def _languages(settings: "Settings", chosen: dict | None) -> str:
    return "" if settings.links.translations else "no language in Settings, Links, Translation tabs"


def _model(settings: "Settings", chosen: dict | None) -> str:
    return translate.missing(settings.translation.model)


CONDITIONS = (
    components.Condition("translate.enabled", components.SETTING, _on),
    components.Condition("translate.languages", components.SETTING, _languages),
    components.Condition("translate.model", components.HERE, _model),
)
COMPONENT = components.Component(
    "translate",
    "Translation on this PC",
    conditions=tuple(c.id for c in CONDITIONS),
    step=translate.TranslateStep.name,
    what=translate.TranslateStep.doctor,
    unit="text",
)


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[translate.TranslateStep]:
    if components.state(COMPONENT, settings).state == components.UNSATISFIED:
        return []
    given = translate.supplies(articles=settings.translation.articles == "all")
    engine = translate.Engine(settings.translation.model)
    return [translate.TranslateStep(engine, settings.links.translations, chat_id, given)]


def article_command(argv: list[str]) -> int:
    """`kept translate article --capture N`: one archived article (its page /iv/N) translated now (Q291: articles are
    translated when asked), the step alone on the runner, taking its turn on the graphics card."""
    from kept.core import settings, units
    from kept.steps import pipeline
    from kept.store import archive

    number = argv[argv.index("--capture") + 1] if "--capture" in argv[:-1] else ""
    if not number.isdigit():
        print("usage: translate article --capture N (the number of an archived Instant View: its page is /iv/N)")
        return 2
    rules = settings.load()
    if (found := components.state(COMPONENT, rules)).state == components.UNSATISFIED:
        print(f"Not translated: translation on this PC cannot run: {found.why}.")
        return 1
    of_capture = registry.service("article-texts")
    given: list[translate.Supply] = [(lambda db, _: of_capture(db, int(number)), {"searchable": False})]
    step = translate.TranslateStep(translate.Engine(rules.translation.model), rules.links.translations, None, given)
    step.asked = True  # the user's own: first on the graphics card (Q292)
    report = pipeline.Runner(archive.connect, label=f"article {number}").run([step])
    stopped = "".join(f" {name} stopped: {why}." for name, why in report.errors.items())
    print(f"Article {number}: {units.count(report.kept.get(step.name, 0), 'text')} translated.{stopped}")
    return 1 if report.errors else 0


SECTION = (
    "🌐",
    "Translation",
    "The texts not in your languages (Links, Translation tabs) translated on this PC by a Qwen model, the one that "
    "reads your pictures: tabs beside each text, found by the search. X's own translations (Grok) come besides.",
    True,
)
DECLARES = {
    "translation.enabled": dict(
        label="Translate on this PC",
        kind="bool",
        help="Each text not in a language of Translation tabs (Settings, Links) is translated once, however many "
        "chats hold it, after everything else the background run does. Nothing leaves this PC.",
        applies="sync",
    ),
    "translation.model": dict(
        label="Model",
        kind="choice",
        choices=CHOICES,
        help="Qwen3.5-4B translates better, 0.8B several times faster. A text the better one translated is not "
        "translated by the other. Each is downloaded in Data and models (the pictures' reader uses them too).",
        applies="sync",
    ),
    "translation.articles": dict(
        label="Articles",
        kind="choice",
        choices=ARTICLES,
        help="Instant View articles are long: all of them take days of the graphics card (10 million characters on a "
        "large archive, more than every message). When asked, an article is translated by the Translate button on "
        "its page.",
        applies="sync",
    ),
}

MANIFEST = registry.register(
    registry.Plugin(
        name="translate",
        title="Translation",
        contributes={
            "kept.stages": (
                registry.Stage(
                    translate.TranslateStep.phase,
                    "🌐",
                    "Translate",
                    80,
                    "translation on this PC",
                    off=components.off("translate"),
                    held=components.held("translate"),
                ),
            ),  # fmt: skip
            "kept.settings": (
                registry.SettingsSection(
                    key="translation",
                    section=SECTION,
                    declares=DECLARES,
                    defaults=TranslationSettings,
                    parse=parse_settings,
                ),
            ),
            "kept.text-words": ("its translation",),
            "kept.dataflow": (registry.Dataflow(produces=("text:translation",), consumes=("gpu",)),),
            "kept.steps": (_steps,),
            "kept.components": (COMPONENT,),
            "kept.commands": (
                {
                    "translate": (
                        "translation on this PC",
                        {
                            "article": Action(
                                "--capture N",
                                "one archived article (its page /iv/N) translated now, into each language of "
                                "Translation tabs",
                                article_command,
                            )
                        },
                    )
                },
            ),
            "kept.jobs": (
                Job(
                    "translate-article",
                    "Translate an article",
                    "An archived Instant View article translated on this PC, into each language of Translation tabs: "
                    "a tab beside it on its page (Q291).",
                    ("translate", "article"),
                    (Param("capture", "Instant View", "int", "its number: the article's page is /iv/N"),),
                    holds=("translate-article",),
                    power="high",
                ),
            ),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            projections.SERVICE: tuple(projections.service(p) for p in translate.PRODUCERS),
            translate.SUPPLIER: registry.Service(translate.messages, properties={"supplies": "messages"}),
            "translations-of-messages": registry.Service(translate.translations_by_message),
            "translations-of-texts": registry.Service(translate.translations_of_texts),
            "untranslated-texts": registry.Service(translate.untranslated),
            "texts-of-message": registry.Service(translate.texts_of_message),
            "holds-message-texts": registry.Service(translate.holds_texts),
        },
    )
)
