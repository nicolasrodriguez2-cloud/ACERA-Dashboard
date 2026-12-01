"""Conversión de números con formatos mezclados del CSV de ACERA."""
import math
import re

_SOLO_NUMERO = re.compile(r"[0-9.,]+")  # [0-9] ASCII: sin signo, exponente, "_" ni otros dígitos
_MILES = re.compile(r"[0-9]{1,3}(?:\.[0-9]{3})+")


def parse_numero(s: str | None) -> float | None:
    """Convierte "19,06", "560.00000", ".00000" o "1.234,5" a float.

    Vacío o inválido da None. También da None lo que no es un número plano: NaN e infinito,
    negativos, notación científica (`1e3`), `1_000`, dígitos que no son ASCII y formatos mixtos
    ambiguos como "1,234.5" (¿coma decimal o de miles?).
    """
    if s is None:
        return None
    s = s.strip()
    if not _SOLO_NUMERO.fullmatch(s):
        return None
    if "," in s:
        entero, coma, decimales = s.partition(",")
        if "," in decimales or "." in decimales:
            return None
        if "." in entero and not _MILES.fullmatch(entero):
            return None
        s = entero.replace(".", "") + "." + decimales
    try:
        valor = float(s)
    except ValueError:
        return None
    return valor if math.isfinite(valor) else None
