import pytest

from samer.neuromorphic.traces import EvidenceTrace


def test_trace_accumulates_and_decays_with_half_life():
    trace = EvidenceTrace(half_life_ms=1000, bound=1.0)
    first = trace.update(0.6, observed_at_ms=1000)
    assert first.value == pytest.approx(0.6)
    second = trace.update(0.6, observed_at_ms=2000)
    assert second.value == pytest.approx(0.9)
    read = trace.read(now_ms=3000)
    assert read.value == pytest.approx(0.45)


def test_trace_is_bounded():
    trace = EvidenceTrace()
    assert trace.update(5.0, observed_at_ms=1).value == 1.0
    assert trace.update(-5.0, observed_at_ms=2).value == -1.0


def test_invalid_or_out_of_order_evidence_does_not_change_trace():
    trace = EvidenceTrace()
    trace.update(0.5, observed_at_ms=100)
    invalid = trace.update(1.0, observed_at_ms=200, valid=False)
    assert not invalid.valid
    assert trace.value == pytest.approx(0.5)
    old = trace.update(1.0, observed_at_ms=99)
    assert not old.valid
    assert trace.value == pytest.approx(0.5)


def test_trace_rejects_non_finite_and_clock_regression():
    trace = EvidenceTrace()
    with pytest.raises(ValueError):
        trace.update(float("nan"), observed_at_ms=1)
    trace.update(0.2, observed_at_ms=10)
    assert not trace.read(now_ms=9).valid
