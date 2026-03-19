"""
Модуль генерации weekly snapshot и Excel-календаря публикаций.
План строится по спискам постов и привязкам каналов.
"""

import math
import os
import random
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from config import CHANNEL_IDS, MESSAGES_FILE, POSTING_TIMES, TIMEZONE, logger
from database import db


def get_week_dates(start_date: Optional[datetime] = None) -> List[datetime]:
    if start_date is None:
        today = datetime.now(TIMEZONE)
        start_date = today - timedelta(days=today.weekday())
    start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
    return [start_date + timedelta(days=i) for i in range(7)]


def get_month_bounds(reference_day: date) -> Tuple[date, date]:
    month_start = reference_day.replace(day=1)
    if reference_day.month == 12:
        next_month = reference_day.replace(year=reference_day.year + 1, month=1, day=1)
    else:
        next_month = reference_day.replace(month=reference_day.month + 1, day=1)
    month_end = next_month - timedelta(days=1)
    return month_start, month_end


def _resolve_slot_times(posts_per_day: int) -> List[str]:
    configured = [f"{t['hour']:02d}:{t['minute']:02d}" for t in POSTING_TIMES]
    if posts_per_day <= len(configured):
        return configured[:posts_per_day]
    # fallback: если пользователь указал больше слотов, чем сконфигурировано
    result = list(configured)
    hour = 8 + len(configured) * 2
    while len(result) < posts_per_day:
        result.append(f"{hour:02d}:00")
        hour += 2
    return result


def _week_slots(week_dates: List[datetime], posts_per_day: int) -> List[Tuple[int, int]]:
    # (day_index, slot_index)
    return [(d, s) for d in range(7) for s in range(posts_per_day)]


def _can_place_post(
    post_id: int,
    day_idx: int,
    schedule_grid: Dict[Tuple[int, int], Optional[int]],
    posts_per_day: int,
    distance_days: int = 2,
) -> bool:
    # no duplicate same day
    for s in range(posts_per_day):
        if schedule_grid.get((day_idx, s)) == post_id:
            return False
    # keep distance in +-2 days
    for d in range(max(0, day_idx - distance_days), min(6, day_idx + distance_days) + 1):
        for s in range(posts_per_day):
            if schedule_grid.get((d, s)) == post_id:
                return False
    return True


def _count_posts_in_day(schedule_grid: Dict[Tuple[int, int], Optional[int]], day_idx: int, posts_per_day: int) -> int:
    return sum(1 for s in range(posts_per_day) if schedule_grid.get((day_idx, s)) is not None)


def _count_posts_in_range(
    schedule_grid: Dict[Tuple[int, int], Optional[int]],
    day_idx: int,
    posts_per_day: int,
    range_days: int = 2,
) -> int:
    count = 0
    for d in range(max(0, day_idx - range_days), min(6, day_idx + range_days) + 1):
        count += _count_posts_in_day(schedule_grid, d, posts_per_day)
    return count


def _remaining_weeks_in_month(week_start: date, month_end: date) -> int:
    current = week_start
    weeks = 0
    while current <= month_end:
        weeks += 1
        current += timedelta(days=7)
    return max(1, weeks)


