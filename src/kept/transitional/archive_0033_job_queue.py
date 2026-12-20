"""Archive schema 32 -> 33: the job queue (D081).

- From: schema 32 (kept 0.1.0 before the queue). To: schema 33.
- Introduced in: 0.1.0 (before the first release; development data only).
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[
    33
] = """CREATE TABLE job_queue (                -- jobs waiting for a resource another run holds (D081), oldest first
        id          INTEGER PRIMARY KEY,
        job         TEXT NOT NULL,          -- a job of jobs.JOBS
        params      TEXT NOT NULL,          -- JSON: the job's parameters, as the Jobs page sends them
        how         TEXT NOT NULL,          -- "web page", "schedule"
        queued_at   TEXT NOT NULL           -- UTC
    )"""
