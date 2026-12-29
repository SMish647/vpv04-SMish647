"""Tkinter interface and due-reminder popups."""

import sqlite3
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from db import (
    RECURRENCE_INTERVALS,
    STATUSES,
    Reminder,
    add_reminder,
    delete_reminder,
    initialize_database,
    list_reminders,
    process_due_reminders,
    set_status,
)


DATABASE_PATH = Path(__file__).resolve().parent / "reminders.db"
DATE_FORMAT = "%Y-%m-%d %H:%M"
POLL_INTERVAL_MS = 15_000


class ReminderApp:
    def __init__(self, root: tk.Tk, database_path: Path = DATABASE_PATH) -> None:
        self.root = root
        self.database_path = database_path
        self.root.title("Напоминания")
        self.root.geometry("920x480")
        self.root.minsize(650, 360)
        self._build_interface()
        self.refresh_reminders()
        self.root.after(500, self.check_due_reminders)

    def _build_interface(self) -> None:
        container = ttk.Frame(self.root, padding=12)
        container.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(container)
        toolbar.pack(fill=tk.X, pady=(0, 10))
        ttk.Button(toolbar, text="Добавить", command=self.add_dialog).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(toolbar, text="Удалить", command=self.remove_selected).pack(
            side=tk.LEFT, padx=6
        )
        ttk.Button(
            toolbar, text="Отметить готовым", command=lambda: self.change_status("Готово")
        ).pack(side=tk.LEFT, padx=6)
        ttk.Button(
            toolbar, text="Отменить", command=lambda: self.change_status("Отменено")
        ).pack(side=tk.LEFT, padx=6)

        ttk.Label(toolbar, text="Фильтр:").pack(side=tk.LEFT, padx=(18, 5))
        self.filter_var = tk.StringVar(value="Все")
        filter_box = ttk.Combobox(
            toolbar,
            textvariable=self.filter_var,
            values=("Все", *STATUSES),
            state="readonly",
            width=14,
        )
        filter_box.pack(side=tk.LEFT)
        filter_box.bind("<<ComboboxSelected>>", lambda _event: self.refresh_reminders())

        columns = ("title", "due_at", "status", "recurrence", "description")
        self.table = ttk.Treeview(
            container, columns=columns, show="headings", selectmode="browse"
        )
        self.table.heading("title", text="Заголовок")
        self.table.heading("due_at", text="Дата и время")
        self.table.heading("status", text="Статус")
        self.table.heading("recurrence", text="Повтор")
        self.table.heading("description", text="Описание")
        self.table.column("title", width=145)
        self.table.column("due_at", width=135, anchor=tk.CENTER)
        self.table.column("status", width=95, anchor=tk.CENTER)
        self.table.column("recurrence", width=105, anchor=tk.CENTER)
        self.table.column("description", width=330)
        scrollbar = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.table.bind("<Double-1>", self.show_selected_details)

    def refresh_reminders(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        status = self.filter_var.get()
        for reminder in list_reminders(
            self.database_path, None if status == "Все" else status
        ):
            self.table.insert(
                "",
                tk.END,
                iid=str(reminder.id),
                values=(
                    reminder.title,
                    reminder.due_at.strftime(DATE_FORMAT),
                    reminder.status,
                    reminder.recurrence or "Одноразовое",
                    reminder.description,
                ),
            )

    def selected_id(self) -> int | None:
        selection = self.table.selection()
        return int(selection[0]) if selection else None

    def add_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Новое напоминание")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)
        title_var = tk.StringVar()
        due_var = tk.StringVar(value=datetime.now().strftime(DATE_FORMAT))
        repeat_type_var = tk.StringVar(value="Одноразовое")
        recurrence_var = tk.StringVar(value="Ежедневно")
        ttk.Label(frame, text="Заголовок:").grid(row=0, column=0, sticky=tk.W, pady=4)
        title_entry = ttk.Entry(frame, textvariable=title_var, width=48)
        title_entry.grid(row=0, column=1, sticky=tk.EW, pady=4)
        ttk.Label(frame, text="Описание:").grid(row=1, column=0, sticky=tk.NW, pady=4)
        description_box = tk.Text(frame, width=48, height=5, wrap=tk.WORD)
        description_box.grid(row=1, column=1, sticky=tk.EW, pady=4)
        ttk.Label(frame, text="Дата и время:").grid(row=2, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=due_var, width=48).grid(
            row=2, column=1, sticky=tk.EW, pady=4
        )
        ttk.Label(frame, text="Формат: ГГГГ-ММ-ДД ЧЧ:ММ").grid(
            row=3, column=1, sticky=tk.W
        )
        ttk.Label(frame, text="Повторение:").grid(
            row=4, column=0, sticky=tk.W, pady=4
        )
        repeat_type_box = ttk.Combobox(
            frame,
            textvariable=repeat_type_var,
            values=("Одноразовое", "Повторяющееся"),
            state="readonly",
            width=45,
        )
        repeat_type_box.grid(row=4, column=1, sticky=tk.EW, pady=4)
        ttk.Label(frame, text="Интервал:").grid(
            row=5, column=0, sticky=tk.W, pady=4
        )
        recurrence_box = ttk.Combobox(
            frame,
            textvariable=recurrence_var,
            values=tuple(RECURRENCE_INTERVALS),
            state="disabled",
            width=45,
        )
        recurrence_box.grid(row=5, column=1, sticky=tk.EW, pady=4)

        def update_recurrence_state(_event: tk.Event | None = None) -> None:
            recurrence_box.configure(
                state="readonly"
                if repeat_type_var.get() == "Повторяющееся"
                else "disabled"
            )

        repeat_type_box.bind("<<ComboboxSelected>>", update_recurrence_state)

        def save() -> None:
            title = title_var.get().strip()
            try:
                due_at = datetime.strptime(due_var.get().strip(), DATE_FORMAT)
                recurrence = (
                    recurrence_var.get()
                    if repeat_type_var.get() == "Повторяющееся"
                    else None
                )
                add_reminder(
                    self.database_path,
                    title,
                    description_box.get("1.0", tk.END).strip(),
                    due_at,
                    recurrence,
                )
            except ValueError as error:
                messagebox.showerror("Некорректные данные", str(error), parent=dialog)
                return
            except sqlite3.Error as error:
                messagebox.showerror("Ошибка базы данных", str(error), parent=dialog)
                return
            dialog.destroy()
            self.refresh_reminders()

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, sticky=tk.E, pady=(10, 0))
        ttk.Button(buttons, text="Сохранить", command=save).pack(side=tk.LEFT, padx=4)
        ttk.Button(buttons, text="Закрыть", command=dialog.destroy).pack(side=tk.LEFT)
        frame.columnconfigure(1, weight=1)
        title_entry.focus_set()

    def remove_selected(self) -> None:
        reminder_id = self.selected_id()
        if reminder_id is None:
            messagebox.showinfo("Напоминания", "Выберите напоминание.")
            return
        if messagebox.askyesno("Удалить", "Удалить выбранное напоминание?"):
            delete_reminder(self.database_path, reminder_id)
            self.refresh_reminders()

    def change_status(self, status: str) -> None:
        reminder_id = self.selected_id()
        if reminder_id is None:
            messagebox.showinfo("Напоминания", "Выберите напоминание.")
            return
        if not set_status(self.database_path, reminder_id, status):
            messagebox.showinfo(
                "Напоминания",
                "Статус этого напоминания уже нельзя изменить.",
            )
        self.refresh_reminders()

    def show_selected_details(self, _event: tk.Event | None = None) -> None:
        reminder_id = self.selected_id()
        if reminder_id is None:
            return
        reminder = next(
            (item for item in list_reminders(self.database_path) if item.id == reminder_id),
            None,
        )
        if reminder is not None:
            messagebox.showinfo(
                reminder.title,
                f"{reminder.description or 'Нет описания'}\n\n"
                f"Срабатывание: {reminder.due_at.strftime(DATE_FORMAT)}\n"
                f"Статус: {reminder.status}\n"
                f"Повторение: {reminder.recurrence or 'Одноразовое'}",
            )

    def check_due_reminders(self) -> None:
        try:
            for reminder in process_due_reminders(self.database_path):
                self.show_notification(reminder)
            self.refresh_reminders()
        except sqlite3.Error as error:
            messagebox.showerror("Ошибка базы данных", str(error), parent=self.root)
        finally:
            self.root.after(POLL_INTERVAL_MS, self.check_due_reminders)

    def show_notification(self, reminder: Reminder) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("Напоминание")
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        popup.geometry("360x180")
        popup.protocol("WM_DELETE_WINDOW", popup.destroy)

        frame = ttk.Frame(popup, padding=16)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            frame, text=reminder.title, font=("Segoe UI", 12, "bold"), wraplength=320
        ).pack(anchor=tk.W)
        ttk.Label(
            frame,
            text=reminder.description or "Время напоминания.",
            wraplength=320,
        ).pack(anchor=tk.W, pady=(8, 12))
        ttk.Button(frame, text="Закрыть", command=popup.destroy).pack(anchor=tk.E)
        popup.lift()
        popup.focus_force()


def main() -> None:
    initialize_database(DATABASE_PATH)
    root = tk.Tk()
    ReminderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
