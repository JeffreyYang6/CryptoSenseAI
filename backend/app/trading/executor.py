"""Executor: turn the day's model signal into a (paper or live) trade.

Follows docs/design.md:
- Long/flat only. BUY enters when flat, SELL exits to flat, HOLD keeps the
  current position (same rule as `app/models/evaluator.py::strategy_returns`,
  so paper results are comparable with the backtest).
- Position state comes from the `trades` table, never from the model.
- Risk overlay (minimal step 5): a max position size and a stop-loss that
  can force an exit whatever the signal says. Live trading refuses to run
  without both.

Paper vs live is the LIVE_TRADING env var only; the dashboard can pause or
resume the bot (`bot_state.enabled`) but can never switch it to real money.

Live trades only ever touch BTC the bot itself bought (tracked in `trades`),
so other BTC sitting in the Kraken account is never sold.
"""
from __future__ import annotations

import math
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import BotState, Prediction, Trade
from app.db.session import SessionLocal

logger = get_logger(__name__)

DAY = timedelta(days=1)
_lock = threading.Lock()  # startup catch-up and the daily job can overlap
_last_result: "TickResult | None" = None


# ---------- pure logic (unit tested) ----------


@dataclass
class Position:
    qty: float = 0.0  # base units (BTC) the bot holds
    avg_entry: float | None = None  # average fill price of the open position, fees excluded
    net_invested: float = 0.0  # USD out (buys + fees) minus USD in (sells - fees), all time


def position_from_trades(trades: list[Trade]) -> Position:
    qty = cost = net = 0.0
    for t in sorted(trades, key=lambda t: (t.created_at, t.id or 0)):
        if t.side == "BUY":
            qty += t.qty
            cost += t.qty * t.price
            net += t.qty * t.price + t.fee
        else:
            sold = min(t.qty, qty)
            if qty > 0:
                cost *= (qty - sold) / qty
            qty -= sold
            net -= t.qty * t.price - t.fee
        if qty <= 1e-12:
            qty = cost = 0.0
    return Position(qty=qty, avg_entry=cost / qty if qty else None, net_invested=net)


@dataclass
class Order:
    side: str  # BUY / SELL
    qty: float
    reason: str  # signal / stop_loss


def decide(
    signal: str,
    pos: Position,
    price: float,
    *,
    cash_available: float,
    max_position_usd: float | None,
    stop_loss_pct: float | None,
    fee: float,
    min_qty: float,
) -> Order | None:
    """What to do this tick. `pos.qty` must already be capped at what's sellable."""
    long = pos.qty >= min_qty
    if long and stop_loss_pct and pos.avg_entry and price <= pos.avg_entry * (1 - stop_loss_pct):
        return Order("SELL", pos.qty, "stop_loss")
    if signal == "SELL" and long:
        return Order("SELL", pos.qty, "signal")
    if signal == "BUY" and not long:
        notional = cash_available / (1 + fee)
        if max_position_usd is not None:
            notional = min(notional, max_position_usd)
        qty = math.floor(notional / price * 1e8) / 1e8
        if qty >= min_qty:
            return Order("BUY", qty, "signal")
    return None


