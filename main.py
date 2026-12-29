import argparse
import getpass
import hashlib
import hmac
import secrets
import sqlite3
import string
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "passwords.db"
KEY_PATH = BASE_DIR / ".key"
MASTER_PASSWORD_KEY = "master_password_sha256"


@contextmanager
def database_connection(
    database_path: Path,
) -> Generator[sqlite3.Connection, None, None]:
    connection = sqlite3.connect(database_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(database_path: Path) -> None:
    with database_connection(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                username TEXT NOT NULL,
                password TEXT NOT NULL
            )
            """
        )


def get_master_password_hash(database_path: Path) -> str | None:
    with database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT value FROM settings WHERE key = ?",
            (MASTER_PASSWORD_KEY,),
        ).fetchone()
    return row[0] if row else None


def save_master_password_hash(password_hash: str, database_path: Path) -> None:
    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (MASTER_PASSWORD_KEY, password_hash),
        )


def add_entry(
    name: str,
    username: str,
    encrypted_password: str,
    database_path: Path,
) -> None:
    with database_connection(database_path) as connection:
        connection.execute(
            "INSERT INTO entries (name, username, password) VALUES (?, ?, ?)",
            (name, username, encrypted_password),
        )


def get_entry(
    name: str, database_path: Path
) -> tuple[str, str, str] | None:
    with database_connection(database_path) as connection:
        row = connection.execute(
            "SELECT name, username, password FROM entries WHERE name = ?",
            (name,),
        ).fetchone()
    return row


def list_entries(database_path: Path) -> list[tuple[str, str]]:
    with database_connection(database_path) as connection:
        return connection.execute(
            "SELECT name, username FROM entries ORDER BY name COLLATE NOCASE"
        ).fetchall()


def delete_entry(name: str, database_path: Path) -> bool:
    with database_connection(database_path) as connection:
        cursor = connection.execute("DELETE FROM entries WHERE name = ?", (name,))
    return cursor.rowcount > 0


def encrypt_password(password: str, cipher: Fernet) -> str:
    return cipher.encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_password(encrypted_password: str, cipher: Fernet) -> str:
    return cipher.decrypt(encrypted_password.encode("ascii")).decode("utf-8")


def load_or_create_cipher(key_path: Path, database_path: Path) -> Fernet:
    if key_path.exists():
        return Fernet(key_path.read_bytes())

    with database_connection(database_path) as connection:
        has_entries = connection.execute(
            "SELECT EXISTS(SELECT 1 FROM entries)"
        ).fetchone()[0]
    if has_entries:
        raise RuntimeError(
            f"Файл ключа {key_path.name} отсутствует, а в базе есть записи. "
            "Создание нового ключа не восстановит старые пароли."
        )

    key = Fernet.generate_key()
    key_path.write_bytes(key)
    return Fernet(key)


def authenticate(database_path: Path) -> bool:
    stored_hash = get_master_password_hash(database_path)
    if stored_hash is None:
        password = getpass.getpass("Создайте мастер-пароль: ")
        if not password:
            print("Мастер-пароль не может быть пустым.", file=sys.stderr)
            return False
        confirmation = getpass.getpass("Повторите мастер-пароль: ")
        if password != confirmation:
            print("Пароли не совпадают.", file=sys.stderr)
            return False
        save_master_password_hash(
            hashlib.sha256(password.encode("utf-8")).hexdigest(), database_path
        )
        return True

    password = getpass.getpass("Введите мастер-пароль: ")
    password_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(password_hash, stored_hash):
        print("Неверный мастер-пароль.", file=sys.stderr)
        return False
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Локальный менеджер паролей с шифрованием."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("add", help="добавить новую запись")

    get_parser = commands.add_parser("get", help="получить пароль по названию")
    get_parser.add_argument("name", help="название записи")

    commands.add_parser("list", help="показать названия и логины")

    delete_parser = commands.add_parser("delete", help="удалить запись")
    delete_parser.add_argument("name", help="название записи")

    commands.add_parser("new", help="создать новый пароль")
    return parser


def run_command(command: str, name: str | None, cipher: Fernet) -> int:
    if command == "add":
        entry_name = input("Название/откуда: ").strip()
        username = input("Логин: ").strip()
        password = getpass.getpass("Пароль: ")
        if not entry_name or not username or not password:
            print("Название, логин и пароль не должны быть пустыми.", file=sys.stderr)
            return 1
        try:
            add_entry(
                entry_name,
                username,
                encrypt_password(password, cipher),
                DATABASE_PATH,
            )
        except sqlite3.IntegrityError:
            print("Запись с таким названием уже существует.", file=sys.stderr)
            return 1
        print("Запись добавлена.")
        return 0

    if command == "get":
        entry = get_entry(name or "", DATABASE_PATH)
        if entry is None:
            print("Запись не найдена.", file=sys.stderr)
            return 1
        try:
            password = decrypt_password(entry[2], cipher)
        except InvalidToken:
            print("Не удалось расшифровать пароль: проверьте файл .key.", file=sys.stderr)
            return 1
        print(f"Логин: {entry[1]}")
        print(f"Пароль: {password}")
        return 0

    if command == "list":
        entries = list_entries(DATABASE_PATH)
        if not entries:
            print("Сохранённых записей нет.")
            return 0
        for entry_name, username in entries:
            print(f"{entry_name} — {username}")
        return 0

    if command == "delete":
        if not delete_entry(name or "", DATABASE_PATH):
            print("Запись не найдена.", file=sys.stderr)
            return 1
        print("Запись удалена.")
        return 0

    if command == "new":
        alphabet = string.ascii_letters + string.digits + string.punctuation
        print("Новый пароль: " + "".join(secrets.choice(alphabet) for _ in range(20)))
        return 0

    raise ValueError(f"Неизвестная команда: {command}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        initialize_database(DATABASE_PATH)
        cipher = load_or_create_cipher(KEY_PATH, DATABASE_PATH)
        if not authenticate(DATABASE_PATH):
            return 1
        return run_command(args.command, getattr(args, "name", None), cipher)
    except KeyboardInterrupt:
        print("\nОперация отменена.", file=sys.stderr)
        return 130
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
