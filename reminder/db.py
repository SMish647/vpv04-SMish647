"""SQLite persistence for the reminder application."""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator


STATUSES = ("Ожидает", "Готово", "Просрочено", "Отменено")
RECURRENCE_INTERVALS = {"Ежедневно": 1, "Еженедельно": 7}


@dataclass(frozen=True)
class Reminder:
    id: int
    title: str
    description: str
    due_at: datetime
    status: str
    recurrence: str | None


@contextmanager
def _connection(database_path: Path) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with _connection(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                due_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Ожидает'
                    CHECK (status IN ('Ожидает', 'Готово', 'Просрочено', 'Отменено')),
                notified_at TEXT,
                recurrence TEXT CHECK (
                    recurrence IS NULL OR recurrence IN ('Ежедневно', 'Еженедельно')
                )
            )
            """
        )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(reminders)").fetchall()
        }
        if "recurrence" not in columns:
            connection.execute(
                "ALTER TABLE reminders ADD COLUMN recurrence TEXT "
                "CHECK (recurrence IS NULL OR recurrence IN "
                "('Ежедневно', 'Еженедельно'))"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS reminders_due_at_idx "
            "ON reminders (due_at, status)"
        )


def _to_reminder(row: sqlite3.Row) -> Reminder:
    return Reminder(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        due_at=datetime.fromisoformat(row["due_at"]),
        status=row["status"],
        recurrence=row["recurrence"],
    )


def add_reminder(
    database_path: Path,
    title: str,
    description: str,
    due_at: datetime,
    recurrence: str | None = None,
) -> int:
    if not title.strip():
        raise ValueError("Заголовок не должен быть пустым.")
    if due_at.tzinfo is not None:
        raise ValueError("Укажите местное время без часового пояса.")
    if recurrence is not None and recurrence not in RECURRENCE_INTERVALS:
        raise ValueError(f"Неизвестный интервал повторения: {recurrence}")

    with _connection(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO reminders (title, description, due_at, recurrence)
            VALUES (?, ?, ?, ?)
            """,
            (
                title.strip(),
                description.strip(),
                due_at.isoformat(timespec="seconds"),
                recurrence,
            ),
        )
        return int(cursor.lastrowid)


def list_reminders(database_path: Path, status: str | None = None) -> list[Reminder]:
    if status is not None and status not in STATUSES:
        raise ValueError(f"Неизвестный статус: {status}")

    with _connection(database_path) as connection:
        if status is None:
            rows = connection.execute(
                "SELECT * FROM reminders ORDER BY due_at, id"
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM reminders WHERE status = ? ORDER BY due_at, id",
                (status,),
            ).fetchall()
    return [_to_reminder(row) for row in rows]


def delete_reminder(database_path: Path, reminder_id: int) -> bool:
    with _connection(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM reminders WHERE id = ?", (reminder_id,)
        )
    return cursor.rowcount > 0


def set_status(database_path: Path, reminder_id: int, status: str) -> bool:
    if status not in ("Готово", "Отменено"):
        raise ValueError("Можно установить только статус «Готово» или «Отменено».")

    with _connection(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE reminders SET status = ?
            WHERE id = ? AND status IN ('Ожидает', 'Просрочено')
            """,
            (status, reminder_id),
        )
    return cursor.rowcount > 0


def process_due_reminders(
    database_path: Path, now: datetime | None = None
) -> list[Reminder]:
    current_time = now or datetime.now()
    timestamp = current_time.isoformat(timespec="seconds")
    due_reminders: list[Reminder] = []
    with _connection(database_path) as connection:
        rows = connection.execute(
            """
            SELECT * FROM reminders
            WHERE status = 'Ожидает' AND due_at <= ?
            ORDER BY due_at, id
            """,
            (timestamp,),
        ).fetchall()
        for row in rows:
            reminder = _to_reminder(row)
            if reminder.recurrence is None:
                connection.execute(
                    """
                    UPDATE reminders SET status = 'Просрочено', notified_at = ?
                    WHERE id = ? AND status = 'Ожидает'
                    """,
                    (timestamp, reminder.id),
                )
                due_reminders.append(
                    Reminder(
                        id=reminder.id,
                        title=reminder.title,
                        description=reminder.description,
                        due_at=reminder.due_at,
                        status="Просрочено",
                        recurrence=None,
                    )
                )
                continue

            interval_days = RECURRENCE_INTERVALS[reminder.recurrence]
            interval = timedelta(days=interval_days)
            elapsed = current_time - reminder.due_at
            intervals_to_advance = elapsed // interval + 1
            next_due_at = reminder.due_at + interval * intervals_to_advance
            connection.execute(
                """
                UPDATE reminders SET due_at = ?, notified_at = NULL
                WHERE id = ? AND status = 'Ожидает'
                """,
                (next_due_at.isoformat(timespec="seconds"), reminder.id),
            )
            due_reminders.append(reminder)
    return due_reminders
