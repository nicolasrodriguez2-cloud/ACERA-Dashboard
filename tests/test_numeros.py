import pytest

from acera.numeros import parse_numero


@pytest.mark.parametrize("s,esperado", [
    ("19,06", 19.06), ("560.00000", 560.0), (".00000", 0.0), ("", None),
    (None, None), ("1.234,5", 1234.5), ("abc", None), ("  7,5 ", 7.5)])
def test_parse_numero(s, esperado):
    assert parse_numero(s) == esperado


@pytest.mark.parametrize("s", [
    "nan", "NaN", "inf", "-inf", "infinity", "+5", "-5", "-0,5", "1e3", "1E3", "1e-2", "1_000",
    "1,234.5", "1.234,5,6", "1,2,3", "1.2.3", "1.234.56", "1,234.", ",", ".", "٣٤", "１２",
    "1 000", "abc", "1,5 MW", "0x10", "1.234,5.0"])
def test_parse_numero_rechaza_lo_que_no_es_un_numero_plano(s):
    assert parse_numero(s) is None


@pytest.mark.parametrize("s,esperado", [
    ("19,06", 19.06), ("560.00000", 560.0), (".00000", 0.0), ("1.234,5", 1234.5),
    ("9.999,99", 9999.99), ("1.234.567,5", 1234567.5), ("0", 0.0), ("0,0", 0.0), ("12 ", 12.0),
    ("1.234", 1.234), ("5,", 5.0), (",5", 0.5)])
def test_parse_numero_conserva_los_formatos_reales(s, esperado):
    assert parse_numero(s) == esperado
