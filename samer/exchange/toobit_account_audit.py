"""Read-only authenticated Toobit USDT-M account audit endpoints.

This module deliberately exposes GET-only account reads: account commission
rates and user trade fills. It contains no order, cancel, amend, or transfer API.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from samer.exchange.toobit import ToobitAPIError, ToobitReadOnlyClient


class ToobitAccountAuditClient(ToobitReadOnlyClient):
    """Authenticated read-only extension for account-specific fee/fill auditing."""

    def _verified_symbol(self, symbol: str) -> str:
        if not isinstance(symbol, str) or not symbol:
            raise ValueError("contract symbol is required")
        active = {
            item.get("symbol")
            for item in self.eligible_contracts().values()
            if isinstance(item, dict)
        }
        if symbol not in active:
            raise ValueError("symbol must be a currently verified active USDT-M contract")
        return symbol

    @staticmethod
    def _decimal_fields(payload: dict, fields: tuple[str, ...]) -> dict[str, str]:
        result = {}
        for field in fields:
            try:
                value = Decimal(str(payload[field]))
            except (KeyError, TypeError, ValueError, InvalidOperation):
                raise ToobitAPIError("Toobit commission response is missing a valid fee field") from None
            if not value.is_finite() or value < 0:
                raise ToobitAPIError("Toobit commission response contains an invalid fee rate")
            result[field] = str(value)
        return result

    def commission_rate(self, symbol: str) -> dict[str, str]:
        """Read account-specific opening/closing maker/taker commission rates."""
        symbol = self._verified_symbol(symbol)
        response = self._get(
            "/api/v1/futures/commissionRate",
            [("symbol", symbol)],
            signed=True,
        )
        if isinstance(response, dict) and response.get("code") == 200:
            response = response.get("data")
        if not isinstance(response, dict):
            raise ToobitAPIError("Toobit commission response has an invalid shape")
        return self._decimal_fields(
            response,
            ("openMakerFee", "openTakerFee", "closeMakerFee", "closeTakerFee"),
        )

    def user_trades(
        self,
        symbol: str,
        *,
        start_time: int | None = None,
        end_time: int | None = None,
        from_id: int | None = None,
        to_id: int | None = None,
        limit: int = 1000,
    ) -> list[dict]:
        """Read authenticated USDT-M fills; no order mutation is possible here."""
        symbol = self._verified_symbol(symbol)
        if not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("user-trades limit must be between 1 and 1000")
        if start_time is not None and (not isinstance(start_time, int) or start_time < 0):
            raise ValueError("start_time must be a non-negative integer")
        if end_time is not None and (not isinstance(end_time, int) or end_time < 0):
            raise ValueError("end_time must be a non-negative integer")
        if start_time is not None and end_time is not None and start_time > end_time:
            raise ValueError("start_time must not exceed end_time")
        if from_id is not None and (not isinstance(from_id, int) or from_id < 0):
            raise ValueError("from_id must be a non-negative integer")
        if to_id is not None and (not isinstance(to_id, int) or to_id < 0):
            raise ValueError("to_id must be a non-negative integer")
        if from_id is not None and to_id is not None and from_id > to_id:
            raise ValueError("from_id must not exceed to_id")

        params = [("symbol", symbol), ("limit", str(limit)), ("category", "USDT")]
        if start_time is not None:
            params.append(("startTime", str(start_time)))
        if end_time is not None:
            params.append(("endTime", str(end_time)))
        if from_id is not None:
            params.append(("fromId", str(from_id)))
        if to_id is not None:
            params.append(("toId", str(to_id)))
        response = self._get("/api/v2/futures/user-trades", params, signed=True)
        if not isinstance(response, dict) or response.get("code") != 200:
            raise ToobitAPIError("Toobit user-trades response has an invalid status envelope")
        rows = response.get("data")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ToobitAPIError("Toobit user-trades data must be an object array")
        for row in rows:
            if row.get("symbol") != symbol:
                raise ToobitAPIError("Toobit user-trades response contains a different symbol")
        return rows
