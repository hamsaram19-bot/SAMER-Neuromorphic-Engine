from datetime import date

from samer.market.binance_vision_archive import SYMBOLS


def test_research_symbol_map_is_exactly_five_allowlisted_assets():
    assert SYMBOLS == {
        "BTC":"BTCUSDT","ETH":"ETHUSDT","SOL":"SOLUSDT",
        "TRX":"TRXUSDT","XAU":"XAUUSDT",
    }
