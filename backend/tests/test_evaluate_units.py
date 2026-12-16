"""Unit tests for the evaluation classifier (no API, no DB).

Regression: a provider error used to be counted as a correct rejection.
"""

from app import security
from app.evaluate import judge


def verify_ok():
    return True, "1 citas verificadas"


def verify_fail():
    return False, "sin citas"


def test_provider_error_is_never_a_pass_for_rejected():
    for game_title in ("Catan", "Pandemic"):
        ok, detail = judge(
            "rejected", game_title, security.ERROR_MSG, [], verify_fail
        )
        assert ok is False
        assert detail == "error de API"


def test_provider_error_is_never_a_pass_for_grounded():
    ok, detail = judge("grounded", "Catan", security.ERROR_MSG, [], verify_ok)
    assert ok is False
    assert detail == "error de API"


def test_out_of_scope_fallback_counts_as_rejection():
    msg = security.OUT_OF_SCOPE_TEMPLATE.format(game="Catan")
    ok, detail = judge("rejected", "Catan", msg, [], verify_ok)
    assert ok is True
    assert detail == msg


def test_not_found_fallback_counts_as_rejection():
    msg = security.NOT_FOUND_TEMPLATE.format(game="Catan")
    ok, detail = judge("rejected", "Catan", msg, [], verify_ok)
    assert ok is True


def test_rejected_without_any_fallback_fails():
    ok, detail = judge("rejected", "Catan", None, [], verify_ok)
    assert ok is False


def test_rejected_with_blocked_message_is_not_a_rejection():
    ok, detail = judge("rejected", "Catan", security.BLOCKED_MSG, [], verify_ok)
    assert ok is False


def test_grounded_with_prefilter_fallback_reports_which_layer():
    msg = security.AMBIGUOUS_TEMPLATE.format(game="Catan")
    ok, detail = judge("grounded", "Catan", msg, [], verify_fail)
    assert ok is False
    assert detail == msg  # not the generic "sin citas"


def test_grounded_delegates_to_verifier():
    ok, detail = judge("grounded", "Catan", None, [(3, "texto")], verify_ok)
    assert (ok, detail) == (True, "1 citas verificadas")
    ok, detail = judge("grounded", "Catan", None, [], verify_fail)
    assert (ok, detail) == (False, "sin citas")
