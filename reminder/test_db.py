from contextlib import closing
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from db import (
    add_reminder,
    delete_reminder,
    initialize_database,
    list_reminders,
    process_due_reminders,
    set_status,
)


class ReminderDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "reminders.db"
        initialize_database(self.database_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_due_reminder_becomes_overdue_and_notifies_only_once(self) -> None:
        due_at = datetime(2026, 12, 29, 10, 0)
        reminder_id = add_reminder(
            self.database_path, "Позвонить", "Проверить задачу", due_at
        )

        first_due = process_due_reminders(
            self.database_path, due_at + timedelta(minutes=1)
        )
        second_due = process_due_reminders(
            self.database_path, due_at + timedelta(minutes=2)
        )

        self.assertEqual([reminder_id], [item.id for item in first_due])
        self.assertEqual([], second_due)
        self.assertEqual("Просрочено", list_reminders(self.database_path)[0].status)

    def test_status_changes_and_delete(self) -> None:
        reminder_id = add_reminder(
            self.database_path, "Встреча", "", datetime(2027, 1, 1, 9, 0)
        )

        self.assertTrue(set_status(self.database_path, reminder_id, "Готово"))
        self.assertFalse(set_status(self.database_path, reminder_id, "Отменено"))
        self.assertEqual("Готово", list_reminders(self.database_path)[0].status)
        self.assertTrue(delete_reminder(self.database_path, reminder_id))
        self.assertFalse(list_reminders(self.database_path))

    def test_status_filter(self) -> None:
        add_reminder(self.database_path, "A", "", datetime(2027, 1, 1, 9, 0))
        second_id = add_reminder(
            self.database_path, "B", "", datetime(2027, 1, 1, 10, 0)
        )
        set_status(self.database_path, second_id, "Отменено")

        self.assertEqual(["Отменено"], [
            item.status for item in list_reminders(self.database_path, "Отменено")
        ])

    def test_recurring_reminders_advance_to_the_next_future_occurrence(self) -> None:
        due_at = datetime(2026, 12, 1, 9, 0)
        daily_id = add_reminder(
            self.database_path, "Каждый день", "", due_at, "Ежедневно"
        )
        weekly_id = add_reminder(
            self.database_path, "Каждую неделю", "", due_at, "Еженедельно"
        )
        now = due_at + timedelta(days=10)

        due_reminders = process_due_reminders(self.database_path, now)
        saved = {item.id: item for item in list_reminders(self.database_path)}

        self.assertEqual({daily_id, weekly_id}, {item.id for item in due_reminders})
        self.assertEqual(due_at + timedelta(days=11), saved[daily_id].due_at)
        self.assertEqual(due_at + timedelta(days=14), saved[weekly_id].due_at)
        self.assertEqual("Ожидает", saved[daily_id].status)
        self.assertEqual("Ежедневно", saved[daily_id].recurrence)
        self.assertEqual([], process_due_reminders(self.database_path, now))

    def test_initialize_migrates_database_without_recurrence_column(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        with closing(sqlite3.connect(legacy_path)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE reminders (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        due_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'Ожидает',
                        notified_at TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO reminders (title, due_at)
                    VALUES ('Старое напоминание', '2027-01-01T09:00:00')
                    """
                )

        initialize_database(legacy_path)

        migrated = list_reminders(legacy_path)[0]
        self.assertEqual("Старое напоминание", migrated.title)
        self.assertIsNone(migrated.recurrence)


if __name__ == "__main__":
    unittest.main()
