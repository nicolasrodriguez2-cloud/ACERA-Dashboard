"""Planta a la que está asociado cada BESS del Mapa (solar, eólica, hidráulica...).

El Mapa marca como tecnología "BESS" a toda batería, aunque esté dentro de una planta. La columna
`Proyecto Relacionado` dice con qué planta va: la tecnología de esa planta es la tecnología
asociada. Sin planta relacionada (o solo otros BESS) la batería es stand-alone, salvo que una regla
de `datos/asociacion_bess.csv` (`patron,tecnologia,motivo`, el patrón va dentro del nombre
normalizado) diga otra cosa. Dos tecnologías distintas entre las plantas relacionadas: ambigua,
queda sin asociar.
"""
from __future__ import annotations

import csv
from pathlib import Path

from acera.normalizar import normalizar

RUTA = Path("datos") / "asociacion_bess.csv"


def cargar_reglas(ruta: Path) -> list[tuple[str, str]]:
    if not Path(ruta).is_file():
        return []
    reglas = []
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for n, r in enumerate(csv.DictReader(f), start=2):
            patron, tec = normalizar(r["patron"]), r["tecnologia"].strip()
            if not patron or not tec:
                raise ValueError(f"{Path(ruta).name} fila {n}: patron y tecnologia son obligatorios")
            reglas.append((patron, tec))
    return reglas


def _nombres(relacionado: str, por_nombre: dict) -> list[str]:
    """Nombres de proyecto del campo: el texto entero si es un proyecto, si no separado por comas."""
    if normalizar(relacionado) in por_nombre:
        return [relacionado]
    return [x.strip() for x in relacionado.split(",") if x.strip()]


def tecnologias_asociadas(filas, reglas=()) -> dict[int, str | None]:
    """fila del CSV -> tecnología de la planta asociada, solo para filas BESS (None = stand-alone)."""
    por_nombre = {normalizar(f.nombre): f for f in filas}
    salida: dict[int, str | None] = {}
    for f in filas:
        if "BESS" not in f.tecnologia.upper():
            continue
        tecs = {por_nombre[normalizar(n)].tecnologia for n in _nombres(f.relacionado, por_nombre)
                if normalizar(n) in por_nombre}
        tecs = {t for t in tecs if "BESS" not in t.upper()}
        tec = next(iter(tecs)) if len(tecs) == 1 else None
        if tec is None and not tecs:
            nombre = normalizar(f.nombre)
            tec = next((t for patron, t in reglas if patron in nombre), None)
        salida[f.fila] = tec
    return salida


def plantas_con_bess(filas) -> set[int]:
    """Filas (no BESS) que son híbridas: el Mapa dice que incluyen almacenamiento o algún BESS
    las nombra en `Proyecto Relacionado`."""
    por_nombre = {normalizar(f.nombre): f for f in filas}
    salida = {f.fila for f in filas if "BESS" not in f.tecnologia.upper() and f.incluye_almacenamiento}
    for f in filas:
        if "BESS" not in f.tecnologia.upper():
            continue
        for n in _nombres(f.relacionado, por_nombre):
            p = por_nombre.get(normalizar(n))
            if p is not None and "BESS" not in p.tecnologia.upper():
                salida.add(p.fila)
    return salida
