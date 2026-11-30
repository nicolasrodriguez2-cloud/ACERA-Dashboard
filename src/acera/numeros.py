"""Conversión de números con formatos mezclados del CSV de ACERA."""


def parse_numero(s: str | None) -> float | None:
    """Convierte "19,06", "560.00000", ".00000" o "1.234,5" a float; vacío o inválido da None."""
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None
