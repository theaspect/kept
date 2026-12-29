"""Translation as a module of its own (D237): its settings ([translation]), its conditions and component (D239), its
circle "🌐 Translate", its producers (D236), its supply of message texts, its step, its tabs on the card and its column
of the word index. The languages are Settings > Links > Translation tabs, as X's Grok reads them."""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kept.core import components, registry
from kept.extensions.translate import translate
from kept.store import projections

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.translate")

CHOICES = {"4b": "Qwen3.5-4B (better)", "0.8b": "Qwen3.5-0.8B (faster)", "none": "None: only X's Grok"}


@dataclass(frozen=True)
class TranslationSettings:
    """Translation on this PC (translate.py)."""

    enabled: bool = True
    model: str = "4b"  # Q279: "allow both, default is 4b"


def parse_settings(values: dict[str, Any]) -> TranslationSettings:
    d = TranslationSettings()
    model = str(values.get("model", d.model))
    return TranslationSettings(bool(values.get("enabled", d.enabled)), model if model in CHOICES else d.model)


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
    return [translate.TranslateStep(translate.Engine(settings.translation.model), settings.links.translations, chat_id)]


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
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            projections.SERVICE: tuple(projections.service(p) for p in translate.PRODUCERS),
            translate.SUPPLIER: registry.Service(translate.messages, properties={"supplies": "messages"}),
            "translations-of-messages": registry.Service(translate.translations_by_message),
            "texts-of-message": registry.Service(translate.texts_of_message),
            "holds-message-texts": registry.Service(translate.holds_texts),
        },
    )
)
