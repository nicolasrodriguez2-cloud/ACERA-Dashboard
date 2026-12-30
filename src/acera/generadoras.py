"""Grupos de generadoras: varias sociedades con la misma marca se suman bajo un solo nombre.

`datos/grupos_titular.csv` (`grupo,modo,patron`) dice qué titulares del mapa pertenecen a un grupo.
Solo se agrupa por nombre: la sociedad conserva su razón social (`titular`) y el grupo es una
etiqueta aparte (`grupo`). `modo` es `prefijo` (el nombre normalizado empieza con el patrón) o
`contiene` (el patrón aparece como palabra o secuencia de palabras). Un grupo nuevo exige que el
nombre de la sociedad lo traiga; propiedad que no se ve en el nombre necesita fuente y otro commit.
"""
from __future__ import annotations

import csv
from pathlib import Path

from acera.normalizar import normalizar

MODOS = ("prefijo", "contiene")
RUTA = Path("datos") / "grupos_titular.csv"


def cargar_reglas(ruta: Path) -> list[tuple[str, str, str]]:
    """[(grupo, modo, patron normalizado)] en el orden del archivo (gana la primera que calza)."""
    if not Path(ruta).is_file():
        return []
    reglas = []
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for n, r in enumerate(csv.DictReader(f), start=2):
            grupo, modo = r["grupo"].strip(), r["modo"].strip()
            patron = normalizar(r["patron"])
            if modo not in MODOS:
                raise ValueError(f"{Path(ruta).name} fila {n}: modo {modo!r} (válidos: {', '.join(MODOS)})")
            if not grupo or not patron:
                raise ValueError(f"{Path(ruta).name} fila {n}: grupo y patron son obligatorios")
            reglas.append((grupo, modo, patron))
    return reglas


def grupo_de(titular: str, reglas) -> str | None:
    """Nombre del grupo al que pertenece `titular`, o None si ninguna regla calza."""
    t = normalizar(titular)
    for grupo, modo, patron in reglas:
        if modo == "prefijo" and (t == patron or t.startswith(patron + " ")):
            return grupo
        if modo == "contiene" and f" {patron} " in f" {t} ":
            return grupo
    return None


RUTA_GENERADORAS = Path("datos") / "grupos_generadores.csv"
ESTADOS_GENERADORA = ("verificado", "no_verificado")


def cargar_generadoras(ruta: Path) -> dict[str, dict]:
    """`datos/grupos_generadores.csv` -> {titular normalizado: {grupo, estado, url}}.

    Solo filas con `grupo`. `estado` es `verificado` (fuente citada) o `no_verificado` (el dashboard
    lo marca con asterisco). {} si el archivo no existe."""
    if not Path(ruta).is_file():
        return {}
    res = {}
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for n, r in enumerate(csv.DictReader(f), start=2):
            if not r["grupo"].strip():
                continue
            if r["estado"].strip() not in ESTADOS_GENERADORA:
                raise ValueError(f"{Path(ruta).name} fila {n}: estado {r['estado']!r} "
                                 f"(válidos: {', '.join(ESTADOS_GENERADORA)})")
            res[normalizar(r["titular"])] = {"grupo": r["grupo"].strip(), "estado": r["estado"].strip(),
                                            "url": r["fuente_url"].strip(),
                                            "fuente_publica": r["evidencia"].strip() == "fuente_publica",
                                            "operador": (r.get("operador") or "").strip(),
                                            "operador_estado": (r.get("operador_estado") or "").strip()}
    return res


def generadora_de(titular: str, reglas, tabla: dict) -> dict | None:
    """Generadora grande detrás del titular: primero por nombre (verificado), luego la tabla."""
    t = tabla.get(normalizar(titular))
    if t and t["fuente_publica"]:  # una fuente pública pesa más que el nombre (p. ej. GR ... vendida a otro dueño)
        return t
    g = grupo_de(titular, reglas)
    if g:
        return {"grupo": g, "estado": "verificado", "url": ""}
    return t
