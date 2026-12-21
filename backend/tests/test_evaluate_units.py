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


# --- answer content check (P4 regression: sushi-go tie-break) ---
# A cited answer that merely quotes an orphaned heading used to pass as
# "grounded"; must_contain now proves the answer actually addresses it.


def test_grounded_fails_when_required_content_is_missing():
    ok, detail = judge(
        "grounded",
        "Sushi Go!",
        None,
        [(4, "06. Final de partida y desempate")],
        verify_ok,
        answer_text="Los fragmentos no contienen la regla de desempate.",
        must_contain="Pudin",
    )
    assert ok is False
    assert "Pudin" in detail


def test_grounded_passes_when_required_content_is_present():
    ok, detail = judge(
        "grounded",
        "Sushi Go!",
        None,
        [(4, "gana el jugador que posea más cartas de Pudin")],
        verify_ok,
        answer_text="Gana quien tenga más cartas de pudin.",
        must_contain="Pudin",
    )
    assert (ok, detail) == (True, "1 citas verificadas")


def test_grounded_without_must_contain_keeps_old_behaviour():
    ok, detail = judge(
        "grounded", "Catan", None, [(3, "texto")], verify_ok, answer_text=""
    )
    assert (ok, detail) == (True, "1 citas verificadas")


def test_content_check_runs_before_citation_verification():
    # A wrong answer with no verifiable citation reports the content miss,
    # which is the more actionable diagnostic.
    ok, detail = judge(
        "grounded",
        "Sushi Go!",
        None,
        [],
        verify_fail,
        answer_text="No hay regla al respecto.",
        must_contain="Pudin",
    )
    assert ok is False
    assert "Pudin" in detail
