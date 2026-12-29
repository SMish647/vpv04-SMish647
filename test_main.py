import io
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import main
from main import (
    add_entry,
    authenticate,
    decrypt_password,
    delete_entry,
    encrypt_password,
    get_entry,
    get_master_password_hash,
    initialize_database,
    list_entries,
    load_or_create_cipher,
)


class PasswordStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)
        self.database_path = self.directory / "passwords.db"
        self.key_path = self.directory / ".key"
        initialize_database(self.database_path)
        self.cipher = load_or_create_cipher(self.key_path, self.database_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_entries_are_encrypted_and_can_be_retrieved_and_deleted(self) -> None:
        password = "example-password"
        encrypted = encrypt_password(password, self.cipher)
        add_entry("Google", "user@example.com", encrypted, self.database_path)

        entry = get_entry("google", self.database_path)
        self.assertIsNotNone(entry)
        self.assertNotEqual(entry[2], password)
        self.assertEqual(decrypt_password(entry[2], self.cipher), password)
        self.assertEqual(list_entries(self.database_path), [("Google", "user@example.com")])
        self.assertTrue(delete_entry("GOOGLE", self.database_path))
        self.assertIsNone(get_entry("Google", self.database_path))

    def test_missing_key_is_not_regenerated_when_entries_exist(self) -> None:
        add_entry(
            "Google",
            "user@example.com",
            encrypt_password("example-password", self.cipher),
            self.database_path,
        )
        self.key_path.unlink()

        with self.assertRaisesRegex(RuntimeError, "отсутствует"):
            load_or_create_cipher(self.key_path, self.database_path)

    def test_duplicate_names_are_rejected_case_insensitively(self) -> None:
        add_entry("Google", "first-user", "encrypted", self.database_path)

        with self.assertRaises(sqlite3.IntegrityError):
            add_entry("google", "second-user", "encrypted", self.database_path)

    def test_first_login_saves_sha256_hash_and_later_authenticates(self) -> None:
        with patch("main.getpass.getpass", side_effect=["master", "master"]):
            self.assertTrue(authenticate(self.database_path))
        self.assertEqual(
            get_master_password_hash(self.database_path),
            sha256(b"master").hexdigest(),
        )

        with patch("main.getpass.getpass", return_value="master"):
            self.assertTrue(authenticate(self.database_path))
        with (
            patch("main.getpass.getpass", return_value="wrong"),
            redirect_stderr(io.StringIO()),
        ):
            self.assertFalse(authenticate(self.database_path))

    def test_cli_add_and_get_require_master_password(self) -> None:
        output = io.StringIO()
        with (
            patch.object(main, "DATABASE_PATH", self.database_path),
            patch.object(main, "KEY_PATH", self.key_path),
            patch("builtins.input", side_effect=["Google", "user@example.com"]),
            patch("main.getpass.getpass", side_effect=["master", "master", "secret"]),
            redirect_stdout(output),
        ):
            self.assertEqual(main.main(["add"]), 0)
        self.assertIn("Запись добавлена.", output.getvalue())

        output = io.StringIO()
        with (
            patch.object(main, "DATABASE_PATH", self.database_path),
            patch.object(main, "KEY_PATH", self.key_path),
            patch("main.getpass.getpass", return_value="master"),
            redirect_stdout(output),
        ):
            self.assertEqual(main.main(["get", "Google"]), 0)
        self.assertIn("Пароль: secret", output.getvalue())


if __name__ == "__main__":
    unittest.main()
