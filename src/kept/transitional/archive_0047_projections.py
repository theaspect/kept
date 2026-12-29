"""Archive schema 46 -> 47: resources and their projections (D236): the tables `texts` and `projections`, empty;
translation is their first user (D237). Nothing else changes.

- From: schema 46. To: schema 47 (texts, projections).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.store import projections
from kept.transitional import ARCHIVE

ARCHIVE[47] = projections.SCHEMA
