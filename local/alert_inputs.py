"""Bounded, read-only historical price loader for independent research reminders."""
from pathlib import Path

from .alerts import policy, price_window_limits
from .market_graph import HistoryBudget, discover_days, market_snapshot, read_snapshot_prices
from .research_history import validate_symbols


def load_price_history(database, feed, symbols, trade_date, known_at, snapshot_dir, config=None):
    config = policy(config)
    ids = validate_symbols(symbols)
    symbols = sorted(sid[3:] for sid in ids)
    count, lower = price_window_limits(trade_date, config)
    path = Path(database).absolute()
    if path.is_symlink() or any(p.is_symlink() for p in path.parents) or not path.is_file():
        raise ValueError("alert price DB must be an existing nonsymlink file")
    budget = HistoryBudget()
    with market_snapshot(path, budget) as conn:
        by_day = discover_days(conn, feed, symbols, trade_date, known_at, budget, lower=lower.isoformat())
        result = {sid:[] for sid in ids}
        for day, candidates in sorted(by_day.items(), reverse=True):
            members = sorted(symbol for symbol in candidates if len(result["TW:"+symbol]) < count)
            if not members:
                continue
            # Reuses source, revision, OHLC, and original CSV checksum verification.
            for item in read_snapshot_prices(conn, feed, members, day, known_at, snapshot_dir=snapshot_dir, budget=budget):
                result["TW:"+item["record"]["symbol"]].append(item)
        return {sid: list(reversed(items)) for sid, items in result.items()}
