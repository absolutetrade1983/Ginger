"""Trades ka record (SQLite). Har trade ka apna id, SL, target aur P&L."""
from contextlib import contextmanager
from datetime import datetime
import sqlite3

from ginger.config import DB_PATH, IST

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market TEXT NOT NULL,
    timeframe TEXT NOT NULL DEFAULT '5',
    signal TEXT NOT NULL,
    position TEXT NOT NULL,
    symbol TEXT NOT NULL,
    lot_size INTEGER NOT NULL,
    lots INTEGER NOT NULL,
    entry_price REAL NOT NULL,
    entry_time TEXT NOT NULL,
    sl REAL,
    target REAL,
    risk REAL,
    signal_candle TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    last_price REAL,
    last_checked TEXT,
    exit_price REAL,
    exit_time TEXT,
    exit_reason TEXT,
    gross_pnl REAL,
    costs REAL,
    net_pnl REAL,
    r_multiple REAL
);
CREATE INDEX IF NOT EXISTS idx_trades_market_status ON trades(market, status);
CREATE INDEX IF NOT EXISTS idx_trades_candle ON trades(market, signal_candle);
"""

_INITIALIZED_PATHS: set[str] = set()


def _migrate(conn) -> None:
    """Purane DB mein timeframe column nahi hota, use add karo (purani trades '5' maani jaayengi)."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(trades)").fetchall()]
    if "timeframe" not in cols:
        conn.execute("ALTER TABLE trades ADD COLUMN timeframe TEXT NOT NULL DEFAULT '5'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_trades_tf_candle ON trades(market, timeframe, signal_candle)")


@contextmanager
def _db():
    db_file = DB_PATH.resolve()
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")
        key = str(db_file)
        if key not in _INITIALIZED_PATHS:
            conn.executescript(SCHEMA)
            _migrate(conn)
            _INITIALIZED_PATHS.add(key)
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    _INITIALIZED_PATHS.discard(str(DB_PATH.resolve()))
    with _db():
        pass


def _rows(sql: str, params=()) -> list[dict]:
    with _db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _exec(sql: str, params=()) -> None:
    with _db() as c:
        c.execute(sql, params)


def open_trades(market: str, timeframe: str | None = None) -> list[dict]:
    if timeframe is None:
        return _rows("SELECT * FROM trades WHERE market=? AND status='open' ORDER BY id", (market,))
    return _rows(
        "SELECT * FROM trades WHERE market=? AND timeframe=? AND status='open' ORDER BY id",
        (market, timeframe),
    )


def trades_for_day(market: str, day) -> list[dict]:
    return _rows(
        "SELECT * FROM trades WHERE market=? AND entry_time LIKE ? ORDER BY id",
        (market, f"{day.isoformat()}%"),
    )


def candle_used(market: str, timeframe: str, signal_candle: str) -> bool:
    return bool(_rows(
        "SELECT 1 FROM trades WHERE market=? AND timeframe=? AND signal_candle=? LIMIT 1",
        (market, timeframe, signal_candle),
    ))


def add_trade(t: dict) -> int:
    payload = dict(t)
    if not str(payload.get("entry_time") or "").strip():
        payload["entry_time"] = (
            str(payload.get("signal_candle") or "").strip()
            or datetime.now(IST).isoformat()
        )
    cols = ",".join(payload.keys())
    marks = ",".join("?" * len(payload))
    with _db() as c:
        cur = c.execute(f"INSERT INTO trades ({cols}) VALUES ({marks})", tuple(payload.values()))
        return cur.lastrowid


def touch(trade_id: int, price: float, now_iso: str) -> None:
    _exec("UPDATE trades SET last_price=?, last_checked=? WHERE id=?", (price, now_iso, trade_id))


def close_trade(trade_id: int, exit_price: float, reason: str, exit_time: str, pnl: dict, r: float | None) -> None:
    _exec(
        """UPDATE trades SET status='closed', exit_price=?, exit_time=?, exit_reason=?,
           gross_pnl=?, costs=?, net_pnl=?, r_multiple=? WHERE id=?""",
        (exit_price, exit_time, reason, pnl["gross"], pnl["costs"], pnl["net"], r, trade_id),
    )
