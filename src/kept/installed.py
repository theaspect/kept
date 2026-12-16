"""The modules this build carries (D101): the one place that names them. The core's registry imports each; a module
registers its manifest when imported (kept.core.registry). Order: as the settings page lists them."""

MODULES = (
    "kept.steps.speech",    # what is said in videos and voice messages: Whisper
    "kept.steps.ocr",       # text in pictures and video frames: the vision model, Windows OCR
    "kept.steps.vectors",   # the search index by meaning: the embedding model
)
