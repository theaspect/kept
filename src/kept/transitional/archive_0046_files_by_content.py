"""Archive schema 45 -> 46: the files found by their content (D235, Q274): an index on message_files.sha256, for a
card's "also in" (the same picture in another chat) and the folder comparison's "also in kept". Nothing else changes.

- From: schema 45. To: schema 46 (message_files_by_content).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[46] = """
CREATE INDEX IF NOT EXISTS message_files_by_content ON message_files (sha256, status);
"""
