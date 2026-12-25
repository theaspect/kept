"""Archive schema 43 -> 44: a queued job's number is never given again (the user: "job numbers should be continious
and permanent"): AUTOINCREMENT, and its place in line in a column of its own (a run paused for Low power goes first
without a number below the others'). The jobs queued now keep their numbers and order.

- From: schema 43. To: schema 44 (job_queue made again).
- Introduced in: 1.2.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[44] = """
CREATE TABLE job_queue_numbered (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        place       REAL NOT NULL,
        job         TEXT NOT NULL,
        params      TEXT NOT NULL,
        how         TEXT NOT NULL,
        queued_at   TEXT NOT NULL
    );
INSERT INTO job_queue_numbered (id, place, job, params, how, queued_at)
    SELECT id, id, job, params, how, queued_at FROM job_queue;
DROP TABLE job_queue;
ALTER TABLE job_queue_numbered RENAME TO job_queue;
"""
