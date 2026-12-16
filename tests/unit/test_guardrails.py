from hypothesis import given
from hypothesis import strategies as st

from app.guardrails import GuardrailError, check_input


@given(st.text())
def test_check_input_nunca_devuelve_vacio_ni_excedido(s):
    try:
        out = check_input(s, max_chars=50)
    except GuardrailError:
        return
    assert 0 < len(out) <= 50
