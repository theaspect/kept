"""Archive schema 50 -> 51: a projection's earlier answers (D252): the table `projection_history`, empty, where
projections.keep puts an answer it replaces with another (an article looked at again keeps every version, Q133).
Nothing else changes.

- From: schema 50. To: schema 51 (projection_history).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.store import projections
from kept.transitional import ARCHIVE

ARCHIVE[51] = projections.HISTORY
