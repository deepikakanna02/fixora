"""History filters and the dashboard aggregates: cost, trends, categories."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models import FailureRecord

NOW = datetime.now(timezone.utc)


@pytest.fixture
async def seeded(db_session):
    rows = [
        # (days ago, category, job, source, prompt, completion, cost)
        (0, "BUILD_ERROR", "api", "jenkins", 1000, 200, 0.0002),
        (0, "TEST_FAILURE", "web", "github", 800, 100, 0.0001),
        (2, "BUILD_ERROR", "api", "jenkins", 1200, 300, 0.0003),
        (40, "DEPENDENCY_ERROR", "worker", "upload", 900, 150, 0.0004),
        (1, None, "api", "api", 0, 0, 0.0),  # still pending: no category yet
    ]
    for days, category, job, source, pt, ct, cost in rows:
        db_session.add(FailureRecord(
            job_name=job, build_number=days, source=source, category=category,
            status="completed" if category else "pending",
            prompt_tokens=pt, completion_tokens=ct, estimated_cost_usd=cost,
            timestamp=NOW - timedelta(days=days, minutes=5)))
    await db_session.commit()


async def test_cost_totals_by_window(client, seeded):
    body = (await client.get("/failures/stats/cost")).json()
    assert body["all_time"]["analyzed_count"] == 5
    assert body["all_time"]["prompt_tokens"] == 3900
    assert body["all_time"]["total_tokens"] == 3900 + 750
    assert body["all_time"]["cost_usd"] == pytest.approx(0.001)
    assert body["last_30_days"]["analyzed_count"] == 4  # the 40-day-old one is out
    assert body["currency"] == "USD"


async def test_trends_fill_every_day_and_split_by_category(client, seeded):
    days = (await client.get("/failures/stats/trends", params={"days": 7})).json()
    assert len(days) == 7
    assert days[-1]["date"] == NOW.date().isoformat()
    assert sum(d["count"] for d in days) == 4
    today = days[-1]
    assert today["categories"] == {"BUILD_ERROR": 1, "TEST_FAILURE": 1}
    assert any(d["categories"].get("UNKNOWN") == 1 for d in days)  # the pending one


@pytest.mark.parametrize("days", [0, 91])
async def test_trend_window_is_bounded(client, days):
    resp = await client.get("/failures/stats/trends", params={"days": days})
    assert resp.status_code == 422 and resp.json()["code"] == "validation_error"


async def test_categories_count_only_analysed_failures(client, seeded):
    body = (await client.get("/failures/stats/categories")).json()
    assert body[0] == {"category": "BUILD_ERROR", "count": 2}
    assert sum(c["count"] for c in body) == 4


@pytest.mark.parametrize("params, expected", [
    ({"job_name": "ap"}, 3),            # substring match
    ({"category": "build_error"}, 2),   # case-insensitive category
    ({"source": "github"}, 1),
    ({"page_size": 2}, 5),              # total ignores paging
])
async def test_history_filters(client, seeded, params, expected):
    body = (await client.get("/failures", params=params)).json()
    assert body["total"] == expected
    assert len(body["items"]) == min(expected, params.get("page_size", 20))


async def test_history_is_newest_first_and_pages(client, seeded):
    first = (await client.get("/failures", params={"page_size": 2})).json()
    second = (await client.get("/failures", params={"page_size": 2, "page": 2})).json()
    stamps = [i["timestamp"] for i in first["items"] + second["items"]]
    assert stamps == sorted(stamps, reverse=True)
    assert {i["id"] for i in first["items"]}.isdisjoint({i["id"] for i in second["items"]})
