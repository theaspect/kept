"""The modules this build carries (D101): the one place that names them. The core's registry imports each; a module
registers its manifest when imported (kept.core.registry). Order: as the settings page lists them."""

MODULES = (
    "kept.steps.speech",  # what is said in videos and voice messages: Whisper
    "kept.steps.ocr.ocr",  # text in pictures and video frames: the vision model, Windows OCR
    "kept.steps.vectors",  # the search index by meaning: the embedding model
    "kept.sources.x.module",  # X: a linked post's thread and its video's captions (FxEmbed, X)
    "kept.sources.telegram.module",  # Telegram: the messages and their files; its own voice transcripts
    "kept.sources.pictures.module",  # pictures and videos moved into kept from folders (D231)
    "kept.extensions.compare.module",  # a folder on this PC against the archive (D116)
    "kept.extensions.people.module",  # faces in the pictures, grouped into people (D144)
    "kept.extensions.tube.module",
    "kept.extensions.otherdisk.module",  # the stored files moved to another disk, a NAS (D256)
    "kept.extensions.backup.module",  # the precious levels copied into one folder apart (D260)
    "kept.extensions.translate.module",  # texts not in your languages, translated on this PC (D237)  # linked videos: YouTube, Rutube, other sites (yt-dlp, D202, D232)
    "kept.extensions.startup.module",  # kept started when the user signs in to Windows: its tray item (D209, D210)
)
