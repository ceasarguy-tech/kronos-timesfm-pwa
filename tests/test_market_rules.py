"""Unit tests for TW & US symbol parsing, tick rounding, daily limits, and holiday skipping."""

from __future__ import annotations

import datetime as dt

import pytest

from app.engine.market_rules import (
    calc_daily_limits,
    get_tick_size,
    next_trading_dates,
    parse_symbol_candidates,
    round_to_tick,
)


def test_parse_tw_and_us_symbols():
    assert parse_symbol_candidates("2330") == ("TW", "2330", ["2330.TW", "2330.TWO"])
    assert parse_symbol_candidates("0050") == ("TW", "0050", ["0050.TW", "0050.TWO"])
    assert parse_symbol_candidates("8069.two") == ("TW", "8069", ["8069.TWO"])
    assert parse_symbol_candidates("TW:2454") == ("TW", "2454", ["2454.TW", "2454.TWO"])
    assert parse_symbol_candidates("nvda") == ("US", "NVDA", ["NVDA"])
    assert parse_symbol_candidates("BRK.B") == ("US", "BRK.B", ["BRK-B", "BRK.B"])


def test_parse_invalid_symbol():
    with pytest.raises(ValueError):
        parse_symbol_candidates("   ")
    with pytest.raises(ValueError):
        parse_symbol_candidates("INVALID SYMBOL!!!")


def test_tw_tick_sizes_and_rounding():
    assert get_tick_size(9.5, "TW") == 0.01
    assert get_tick_size(35.0, "TW") == 0.05
    assert get_tick_size(88.0, "TW") == 0.1
    assert get_tick_size(250.0, "TW") == 0.5
    assert get_tick_size(750.0, "TW") == 1.0
    assert get_tick_size(1050.0, "TW") == 5.0
    assert round_to_tick(1052.4, "TW") == 1050.0
    assert round_to_tick(1053.0, "TW") == 1055.0


def test_daily_limits():
    ld_tw, lu_tw = calc_daily_limits(1000.0, "TW")
    assert ld_tw == 900.0
    assert lu_tw == 1100.0

    ld_us, lu_us = calc_daily_limits(100.0, "US")
    assert ld_us == 82.0
    assert lu_us == 118.0


def test_next_trading_dates_skips_weekends_and_us_holiday():
    # 2026-12-24 is Thursday, 2026-12-25 is Christmas (US holiday), Dec 26-27 weekend
    dates = next_trading_dates(dt.date(2026, 12, 24), 5, "US")
    assert len(dates) == 5
    assert dates[0] == dt.date(2026, 12, 28)
    assert all(d.weekday() < 5 for d in dates)
