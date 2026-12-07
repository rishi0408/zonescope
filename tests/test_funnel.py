from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import engine
from app.config import Settings
from app.market_time import session_open_epoch
from app.models import Bar, StockInput
from app.server import create_app
from tests.test_engine import BULL_ROWS, daily, mirror, mk

T0 = session_open_epoch(date(2026, 12, 2))


def test_volume_profile_poc_value_area_and_buy_share():
    # most volume trades around 101; the closing bar ends at its high (all buying)
    bars = [Bar(T0, 100, 102, 100, 101, 100), Bar(T0 + 300, 101, 101.2, 100.8, 101, 900),
            Bar(T0 + 600, 101, 102, 101, 102, 100)]
    p = engine.volume_profile(bars, bins=10)
    assert p["val"] <= 101 <= p["vah"]
    assert abs(p["poc"] - 101) < 0.25
    assert p["vah"] - p["val"] < 2                       # 70% of volume sits in a narrow band
    assert 0.45 < p["buy_share"] < 0.6
    assert engine.volume_profile([Bar(T0, 100, 100, 100, 100, 0)]) is None


def test_buy_share_follows_where_candles_close():
    up = [Bar(T0 + i * 300, 100 + i, 101 + i, 100 + i, 101 + i, 1000) for i in range(5)]   # close at the high
    down = mirror(up)
    assert engine.volume_profile(up)["buy_share"] > 0.95
    assert engine.volume_profile(down)["buy_share"] < 0.05
    assert engine.volume_profile(up)["delta_cr"] > 0 > engine.volume_profile(down)["delta_cr"]


def _analyze(book=None, rows=BULL_ROWS, ltp=102.8):
    bars = mk(rows)
    st = StockInput("AAA", "Banks", daily(), bars, None, ltp=ltp, day_open=bars[0].o, prev_close=100.0,
                    vwap=101.0, book_buy=book[0] if book else None, book_sell=book[1] if book else None)
    return engine.analyze(st, T0)


def test_order_book_check_is_unknown_without_depth():
    a = _analyze()
    by = {c["key"]: c for c in a.checks}
    assert by["book"]["lean"] is None and "Unknown" in by["book"]["text"]
    assert a.known == 4 and a.agree <= 4
    b = _analyze(book=(70_000, 30_000))
    assert {c["key"]: c for c in b.checks}["book"]["lean"] == "bull"
    assert b.known == 5


def test_flow_checks_lean_with_a_rally():
    a = _analyze(book=(70_000, 30_000))
    by = {c["key"]: c["lean"] for c in a.checks}
    assert by["vwap"] == "bull" and by["poc"] == "bull"
    assert a.side == "bull" and a.agree >= 3


def test_setup_score_is_bounded_and_needs_a_block():
    a = _analyze(book=(70_000, 30_000))
    engine.build_board([a], {}, engine.BoardSettings())
    assert 0 <= a.score <= 99 and a.setup is not None
    no_block = engine.Analysis("X", "IT", ready=True, conv=99, agree=5, known=5)
    assert engine.setup_score(no_block) == round(99 * (0.5 + 0.35))


def test_block_records_its_impulse():
    blocks = engine.detect_blocks(mk(BULL_ROWS), 3, atr=0.8, highs=[], lows=[])
    # the move ran from the block top 100.6 to a high of 102.6 = 2.0, i.e. 2.5 average bars
    assert blocks[0].impulse == 2.5


def test_funnel_biggest_move_ranks_in_each_sides_direction():
    def stock(sym, chg_close, rows):
        bars = mk(rows)
        st = StockInput(sym, "Banks", daily(), bars, None, ltp=bars[-1].c, day_open=bars[0].o,
                        prev_close=bars[-1].c / (1 + chg_close / 100), vwap=bars[-1].c)
        return engine.analyze(st, T0)

    up_big, up_small = stock("UPBIG", 4.0, BULL_ROWS), stock("UPSMALL", 1.0, BULL_ROWS)
    gap_down = stock("GAPDOWN", -6.0, BULL_ROWS)          # rallied from the open, still down on the day
    analyses = [up_big, up_small, gap_down]
    engine.build_board(analyses, {}, engine.BoardSettings())
    f = engine.funnel(analyses, "chg")
    assert [r["symbol"] for r in f["bull"]["rows"]] == ["UPBIG", "UPSMALL", "GAPDOWN"]
    assert f["bull"]["rows"][0]["frank"] == 1 and f["bull"]["rows"][0]["mini"]["v"]
    assert len(f["bull"]["cards"]) == 3 and f["bull"]["cards"][0]["closes"]
    assert {p["s"] for p in f["flow"]} == {"UPBIG", "UPSMALL", "GAPDOWN"}
    assert engine.funnel(analyses, "chg", sector="IT")["total"] == 0


def test_funnel_api():
    with TestClient(create_app(Settings(mode="demo", demo_start="12:00", demo_speed=1))) as c:
        c.get("/api/snapshot")
        f = c.get("/api/funnel", params={"sort": "strength"}).json()
        assert f["sort"] == "strength" and f["t0"] > 0
        assert len(f["bull"]["rows"]) == 20 and len(f["bear"]["rows"]) == 20
        assert len(f["bull"]["cards"]) == 3
        row = f["bull"]["rows"][0]
        assert len(row["checks"]) == 5 and {"score", "agree", "known", "poc", "val", "vah"} <= row.keys()
        assert all(r["side"] == "bull" for r in f["bull"]["rows"])
        banks = c.get("/api/funnel", params={"sector": "Banks"}).json()
        assert all(r["sector"] == "Banks" for r in banks["bull"]["rows"] + banks["bear"]["rows"])
        assert c.get("/api/funnel", params={"sort": "nonsense"}).json()["sort"] == "score"
