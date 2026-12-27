from samer.exchange.market_health import MarketDataHealth
from samer.exchange.toobit_ws import MarketFeedUnhealthy, validate_market_message


def test_fresh_market_data_is_accepted():
    health = MarketDataHealth(max_age_ms=2_000)
    result = health.observe(source_timestamp_ms=10_000, now_ms=11_000)
    assert result.fresh
    assert result.sequence_ok
    assert result.reason == "fresh"


def test_stale_or_missing_timestamp_is_rejected():
    health = MarketDataHealth(max_age_ms=2_000)
    stale = health.observe(source_timestamp_ms=1_000, now_ms=5_000)
    missing = health.observe(source_timestamp_ms=None, now_ms=5_000)
    assert not stale.fresh
    assert stale.reason == "stale_market_data"
    assert not missing.fresh
    assert missing.reason == "missing_source_timestamp"


def test_future_timestamp_beyond_tolerance_is_rejected():
    health = MarketDataHealth(future_tolerance_ms=100)
    result = health.observe(source_timestamp_ms=1_101, now_ms=1_000)
    assert not result.fresh
    assert result.reason == "source_timestamp_in_future"


def test_sequence_gap_and_replay_are_rejected():
    health = MarketDataHealth()
    assert health.observe(10_000, sequence=7, now_ms=10_000).sequence_ok
    gap = health.observe(10_001, sequence=9, now_ms=10_001)
    replay = health.observe(10_002, sequence=7, now_ms=10_002)
    assert not gap.sequence_ok
    assert gap.reason == "sequence_gap_or_replay"
    assert not replay.sequence_ok


def test_sequence_validation_is_opt_in():
    health = MarketDataHealth()
    assert health.observe(10_000, now_ms=10_000).sequence_ok
    assert health.observe(10_001, now_ms=10_001).sequence_ok


def test_message_validator_uses_explicit_field_extractors():
    result = validate_market_message(
        {"data": {"eventTime": "10000", "sequence": "4"}},
        timestamp_extractor=lambda message: message["data"]["eventTime"],
        sequence_extractor=lambda message: message["data"]["sequence"],
        now_ms=10_500,
    )
    assert result.fresh and result.sequence_ok


def test_message_validator_fails_closed_on_missing_metadata():
    result = validate_market_message(
        {"data": {}},
        timestamp_extractor=lambda message: message["data"]["eventTime"],
        now_ms=10_500,
    )
    assert not result.fresh
    assert result.reason == "invalid_market_metadata"


def test_message_validator_detects_sequence_gap():
    checker = MarketDataHealth()
    extract_ts = lambda message: message["data"]["eventTime"]
    extract_seq = lambda message: message["data"]["sequence"]
    first = validate_market_message(
        {"data": {"eventTime": 10_000, "sequence": 1}},
        extract_ts, extract_seq, checker, now_ms=10_000,
    )
    second = validate_market_message(
        {"data": {"eventTime": 10_001, "sequence": 3}},
        extract_ts, extract_seq, checker, now_ms=10_001,
    )
    assert first.sequence_ok
    assert not second.sequence_ok
    assert second.reason == "sequence_gap_or_replay"
