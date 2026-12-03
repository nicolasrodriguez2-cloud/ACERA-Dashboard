"""Normalización de nombres para cruzar fuentes, alias y regiones."""
import csv
import re
import unicodedata
from pathlib import Path

# Posesivo inglés pegado a una palabra ("BYD’s", "Sungrow's"): se quita antes de borrar los
# apóstrofos, para que "BYD’s" sea "byd" y no "byds". No toca "O'Higgins" ni "O'Sullivan" (el "'s"
# va seguido de una letra) ni un apóstrofo suelto.
POSESIVO = re.compile(r"(?<=\w)['’][sS](?!\w)")
_SUFIJOS_SOCIETARIOS = frozenset({"sa", "spa", "ltda", "limitada"})
_TIPOS_ALIAS = frozenset({"titular", "proveedor", "region", "proyecto"})

REGIONES: dict[str, str] = {
    "Arica y Parinacota": "Arica y Parinacota",
    "Tarapacá": "Tarapacá",
    "Antofagasta": "Antofagasta",
    "Atacama": "Atacama",
    "Coquimbo": "Coquimbo",
    "Valparaíso": "Valparaíso",
    "Metropolitana": "Metropolitana",
    "Gral. Bdo O'higgins": "O'Higgins",
    "Del Maule": "Maule",
    "De Ñuble": "Ñuble",
    "Del Biobío": "Biobío",
    "De la Araucanía": "Araucanía",
    "De los Ríos": "Los Ríos",
    "De los Lagos": "Los Lagos",
    "De Aysén": "Aysén",
    "Magallanes y de la Antártica Chilena": "Magallanes",
}


def normalizar(texto: str) -> str:
    """Forma para comparar: minúsculas, sin tildes ni puntuación, sin posesivo inglés ("BYD’s" es
    "byd") y sin sufijo societario."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    plano = re.sub(r"[.'’]", "", POSESIVO.sub("", sin_tildes.lower()))
    palabras = re.sub(r"[^\w]+", " ", plano).split()
    while palabras and palabras[-1] in _SUFIJOS_SOCIETARIOS:
        palabras.pop()
    return " ".join(palabras)


class Alias:
    """Tabla variante -> canónico por tipo (titular, proveedor, region, proyecto)."""

    def __init__(self, tabla: dict[tuple[str, str], str]):
        self._tabla = tabla

    @classmethod
    def cargar(cls, ruta: Path) -> "Alias":
        tabla: dict[tuple[str, str], str] = {}
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            for n, r in enumerate(csv.DictReader(f), start=2):
                tipo = r["tipo"].strip()
                if tipo not in _TIPOS_ALIAS:
                    raise ValueError(
                        f"{ruta.name} fila {n}: tipo desconocido {tipo!r} "
                        f"(válidos: {', '.join(sorted(_TIPOS_ALIAS))})")
                tabla[(tipo, normalizar(r["variante"]))] = r["canonico"].strip()
        return cls(tabla)

    def canonico(self, tipo: str, texto: str) -> str:
        return self._tabla.get((tipo, normalizar(texto)), texto.strip())

    def equivalentes(self, tipo: str, texto: str) -> list[str]:
        """Formas normalizadas de `texto`: él mismo, su canónico y todas las variantes de ese
        canónico. Sirve para buscar un nombre en un texto sin perder los alias."""
        canonico = normalizar(self.canonico(tipo, texto))
        formas = {normalizar(texto), canonico}
        formas |= {v for (t, v), c in self._tabla.items()
                   if t == tipo and normalizar(c) == canonico}
        formas.discard("")
        return sorted(formas)


def clave_titular(alias: Alias, texto: str) -> str:
    """Clave con la que se agrupan las grafías de un titular (dashboard y verificación)."""
    return normalizar(alias.canonico("titular", texto))


def normalizar_region(r: str) -> str:
    try:
        return REGIONES[r.strip()]
    except KeyError:
        raise ValueError(f"Región desconocida: {r!r}") from None
