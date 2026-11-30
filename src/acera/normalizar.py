"""Normalización de nombres para cruzar fuentes, alias y regiones."""
import csv
import re
import unicodedata
from pathlib import Path

_SUFIJOS_SOCIETARIOS = frozenset({"sa", "spa", "ltda", "limitada"})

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
    """Forma para comparar: minúsculas, sin tildes ni puntuación, sin sufijo societario."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))
    plano = re.sub(r"[.'’]", "", sin_tildes.lower())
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
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            tabla = {
                (r["tipo"].strip(), normalizar(r["variante"])): r["canonico"].strip()
                for r in csv.DictReader(f)
            }
        return cls(tabla)

    def canonico(self, tipo: str, texto: str) -> str:
        return self._tabla.get((tipo, normalizar(texto)), texto.strip())


def normalizar_region(r: str) -> str:
    try:
        return REGIONES[r.strip()]
    except KeyError:
        raise ValueError(f"Región desconocida: {r!r}") from None