def closed_candles(candles: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Drop the still-forming daily candle(s): a candle opened at T closes at T+1d."""
    if candles.empty:  # load_candles returns a plain RangeIndex when nothing is stored
        return candles
    return candles[candles.index + DAY <= now]


# ---------- mode / state ----------


def mode() -> str:
    return "live" if settings.live_trading else "paper"


def live_blockers() -> list[str]:
    """Reasons live trading can't run. Empty = ready."""
    out = []
    if not (settings.kraken_api_key and settings.kraken_api_secret):
        out.append("KRAKEN_API_KEY / KRAKEN_API_SECRET not set")
    if settings.max_position_usd is None:
        out.append("MAX_POSITION_USD not set")
    if settings.stop_loss_pct is None:
        out.append("STOP_LOSS_PCT not set")
    if settings.base_symbol not in _kraken().PAIRS:
        out.append(f"{settings.base_symbol} has no Kraken pair mapping")
    return out


def _kraken():
    from app.trading import kraken

    return kraken


def get_enabled(db: Session) -> bool:
    row = db.get(BotState, 1)
    return bool(row and row.enabled)


def set_enabled(db: Session, enabled: bool) -> None:
    row = db.get(BotState, 1)
    now = _utcnow()
    if row is None:
        db.add(BotState(id=1, enabled=enabled, updated_at=now))
    else:
        row.enabled = enabled
        row.updated_at = now
    db.commit()
    logger.info("Bot %s (%s mode)", "enabled" if enabled else "paused", mode())


def _trades(db: Session, symbol: str, paper: bool) -> list[Trade]:
    stmt = select(Trade).where(Trade.symbol == symbol, Trade.paper == paper)
    return list(db.execute(stmt).scalars())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # DB stores naive UTC


# ---------- the tick ----------


@dataclass
class TickResult:
    at: datetime
    mode: str
    status: str  # traded / validated / no_action / paused / skipped / error
    message: str
    signal: str | None = None
    probability: float | None = None
    candle_ts: datetime | None = None
    order: dict | None = field(default=None)

    def as_dict(self) -> dict:
        return asdict(self)


def last_result() -> TickResult | None:
    return _last_result


def run_tick(symbol: str | None = None, now: datetime | None = None) -> TickResult:
    """One daily decision. Safe to call repeatedly: it never trades twice on a candle."""
    global _last_result
    symbol = symbol or settings.base_symbol
    now = now or _utcnow()
    with _lock, SessionLocal() as db:
        try:
            result = _tick(db, symbol, now)
        except Exception as exc:
            logger.exception("Trading tick failed")
            db.rollback()
            result = TickResult(now, mode(), "error", f"{type(exc).__name__}: {exc}")
    log = logger.warning if result.status == "error" else logger.info
    log("Trading tick [%s] %s: %s", result.mode, result.status, result.message)
    _last_result = result
    return result


def _tick(db: Session, symbol: str, now: datetime) -> TickResult:
    from app.api.routes.candles import load_candles
    from app.api.routes.sentiment import load_sentiment
    from app.models.predictor import Predictor

    m = mode()
    paper = m == "paper"

    candles = closed_candles(load_candles(db, symbol, limit=400), now)
    if candles.empty:
        return TickResult(now, m, "skipped", f"No closed candles stored for {symbol}")
    candle_ts = candles.index[-1].to_pydatetime()
    if now - candle_ts >= 2 * DAY:
        return TickResult(
            now, m, "skipped", f"Data is stale: newest closed candle is {candle_ts:%Y-%m-%d}", candle_ts=candle_ts
        )
    close = float(candles["close"].iloc[-1])

    predictor = Predictor.from_registry()
    sig = predictor.predict(symbol, candles, sentiment=load_sentiment(db, symbol, limit=400))
    _save_prediction(db, symbol, candle_ts, sig, now)
    base = dict(signal=sig.signal, probability=sig.probability, candle_ts=candle_ts)

    if not get_enabled(db):
        return TickResult(now, m, "paused", f"Bot paused; signal was {sig.signal}", **base)

    if not paper and (blockers := live_blockers()):
        return TickResult(now, m, "error", "Live trading blocked: " + "; ".join(blockers), **base)

    done = db.execute(
        select(Trade.id).where(Trade.symbol == symbol, Trade.ts == candle_ts, Trade.paper == paper)
    ).first()
    if done:
        return TickResult(now, m, "skipped", f"Already traded on the {candle_ts:%Y-%m-%d} candle", **base)

    pos = position_from_trades(_trades(db, symbol, paper))
    kr = _kraken()
    min_qty = kr.MIN_BASE_QTY.get(symbol, 1e-8)

    if paper:
        price, fee_rate = close, settings.paper_fee
        cash = settings.paper_starting_cash - pos.net_invested
    else:
        client = kr.KrakenClient(settings.kraken_api_key, settings.kraken_api_secret)
        price, fee_rate = client.last_price(symbol), settings.paper_fee  # fee_rate only pads sizing
        base_bal, cash = client.balances(symbol)
        if base_bal + 1e-12 < pos.qty:
            logger.warning("Kraken holds %.8f BTC but the bot tracks %.8f; selling at most the balance", base_bal, pos.qty)
            pos.qty = base_bal

    order = decide(
        sig.signal,
        pos,
        price,
        cash_available=cash,
        max_position_usd=settings.max_position_usd,
        stop_loss_pct=settings.stop_loss_pct,
        fee=fee_rate,
        min_qty=min_qty,
    )
    if order is None:
        state = f"long {pos.qty:.8f}" if pos.qty >= min_qty else "flat"
        return TickResult(now, m, "no_action", f"Signal {sig.signal}, {state}: nothing to do", **base)

    if paper:
        fill_qty, fill_price, fee, txid = order.qty, price, order.qty * price * fee_rate, None
    else:
        if settings.kraken_validate_only:
            client.market_order(symbol, order.side, order.qty, validate=True)
            return TickResult(
                now, m, "validated", f"Kraken accepted {order.side} {order.qty:.8f} (validate-only, not placed)",
                order=asdict(order), **base,
            )
        txid = client.market_order(symbol, order.side, order.qty)
        fill = client.wait_for_fill(txid)
        if fill["status"] != "closed":
            logger.warning("Order %s not confirmed closed (status %s); recording as requested", txid, fill["status"])
        fill_qty = fill["vol_exec"] or order.qty
        fill_price = fill["price"] or price
        fee = fill["fee"]

    db.add(
        Trade(
            symbol=symbol,
            ts=candle_ts,
            side=order.side,
            qty=fill_qty,
            price=fill_price,
            paper=paper,
            exchange_order_id=txid,
            created_at=_utcnow(),
            fee=fee,
            reason=order.reason,
        )
    )
    try:
        db.commit()
    except IntegrityError:  # another instance recorded this candle between our check and now
        db.rollback()
        return TickResult(now, m, "skipped", f"Already traded on the {candle_ts:%Y-%m-%d} candle", **base)
    return TickResult(
        now, m, "traded",
        f"{order.side} {fill_qty:.8f} {symbol} @ {fill_price:,.2f} ({order.reason})",
        order={**asdict(order), "qty": fill_qty, "price": fill_price, "fee": fee, "txid": txid},
        **base,
    )


def _save_prediction(db: Session, symbol: str, ts: datetime, sig, now: datetime) -> None:
    exists = db.execute(
        select(Prediction.id).where(
            Prediction.symbol == symbol, Prediction.ts == ts, Prediction.model_version == sig.model_version
        )
    ).first()
    if not exists:
        db.add(
            Prediction(
                symbol=symbol, ts=ts, model_version=sig.model_version,
                signal=sig.signal, probability=sig.probability, created_at=now,
            )
        )
        db.commit()


# ---------- read side for the API ----------


def status(db: Session, symbol: str | None = None) -> dict:
    from app.api.routes.candles import load_candles

    symbol = symbol or settings.base_symbol
    paper = mode() == "paper"
    trades = _trades(db, symbol, paper)
    pos = position_from_trades(trades)
    candles = load_candles(db, symbol, limit=1)
    price = float(candles["close"].iloc[-1]) if not candles.empty else None
    value = pos.qty * price if price is not None else None
    pnl = value - pos.net_invested if value is not None else None
    cash = settings.paper_starting_cash - pos.net_invested if paper else None
    recent = sorted(trades, key=lambda t: t.created_at, reverse=True)[:50]
    return {
        "symbol": symbol,
        "mode": mode(),
        "enabled": get_enabled(db),
        "live_blockers": live_blockers() if not paper else [],
        "validate_only": settings.kraken_validate_only and not paper,
        "max_position_usd": settings.max_position_usd,
        "stop_loss_pct": settings.stop_loss_pct,
        "paper_starting_cash": settings.paper_starting_cash if paper else None,
        "position": {
            "qty": pos.qty,
            "avg_entry": pos.avg_entry,
            "price": price,
            "value": value,
            "cash": cash,
            "equity": cash + value if paper and value is not None else None,
            "pnl": pnl,
        },
        "trades": [
            {
                "ts": t.ts, "created_at": t.created_at, "side": t.side, "qty": t.qty, "price": t.price,
                "fee": t.fee, "reason": t.reason, "order_id": t.exchange_order_id,
            }
            for t in recent
        ],
        "last_tick": _last_result.as_dict() if _last_result else None,
    }
