"""Archive schema 40 -> 41: times written as Unix seconds made ISO again (D182). sync.py had two `_now`: the later,
returning Unix seconds for the incremental sync's cutoff, replaced the ISO one, so the rows sync wrote got digits
for their time ("1766300000") where every other writer and every reader keep ISO 8601 ("2026-12-21T02:30:00+00:00",
as `datetime.isoformat(timespec="seconds")` writes it in UTC). Found by the type checker (D181): 64,874 of 103,105
file rows on the user's archive. Only a value of digits alone is rewritten; an ISO one is left as it is.

- From: schema 40. To: schema 41 (no table changes: values only).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

_COLUMNS = (
    ("message_files", "updated_at"),
    ("chat_photos", "updated_at"),
    ("user_photos", "updated_at"),
    ("download_recoveries", "recovered_at"),
    ("chats", "fetched_at"),
)

ARCHIVE[41] = "\n".join(
    f"UPDATE {table} SET {column} = strftime('%Y-%m-%dT%H:%M:%S+00:00', CAST({column} AS INTEGER), 'unixepoch') "
    f"WHERE {column} != '' AND {column} NOT GLOB '*[^0-9]*';"
    for table, column in _COLUMNS
)