def _build_channel_week_rows(
    channel_id: int,
    post_list: Dict,
    week_dates: List[datetime],
) -> List[Dict]:
    post_items = db.get_post_items(post_list["id"])
    posts_per_day = int(post_list["posts_per_day"])
    slot_times = _resolve_slot_times(posts_per_day)
    total_slots = len(week_dates) * posts_per_day

    if not post_items:
        logger.warning(f"Список {post_list['name']} пуст. Будут созданы пустые слоты.")
        rows: List[Dict] = []
        for day_idx, day in enumerate(week_dates):
            for slot_idx, slot_time in enumerate(slot_times):
                rows.append(
                    {
                        "channel_id": channel_id,
                        "post_list_id": post_list["id"],
                        "schedule_date": day.date(),
                        "schedule_time": slot_time,
                        "slot_index": slot_idx,
                        "post_item_id": None,
                        "post_title": "—",
                        "markdown_text": "",
                        "photo_name": "",
                    }
                )
        return rows

    week_start = week_dates[0].date()
    week_end = week_dates[-1].date()
    month_start, month_end = get_month_bounds(week_start)
    weeks_left = _remaining_weeks_in_month(week_start, month_end)

    month_counts = db.get_month_planned_counts(
        channel_id=channel_id,
        post_list_id=post_list["id"],
        month_start_date=month_start,
        month_end_date=month_end,
    )
    week_counts: Dict[int, int] = {}

    schedule_grid: Dict[Tuple[int, int], Optional[int]] = {(d, s): None for d in range(7) for s in range(posts_per_day)}

    # Pass 1: целевая месячная частота с вариативностью
    prioritized_items = sorted(
        post_items,
        key=lambda p: (
            0 if month_counts.get(p["id"], 0) == 0 else 1,  # не было в месяце -> вперед
            month_counts.get(p["id"], 0),  # реже использовался в месяце -> вперед
            -int(p["frequency_per_month"]),  # более частые чуть раньше, чтобы успеть разложить
            p["id"],
        ),
    )

    for item in prioritized_items:
        item_id = item["id"]
        month_used = month_counts.get(item_id, 0)
        remaining = max(0, int(item["frequency_per_month"]) - month_used)
        target_this_week = math.ceil(remaining / weeks_left) if remaining > 0 else 0
        placed = 0
        attempts = 0
        while placed < target_this_week and attempts < 100:
            attempts += 1
            best_slots: List[Tuple[int, int, int, int]] = []
            for day_idx in range(7):
                if not _can_place_post(item_id, day_idx, schedule_grid, posts_per_day):
                    continue
                day_load = _count_posts_in_day(schedule_grid, day_idx, posts_per_day)
                if day_load >= posts_per_day:
                    continue
                range_load = _count_posts_in_range(schedule_grid, day_idx, posts_per_day, range_days=2)
                # ищем первый свободный слот дня
                slot_idx = next((s for s in range(posts_per_day) if schedule_grid[(day_idx, s)] is None), -1)
                if slot_idx == -1:
                    continue
                best_slots.append((range_load, day_load, day_idx, slot_idx))

            if not best_slots:
                break

            best_slots.sort(key=lambda t: (t[0], t[1], t[2], t[3]))
            _, _, day_idx, slot_idx = best_slots[0]
            schedule_grid[(day_idx, slot_idx)] = item_id
            placed += 1
            month_counts[item_id] = month_counts.get(item_id, 0) + 1
            week_counts[item_id] = week_counts.get(item_id, 0) + 1

    # Pass 2: дозаполнение с правилом вариативности; пустые слоты допустимы
    all_slots = _week_slots(week_dates, posts_per_day)
    for day_idx, slot_idx in all_slots:
        if schedule_grid[(day_idx, slot_idx)] is not None:
            continue

        candidates = sorted(
            post_items,
            key=lambda p: (
                0 if month_counts.get(p["id"], 0) == 0 else 1,
                month_counts.get(p["id"], 0),
                week_counts.get(p["id"], 0),
                random.random(),
            ),
        )

        chosen = None
        for candidate in candidates:
            if _can_place_post(candidate["id"], day_idx, schedule_grid, posts_per_day):
                chosen = candidate
                break

        if chosen is not None:
            schedule_grid[(day_idx, slot_idx)] = chosen["id"]
            month_counts[chosen["id"]] = month_counts.get(chosen["id"], 0) + 1
            week_counts[chosen["id"]] = week_counts.get(chosen["id"], 0) + 1

    item_by_id = {item["id"]: item for item in post_items}
    rows: List[Dict] = []
    for day_idx, day in enumerate(week_dates):
        for slot_idx, slot_time in enumerate(slot_times):
            post_item_id = schedule_grid.get((day_idx, slot_idx))
            if post_item_id is None:
                rows.append(
                    {
                        "channel_id": channel_id,
                        "post_list_id": post_list["id"],
                        "schedule_date": day.date(),
                        "schedule_time": slot_time,
                        "slot_index": slot_idx,
                        "post_item_id": None,
                        "post_title": "—",
                        "markdown_text": "",
                        "photo_name": "",
                    }
                )
                continue

            item = item_by_id[post_item_id]
            rows.append(
                {
                    "channel_id": channel_id,
                    "post_list_id": post_list["id"],
                    "schedule_date": day.date(),
                    "schedule_time": slot_time,
                    "slot_index": slot_idx,
                    "post_item_id": item["id"],
                    "post_title": item["title"],
                    "markdown_text": item["markdown_text"],
                    "photo_name": item.get("photo_name") or "",
                }
            )
    return rows


def generate_weekly_snapshot(start_date: Optional[datetime] = None) -> Dict[int, List[Dict]]:
    """
    Сгенерировать weekly snapshot для всех привязанных каналов.
    Returns: {channel_id: rows}
    """
    week_dates = get_week_dates(start_date)
    week_start = week_dates[0].date()
    week_end = week_dates[-1].date()

    bindings = db.get_all_channel_bindings()
    if not bindings:
        # миграция для legacy-инсталляций
        default_list_id = db.ensure_default_list_from_messages_json(MESSAGES_FILE)
        if default_list_id is not None:
            for channel_id in CHANNEL_IDS:
                db.bind_channel_to_post_list(channel_id, default_list_id)
        bindings = db.get_all_channel_bindings()

    result: Dict[int, List[Dict]] = {}
    for binding in bindings:
        channel_id = int(binding["channel_id"])
        post_list = db.get_post_list_by_id(int(binding["post_list_id"]))
        if not post_list:
            logger.warning(f"Не найден post_list_id={binding['post_list_id']} для channel={channel_id}")
            continue

        db.clear_weekly_schedule(channel_id, week_start, week_end)
        rows = _build_channel_week_rows(channel_id, post_list, week_dates)
        db.save_weekly_schedule_rows(rows)
        result[channel_id] = rows
        logger.info(f"Сформирован weekly snapshot: channel={channel_id}, rows={len(rows)}")

    return result


