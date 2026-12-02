"""Executor: decision rule, position accounting, Kraken signing, a full paper tick."""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import BotState, Prediction, Trade
from app.models.predictor import Signal
from app.trading import executor
from app.trading.executor import Order, Position, closed_candles, decide, position_from_trades
from app.trading.kraken import sign

MIN = 0.00005


def _decide(signal, pos, price=100.0, cash=1000.0, max_usd=None, stop=None):
    return decide(
        signal, pos, price, cash_available=cash, max_position_usd=max_usd, stop_loss_pct=stop, fee=0.0, min_qty=MIN
    )


def test_buy_when_flat_uses_cash_capped_by_max_position():
    assert _decide("BUY", Position()) == Order("BUY", 10.0, "signal")
    assert _decide("BUY", Position(), max_usd=250) == Order("BUY", 2.5, "signal")


def test_buy_when_long_does_not_add():
    assert _decide("BUY", Position(qty=1, avg_entry=100)) is None


def test_sell_exits_and_hold_keeps():
    long = Position(qty=2, avg_entry=100)
    assert _decide("SELL", long) == Order("SELL", 2, "signal")
    assert _decide("HOLD", long) is None
    assert _decide("SELL", Position()) is None  # already flat


def test_stop_loss_overrides_buy_and_hold():
    long = Position(qty=1, avg_entry=100)
    assert _decide("HOLD", long, price=91, stop=0.08) == Order("SELL", 1, "stop_loss")
    assert _decide("BUY", long, price=93, stop=0.08) is None  # above the stop


def test_buy_below_exchange_minimum_is_skipped():
    assert _decide("BUY", Position(), price=100_000, cash=1) is None


def _t(side, qty, price, fee=0.0, i=0):
    return Trade(id=i, side=side, qty=qty, price=price, fee=fee, created_at=datetime(2026, 1, 1) + timedelta(hours=i))


def test_position_round_trip():
    pos = position_from_trades([_t("BUY", 1, 100, fee=1, i=1), _t("BUY", 1, 200, i=2)])
    assert pos.qty == 2 and pos.avg_entry == 150 and pos.net_invested == 301
    pos = position_from_trades([_t("BUY", 1, 100, fee=1, i=1), _t("SELL", 1, 120, fee=1, i=2)])
    assert pos.qty == 0 and pos.avg_entry is None and pos.net_invested == pytest.approx(-18)


def test_closed_candles_drops_forming_day():
    idx = pd.to_datetime(["2026-11-26", "2026-11-27", "2026-11-28"])
    df = pd.DataFrame({"close": [1, 2, 3]}, index=idx)
    assert list(closed_candles(df, datetime(2026, 11, 28, 0, 5)).index) == list(idx[:2])
    assert closed_candles(pd.DataFrame(), datetime(2026, 11, 28)).empty  # nothing stored yet


def test_kraken_signature_matches_docs_example():
    # Example from Kraken's REST authentication docs.
    secret = "kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg=="
    nonce = "1616492376594"
    postdata = "nonce=1616492376594&ordertype=limit&pair=XBTUSD&price=37500&type=buy&volume=1.25"
    assert sign("/0/private/AddOrder", postdata, nonce, secret) == (
        "4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ=="
    )


# ---------- full paper tick on SQLite ----------


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(executor, "SessionLocal", Session)
    monkeypatch.setattr(executor.settings, "live_trading", False)
    monkeypatch.setattr(executor.settings, "paper_starting_cash", 1000.0)
    monkeypatch.setattr(executor.settings, "paper_fee", 0.0)
    monkeypatch.setattr(executor.settings, "max_position_usd", None)
    monkeypatch.setattr(executor.settings, "stop_loss_pct", None)
    return Session


@pytest.fixture
def market(monkeypatch):
    """Candles through 11-27 plus a forming 11-28 candle; the signal is settable."""
    import app.api.routes.candles as candles_mod
    import app.api.routes.sentiment as sentiment_mod
    import app.models.predictor as predictor_mod

    idx = pd.to_datetime(["2026-11-26", "2026-11-27", "2026-11-28"])
    candles = pd.DataFrame({"close": [90.0, 100.0, 999.0]}, index=idx)
    state = {"signal": "BUY", "seen": None}

    class FakePredictor:
        def predict(self, symbol, df, sentiment=None):
            state["seen"] = df
            return Signal(symbol, state["signal"], 0.6, "test-v1")

    monkeypatch.setattr(candles_mod, "load_candles", lambda db, s, limit=None: candles)
    monkeypatch.setattr(sentiment_mod, "load_sentiment", lambda db, s, limit=None: pd.DataFrame())
    monkeypatch.setattr(predictor_mod.Predictor, "from_registry", classmethod(lambda cls, v=None: FakePredictor()))
    return state


NOW = datetime(2026, 11, 28, 0, 5)


def test_paused_bot_records_prediction_but_does_not_trade(db, market):
    r = executor.run_tick("BTC/USD", now=NOW)
    assert r.status == "paused" and r.signal == "BUY"
    with db() as s:
        assert s.execute(select(Trade)).first() is None
        assert s.execute(select(Prediction.ts)).scalar_one() == datetime(2026, 11, 27)
    assert list(market["seen"].index) == list(pd.to_datetime(["2026-11-26", "2026-11-27"]))


def test_paper_buy_then_idempotent_then_sell(db, market):
    with db() as s:
        executor.set_enabled(s, True)

    r = executor.run_tick("BTC/USD", now=NOW)
    assert r.status == "traded", r.message
    with db() as s:
        t = s.execute(select(Trade)).scalar_one()
        assert (t.side, t.qty, t.price, t.paper, t.ts) == ("BUY", 10.0, 100.0, True, datetime(2026, 11, 27))

    assert executor.run_tick("BTC/USD", now=NOW + timedelta(hours=1)).status == "skipped"

    market["signal"] = "SELL"
    assert executor.run_tick("BTC/USD", now=NOW).status == "skipped"  # same candle: still no second trade


def test_db_rejects_second_trade_on_same_candle(db):
    from sqlalchemy.exc import IntegrityError

    def trade(paper):
        return Trade(symbol="BTC/USD", ts=datetime(2026, 11, 27), side="BUY", qty=1.0, price=100.0,
                     paper=paper, created_at=NOW)

    with db() as s:
        s.add_all([trade(True), trade(False)])  # paper and live are tracked separately
        s.commit()
        s.add(trade(True))
        with pytest.raises(IntegrityError):
            s.commit()


def test_stale_data_skips(db, market):
    with db() as s:
        executor.set_enabled(s, True)
    r = executor.run_tick("BTC/USD", now=datetime(2026, 12, 2))
    assert r.status == "skipped" and "stale" in r.message


def test_live_mode_refuses_without_risk_settings(db, market, monkeypatch):
    monkeypatch.setattr(executor.settings, "live_trading", True)
    monkeypatch.setattr(executor.settings, "kraken_api_key", "k")
    monkeypatch.setattr(executor.settings, "kraken_api_secret", "s")
    with db() as s:
        s.add(BotState(id=1, enabled=True, updated_at=NOW))
        s.commit()
    r = executor.run_tick("BTC/USD", now=NOW)
    assert r.status == "error" and "MAX_POSITION_USD" in r.message and "STOP_LOSS_PCT" in r.message
