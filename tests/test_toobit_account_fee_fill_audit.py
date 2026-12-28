from decimal import Decimal

from scripts.audit_toobit_account_fees_fills import summarize_fills, rate_to_bps


def test_summarize_actual_fills_fees_rebates_and_realized_pnl():
    rows = [
        {
            "price": "100", "qty": "2", "isMaker": True,
            "commissionAsset": "USDT", "commission": "0.04", "makerRebate": "0.01",
            "realizedPnl": "1.5", "positionSide": "LONG",
        },
        {
            "price": "110", "qty": "1", "isMaker": False,
            "commissionAsset": "USDT", "commission": "0.088", "makerRebate": "0",
            "realizedPnl": "-0.5", "positionSide": "SHORT",
        },
        {
            "price": "120", "qty": "1", "isMaker": True,
            "commissionAsset": "OTHER", "commission": "0.02", "makerRebate": "0",
            "realizedPnl": "0", "positionSide": "LONG",
        },
    ]
    result = summarize_fills(rows, Decimal("0.01"))
    assert result["fill_count"] == 3
    assert result["maker_fill_count"] == 2
    assert result["taker_fill_count"] == 1
    assert result["gross_traded_notional_usdt"] == "4.30"
    assert result["commission_usdt"] == "0.128"
    assert result["maker_rebate_usdt"] == "0.01"
    assert result["realized_pnl_usdt"] == "1.0"
    assert result["non_usdt_commission_fill_count"] == 1
    assert result["fill_ids_or_account_ids_exposed"] is False


def test_rate_to_bps_converts_fractional_rate():
    assert rate_to_bps("0.0002") == str(Decimal("2.0000"))


def test_fill_window_paginates_by_trade_id_and_deduplicates_boundary():
    from scripts.audit_toobit_account_fees_fills import fetch_complete_fill_window

    class PagedClient:
        def __init__(self):
            self.cursors = []
            self.calls = 0

        def user_trades(self, symbol, *, start_time, end_time, from_id, limit):
            self.cursors.append(from_id)
            self.calls += 1
            if self.calls == 1:
                return [{"id": str(i), "symbol": symbol} for i in range(1, 1001)]
            if self.calls == 2:
                return [{"id": "1001", "symbol": symbol}, {"id": "1002", "symbol": symbol}]
            return []

    client = PagedClient()
    rows, pages = fetch_complete_fill_window(client, "TRX-SWAP-USDT", 10, 20)
    assert len(rows) == 1002
    assert pages == 2
    assert client.cursors == [None, 1001]


def test_fill_window_fails_closed_when_trade_id_missing():
    from scripts.audit_toobit_account_fees_fills import fetch_complete_fill_window

    class BadClient:
        def user_trades(self, *args, **kwargs):
            return [{"symbol": "TRX-SWAP-USDT"}]

    import pytest
    with pytest.raises(ValueError, match="trade ID"):
        fetch_complete_fill_window(BadClient(), "TRX-SWAP-USDT", 10, 20)