def get_planned_posts_for_week() -> List[Dict]:
    """
    Backward-compatible helper для тестов/скриптов.
    Возвращает плоский список по всем каналам.
    """
    week_dates = get_week_dates()
    week_start = week_dates[0].date()
    week_end = week_dates[-1].date()

    rows: List[Dict] = []
    for binding in db.get_all_channel_bindings():
        channel_rows = db.get_schedule_for_channel_week(binding["channel_id"], week_start, week_end)
        for r in channel_rows:
            rows.append(
                {
                    "channel_id": r["channel_id"],
                    "date": datetime.strptime(r["schedule_date"], "%Y-%m-%d").date(),
                    "time": datetime.strptime(r["schedule_time"], "%H:%M").time(),
                    "message_title": r["post_title"] or "—",
                    "message_id": r["post_item_id"],
                }
            )
    rows.sort(key=lambda x: (x["channel_id"], x["date"], x["time"]))
    return rows


def get_planned_posts_for_week_smart() -> List[Dict]:
    """
    Совместимость со старым API.
    """
    return get_planned_posts_for_week()


def create_schedule_excel(output_path: str = "schedule.xlsx") -> str:
    wb = Workbook()
    ws = wb.active
    ws.title = "Календарь"

    week_dates = get_week_dates()
    start_date = week_dates[0]
    end_date = week_dates[-1]
    all_rows = get_planned_posts_for_week()

    title_font = Font(name="Arial", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
    cell_font = Font(name="Arial", size=10)
    title_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_fill = PatternFill(start_color="5B9BD5", end_color="5B9BD5", fill_type="solid")
    alt_fill = PatternFill(start_color="E7E6E6", end_color="E7E6E6", fill_type="solid")
    border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws.merge_cells("A1:F1")
    ws["A1"] = "КАЛЕНДАРЬ КОММУНИКАЦИЙ"
    ws["A1"].font = title_font
    ws["A1"].fill = title_fill
    ws["A1"].alignment = center

    ws.merge_cells("A2:F2")
    ws["A2"] = f"Период: {start_date.strftime('%d.%m.%Y')} - {end_date.strftime('%d.%m.%Y')}"
    ws["A2"].alignment = center

    headers = ["Канал", "Дата", "День недели", "Время", "Название поста", "Статус"]
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=i, value=h)
        c.font = header_font
        c.fill = header_fill
        c.alignment = center
        c.border = border

    day_names_ru = {
        "Monday": "Понедельник",
        "Tuesday": "Вторник",
        "Wednesday": "Среда",
        "Thursday": "Четверг",
        "Friday": "Пятница",
        "Saturday": "Суббота",
        "Sunday": "Воскресенье",
    }

    for idx, row_data in enumerate(all_rows, start=1):
        row = idx + 4
        fill = alt_fill if idx % 2 == 0 else PatternFill()
        values = [
            row_data["channel_id"],
            row_data["date"].strftime("%d.%m.%Y"),
            day_names_ru.get(row_data["date"].strftime("%A"), row_data["date"].strftime("%A")),
            row_data["time"].strftime("%H:%M"),
            row_data["message_title"],
            "Заполнен" if row_data["message_id"] else "Пустой слот",
        ]
        for col, value in enumerate(values, start=1):
            c = ws.cell(row=row, column=col, value=value)
            c.font = cell_font
            c.alignment = left if col == 5 else center
            c.border = border
            c.fill = fill

    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 9
    ws.column_dimensions["E"].width = 48
    ws.column_dimensions["F"].width = 16

    wb.save(output_path)
    logger.info(f"Календарь сохранён: {output_path}")
    return output_path


def generate_schedule_for_subscribers() -> str:
    """
    Перегенерировать snapshot недели и создать Excel для рассылки.
    """
    generate_weekly_snapshot()

    schedules_dir = "schedules"
    if not os.path.exists(schedules_dir):
        os.makedirs(schedules_dir)
    filename = f"calendar_{datetime.now(TIMEZONE).strftime('%Y_%m_%d')}.xlsx"
    filepath = os.path.join(schedules_dir, filename)
    return create_schedule_excel(filepath)


if __name__ == "__main__":
    print("Генерация weekly snapshot и календаря...")
    path = generate_schedule_for_subscribers()
    print(f"Календарь создан: {path}")
