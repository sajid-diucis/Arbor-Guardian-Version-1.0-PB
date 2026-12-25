from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np

LEARNED_T_DEFAULT_MIN = 15.0
LEARNED_T_MIN_TRIPS = 14
LEARNED_T_WINDOW = 28
LEARNED_T_FLOOR_MIN = 8.0
LEARNED_T_CEILING_MIN = 30.0


class LearnedBathroomTime:
    """T_i,95 learned from the last 28 finished night trips, persisted in SQLite.

    Fewer than 14 trips keeps the 15 min default; the learned value is hard-clamped
    to [8, 30] so learning can never relax the bathroom-window safety envelope.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.path = str(db_path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bathroom_trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_key TEXT NOT NULL,
                duration_min REAL NOT NULL
            )
            """
        )

    def record_trip(self, person_key: str, duration_min: float) -> None:
        self.conn.execute(
            "INSERT INTO bathroom_trips (person_key, duration_min) VALUES (?, ?)",
            (person_key, float(duration_min)),
        )
        self.conn.execute(
            """
            DELETE FROM bathroom_trips
            WHERE person_key = ? AND id NOT IN (
                SELECT id FROM bathroom_trips WHERE person_key = ?
                ORDER BY id DESC LIMIT ?
            )
            """,
            (person_key, person_key, LEARNED_T_WINDOW),
        )

    def learned_minutes(self, person_key: str) -> float:
        rows = self.conn.execute(
            """
            SELECT duration_min FROM bathroom_trips WHERE person_key = ?
            ORDER BY id DESC LIMIT ?
            """,
            (person_key, LEARNED_T_WINDOW),
        ).fetchall()
        if len(rows) < LEARNED_T_MIN_TRIPS:
            return LEARNED_T_DEFAULT_MIN
        value = float(np.percentile([float(row[0]) for row in rows], 95))
        return min(LEARNED_T_CEILING_MIN, max(LEARNED_T_FLOOR_MIN, value))

    def close(self) -> None:
        self.conn.close()
