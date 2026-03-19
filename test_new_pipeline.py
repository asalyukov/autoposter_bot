"""
Smoke-тест нового пайплайна: списки постов, привязки каналов и weekly snapshot.
"""

from datetime import datetime

from database import db
from schedule_generator import generate_weekly_snapshot, get_planned_posts_for_week


def run():
    list_name = "smoke_pipeline_list"
    post_list_id = db.upsert_post_list(list_name, posts_per_day=3)
    db.replace_post_items(
        post_list_id,
        [
            {
                "title": "Пост A",
                "markdown_text": "**Жирный** текст A",
                "photo_name": "photo_a.jpg",
                "frequency_per_month": 4,
            },
            {
                "title": "Пост B",
                "markdown_text": "*Курсив* текст B",
                "photo_name": "photo_b.jpg",
                "frequency_per_month": 2,
            },
            {
                "title": "Пост C",
                "markdown_text": "Обычный текст C",
                "photo_name": "photo_c.jpg",
                "frequency_per_month": 1,
            },
        ],
    )

    test_channel = -1000000000001
    db.bind_channel_to_post_list(test_channel, post_list_id)

    snapshots = generate_weekly_snapshot()
    assert test_channel in snapshots, "Snapshot для тестового канала не создан"
    rows = snapshots[test_channel]
    assert len(rows) == 21, "Ожидалось 7 * 3 = 21 строка для posts_per_day=3"

    flattened = get_planned_posts_for_week()
    channel_rows = [r for r in flattened if r["channel_id"] == test_channel]
    assert channel_rows, "Нет строк в плоском weekly списке для тестового канала"

    print("OK: weekly snapshot pipeline")
    print(f"rows={len(rows)} channel_rows={len(channel_rows)} generated_at={datetime.now()}")


if __name__ == "__main__":
    run()

