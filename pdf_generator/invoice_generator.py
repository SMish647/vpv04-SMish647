import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape
from weasyprint import HTML


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"
INVOICE_ID_FIELDS = {"invoiceid", "id"}


def _records_from_json(data: Any, source: Path) -> list[dict[str, Any]]:
    if isinstance(data, list) and all(isinstance(item, dict) for item in data):
        return data

    if isinstance(data, dict):
        for key in ("invoices", "records", "data"):
            records = data.get(key)
            if isinstance(records, list) and all(
                isinstance(item, dict) for item in records
            ):
                return records
        return [data]

    raise ValueError(f"{source.name}: JSON должен содержать объект или список объектов.")


def _normalize_invoice_records(
    records: list[dict[str, Any]], source: Path
) -> list[dict[str, Any]]:
    if not records:
        raise ValueError(f"{source.name}: файл не содержит записей.")

    normalized_records: list[dict[str, Any]] = []
    for row_number, record in enumerate(records, start=1):
        invoice_id_field = next(
            (
                key
                for key in record
                if re.sub(r"[\s_-]+", "", key).casefold() in INVOICE_ID_FIELDS
            ),
            None,
        )
        if invoice_id_field is None:
            raise ValueError(
                f"{source.name}: в записи {row_number} не найдено поле invoice_id или id."
            )

        invoice_id = str(record[invoice_id_field]).strip()
        if not invoice_id:
            raise ValueError(
                f"{source.name}: пустой invoice id в записи {row_number}."
            )

        normalized_record = dict(record)
        normalized_record["invoice_id"] = invoice_id
        normalized_records.append(normalized_record)
    return normalized_records


def load_data_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.casefold()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as data_file:
            records = list(csv.DictReader(data_file))
    elif suffix == ".json":
        with path.open("r", encoding="utf-8") as data_file:
            records = _records_from_json(json.load(data_file), path)
    else:
        raise ValueError(f"Неподдерживаемый формат файла: {path.name}")

    return _normalize_invoice_records(records, path)


def load_available_data(
    data_dir: Path,
) -> tuple[list[Path], dict[Path, list[dict[str, Any]]], dict[Path, str]]:
    paths = (
        sorted(
            (
                path
                for path in data_dir.iterdir()
                if path.is_file() and path.suffix.casefold() in {".csv", ".json"}
            ),
            key=lambda path: path.name.casefold(),
        )
        if data_dir.is_dir()
        else []
    )
    loaded: dict[Path, list[dict[str, Any]]] = {}
    errors: dict[Path, str] = {}
    for path in paths:
        try:
            loaded[path] = load_data_file(path)
        except (
            OSError,
            UnicodeError,
            csv.Error,
            json.JSONDecodeError,
            ValueError,
        ) as error:
            errors[path] = str(error)
    return paths, loaded, errors


def load_templates(templates_dir: Path) -> tuple[list[Path], dict[Path, str]]:
    if not templates_dir.is_dir():
        return [], {}
    paths = sorted(
        (
            path
            for path in templates_dir.iterdir()
            if path.is_file() and path.suffix.casefold() in {".html", ".htm"}
        ),
        key=lambda path: path.name.casefold(),
    )
    templates: dict[Path, str] = {}
    for path in paths:
        templates[path] = path.read_text(encoding="utf-8")
    return paths, templates


def choose_from_menu(items: list[Any], title: str) -> Any:
    if not items:
        raise ValueError(f"Нет доступных вариантов: {title}.")

    print(f"\n{title}:")
    for index, item in enumerate(items, start=1):
        print(f"  {index}. {item}")

    while True:
        choice = input("Введите номер: ").strip()
        try:
            selected_index = int(choice)
        except ValueError:
            print("Введите номер варианта из списка.")
            continue
        if 1 <= selected_index <= len(items):
            return items[selected_index - 1]
        print(f"Введите число от 1 до {len(items)}.")


def render_invoice(
    template_source: str, records: list[dict[str, Any]], invoice_id: str
) -> str:
    invoice_records = [
        record for record in records if record["invoice_id"] == invoice_id
    ]
    if not invoice_records:
        raise ValueError(f"Чек с invoice id {invoice_id!r} не найден.")

    invoice = dict(invoice_records[0])
    context = dict(invoice)
    context.update(
        {
            "invoice": invoice,
            "records": invoice_records,
            "invoice_id": invoice_id,
        }
    )
    environment = Environment(autoescape=select_autoescape(["html", "htm"]))
    rendered = environment.from_string(template_source).render(context)
    font_style = (
        '<style>body { font-family: "DejaVu Sans", "Roboto", sans-serif; }</style>'
    )
    if "</head>" in rendered:
        return rendered.replace("</head>", f"{font_style}</head>", 1)
    return f"{font_style}{rendered}"


def _safe_filename(value: str) -> str:
    filename = re.sub(r"[^\w.-]+", "_", value, flags=re.UNICODE).strip("._")
    return filename or "invoice"


def create_pdf(
    template_source: str,
    template_path: Path,
    records: list[dict[str, Any]],
    invoice_id: str,
    output_dir: Path,
) -> Path:
    html_content = render_invoice(template_source, records, invoice_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"invoice_{_safe_filename(invoice_id)}.pdf"
    HTML(string=html_content, base_url=template_path.parent.as_uri()).write_pdf(
        output_path
    )
    return output_path


def open_pdf(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True)
    else:
        subprocess.run(["xdg-open", str(path)], check=True)


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    data_paths, loaded_data, data_errors = load_available_data(DATA_DIR)
    template_paths, templates = load_templates(TEMPLATES_DIR)

    print("Доступные файлы с данными:")
    if not data_paths:
        print("  Нет CSV или JSON файлов в папке data.")
    for index, path in enumerate(data_paths, start=1):
        status = "готово" if path in loaded_data else f"ошибка: {data_errors[path]}"
        print(f"  {index}. {path.name} — {status}")

    print("\nДоступные HTML-шаблоны:")
    if not template_paths:
        print("  HTML-шаблоны не найдены в папке templates.")
    for index, path in enumerate(template_paths, start=1):
        print(f"  {index}. {path.name}")

    valid_data_paths = [path for path in data_paths if path in loaded_data]
    if not valid_data_paths or not templates:
        print(
            "\nДля работы нужны хотя бы один корректный CSV/JSON-файл "
            "и один HTML-шаблон.",
            file=sys.stderr,
        )
        return 1

    selected_data_path = choose_from_menu(valid_data_paths, "Выберите файл данных")
    selected_template_path = choose_from_menu(template_paths, "Выберите HTML-шаблон")
    records = loaded_data[selected_data_path]
    invoice_ids = sorted({record["invoice_id"] for record in records})
    invoice_id = choose_from_menu(invoice_ids, "Доступные чеки (invoice id)")

    try:
        pdf_path = create_pdf(
            templates[selected_template_path],
            selected_template_path,
            records,
            invoice_id,
            OUTPUT_DIR,
        )
        print(f"\nPDF создан: {pdf_path}")
        open_pdf(pdf_path)
        print("PDF открыт в системной программе.")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Ошибка при создании или открытии PDF: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nОперация отменена.", file=sys.stderr)
        raise SystemExit(130)
