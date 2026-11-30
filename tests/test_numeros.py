import pytest

from acera.numeros import parse_numero


@pytest.mark.parametrize("s,esperado", [
    ("19,06", 19.06), ("560.00000", 560.0), (".00000", 0.0), ("", None),
    (None, None), ("1.234,5", 1234.5), ("abc", None), ("  7,5 ", 7.5)])
def test_parse_numero(s, esperado):
    assert parse_numero(s) == esperado
