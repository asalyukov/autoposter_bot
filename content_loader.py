"""
Загрузка и валидация контент-таблиц из XLSX/CSV.
"""

import csv
import os
from typing import Dict, List, Tuple

from openpyxl import load_workbook


REQUIRED_FIELDS = ("title", "markdown_text", "photo_name", "frequency_per_month")


def _normalize_header(header: str) -> str:
    value = (header or "").strip().lower()
    aliases = {
        "название поста": "title",
        "название": "title",
        "title": "title",
        "текст поста": "markdown_text",
        "текст": "markdown_text",
        "text": "markdown_text",
        "markdown": "markdown_text",
        "markdown text": "markdown_text",
        "название фото": "photo_name",
        "фото": "photo_name",
        "photo": "photo_name",
        "photo_name": "photo_name",
        "частота": "frequency_per_month",
        "раз в месяц": "frequency_per_month",
        "частота в месяц": "frequency_per_month",
        "frequency per month": "frequency_per_month",
        "frequency_per_month": "frequency_per_month",
    }
    return aliases.get(value, value)


def _validate_row(row: Dict, row_num: int):
    missing = [field for field in REQUIRED_FIELDS if row.get(field) in (None, "")]
    if missing:
        raise ValueError(f"Строка {row_num}: отсутствуют обязательные поля: {', '.join(missing)}")

    try:
        freq = int(float(str(row["frequency_per_month"]).strip()))
    except ValueError as exc:
        raise ValueError(f"Строка {row_num}: некорректная частота '{row['frequency_per_month']}'") from exc

    if freq <= 0:
        raise ValueError(f"Строка {row_num}: частота должна быть > 0")

    row["frequency_per_month"] = freq
    row["title"] = str(row["title"]).strip()
    row["markdown_text"] = str(row["markdown_text"]).strip()
    row["photo_name"] = str(row["photo_name"]).strip()


def _map_headers(headers: List[str]) -> Dict[int, str]:
    mapping: Dict[int, str] = {}
    for idx, header in enumerate(headers):
        key = _normalize_header(str(header))
        if key in REQUIRED_FIELDS:
            mapping[idx] = key
    return mapping


def _validate_mapping(mapping: Dict[int, str]):
    mapped_values = set(mapping.values())
    missing = [field for field in REQUIRED_FIELDS if field not in mapped_values]
    if missing:
        raise ValueError(
            "Не найдены обязательные колонки: "
            + ", ".join(missing)
            + ". Ожидается таблица с колонками: "
            + "Название поста, Текст поста, Название фото, Частота/Раз в месяц."
        )


def parse_posts_file(file_path: str) -> List[Dict]:
    """
    Вернуть список post_items в формате:
    {title, markdown_text, photo_name, frequency_per_month}
    """
    file_lower = file_path.lower()
    if file_lower.endswith(".csv"):
        return _parse_csv(file_path)
    if file_lower.endswith(".xlsx"):
        return _parse_xlsx(file_path)
    raise ValueError("Поддерживаются только .xlsx и .csv")


def _parse_csv(file_path: str) -> List[Dict]:
    with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)

    if not rows:
        raise ValueError("Файл пуст")

    headers = rows[0]
    mapping = _map_headers(headers)
    _validate_mapping(mapping)

    items: List[Dict] = []
    for row_num, row_values in enumerate(rows[1:], start=2):
        if not any(str(cell).strip() for cell in row_values):
            continue
        row = {target: (row_values[idx] if idx < len(row_values) else "") for idx, target in mapping.items()}
        _validate_row(row, row_num)
        items.append(row)

    if not items:
        raise ValueError("В файле нет валидных строк с постами")
    return items


def _parse_xlsx(file_path: str) -> List[Dict]:
    wb = load_workbook(filename=file_path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    if not rows:
        raise ValueError("Файл пуст")

    headers = [str(cell or "") for cell in rows[0]]
    mapping = _map_headers(headers)
    _validate_mapping(mapping)

    items: List[Dict] = []
    for row_num, row_values in enumerate(rows[1:], start=2):
        if not row_values or not any(str(cell or "").strip() for cell in row_values):
            continue
        row = {
            target: (row_values[idx] if idx < len(row_values) and row_values[idx] is not None else "")
            for idx, target in mapping.items()
        }
        _validate_row(row, row_num)
        items.append(row)

    if not items:
        raise ValueError("В файле нет валидных строк с постами")
    return items


def derive_list_name(file_name: str) -> str:
    base = os.path.basename(file_name)
    name, _ = os.path.splitext(base)
    return name.strip() or "uploaded_list"

