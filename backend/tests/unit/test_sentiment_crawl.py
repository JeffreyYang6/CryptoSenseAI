"""The backward news crawl stores whole days only (see `_crawl_back`)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.data import sentiment


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


def _page(*times: str) -> list[dict]:
    return [{"published_on": _ts(t), "title": t} for t in times]


@pytest.fixture
def crawl(monkeypatch):
    """Serve `pages` in order (a RateLimitError instance is raised) and record saved days."""
    saved: dict[datetime, int] = {}

    def run(pages, lts=None, stop_ts=0, max_pages=10):
        queue = list(pages)

        def fake_fetch(symbol, lts=None):
            item = queue.pop(0) if queue else []
            if isinstance(item, Exception):
                raise item
            return item

        def fake_score(articles):
            ts = [datetime.fromtimestamp(a["published_on"], tz=timezone.utc) for a in articles]
            return pd.DataFrame({"ts": ts, "score": [0.5] * len(articles)})

        def fake_upsert(symbol, df):
            for row in df.itertuples(index=False):
                assert row.ts not in saved, f"{row.ts} saved twice"
                saved[row.ts.to_pydatetime()] = int(row.sample_size)
            return len(df)

        monkeypatch.setattr(sentiment, "_fetch_articles", fake_fetch)
        monkeypatch.setattr(sentiment, "_score_articles", fake_score)
        monkeypatch.setattr(sentiment, "upsert_sentiment", fake_upsert)
        result = sentiment._crawl_back("BTC/USD", lts, stop_ts, max_pages)
        return result, saved

    return run


def test_day_split_across_pages_is_saved_whole(crawl):
    pages = [
        _page("2026-01-03T10:00", "2026-01-03T08:00", "2026-01-03T06:00", "2026-01-02T20:00", "2026-01-02T18:00"),
        _page("2026-01-02T12:00", "2026-01-02T06:00", "2026-01-02T01:00", "2026-01-01T23:00"),
        [],  # end of the archive: the held-back day is complete
    ]
    (rows, pages_fetched, rate_limited), saved = crawl(pages)
    assert saved == {datetime(2026, 1, 3): 3, datetime(2026, 1, 2): 5, datetime(2026, 1, 1): 1}
    assert (rows, pages_fetched, rate_limited) == (3, 3, False)


def test_rate_limit_drops_only_the_day_in_progress(crawl):
    pages = [
        _page("2026-01-03T10:00", "2026-01-02T20:00"),
        sentiment.RateLimitError("over your rate limit"),
    ]
    (rows, _, rate_limited), saved = crawl(pages)
    assert saved == {datetime(2026, 1, 3): 1}  # 01-02 may have more on the next page
    assert rate_limited and rows == 1


def test_today_is_never_saved(crawl):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    day = timedelta(days=1)
    iso = lambda d, h: (d + timedelta(hours=h)).isoformat()  # noqa: E731
    pages = [_page(iso(today, 0.5), iso(today - day, 12), iso(today - day, 3), iso(today - 2 * day, 22))]
    stop = int((today - day).replace(tzinfo=timezone.utc).timestamp())  # what ingest_latest passes
    (_, pages_fetched, _), saved = crawl(pages, stop_ts=stop)
    assert saved == {today - day: 2}
    assert pages_fetched == 1
