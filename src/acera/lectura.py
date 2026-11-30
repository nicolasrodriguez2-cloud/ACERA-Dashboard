"""Lectura del CSV del Mapa de Proyectos de ACERA."""
import csv
from dataclasses import dataclass
from pathlib import Path

from acera.numeros import parse_numero

COLUMNAS_ESPERADAS: tuple[str, ...] = (
    "Nombre", "Estado", "Titular", "Fecha Estado", "Tecnología", "Segmento",
    "Incluye Almacenamiento", "Proyecto Relacionado", "Sistema Eléctrico", "Región",
    "Clasificación", "Potencia Neta [MW]", "Potencia Almacenamiento [MW]",
    "Capacidad Almacenamiento [MWh]", "Url SEIA", "Socio ACERA", "Url Socio ACERA",
)


class EsquemaError(Exception):
    def __init__(self, faltantes: list[str]):
        self.faltantes = faltantes
        super().__init__(f"Columnas faltantes en el CSV: {', '.join(faltantes)}")


@dataclass(frozen=True)
class Fila:
    fila: int  # línea del CSV (la cabecera es la 1)
    nombre: str
    estado: str
    titular: str
    fecha_estado: str
    tecnologia: str
    segmento: str
    sistema: str
    region: str
    clasificacion: str
    url_seia: str
    incluye_almacenamiento: bool
    mw: float | None
    mw_alm: float | None
    mwh: float | None

    @property
    def tiene_almacenamiento(self) -> bool:
        return ((self.mw_alm or 0) > 0 or (self.mwh or 0) > 0
                or "BESS" in self.tecnologia.upper())


def leer_csv(ruta: Path) -> list[Fila]:
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        faltantes = [c for c in COLUMNAS_ESPERADAS if c not in (lector.fieldnames or [])]
        if faltantes:
            raise EsquemaError(faltantes)
        return [
            Fila(
                fila=n,
                nombre=r["Nombre"].strip(),
                estado=r["Estado"].strip(),
                titular=r["Titular"].strip(),
                fecha_estado=r["Fecha Estado"].strip(),
                tecnologia=r["Tecnología"].strip(),
                segmento=r["Segmento"].strip(),
                sistema=r["Sistema Eléctrico"].strip(),
                region=r["Región"].strip(),
                clasificacion=r["Clasificación"].strip(),
                url_seia=r["Url SEIA"].strip(),
                incluye_almacenamiento=r["Incluye Almacenamiento"].strip() == "Sí",
                mw=parse_numero(r["Potencia Neta [MW]"]),
                mw_alm=parse_numero(r["Potencia Almacenamiento [MW]"]),
                mwh=parse_numero(r["Capacidad Almacenamiento [MWh]"]),
            )
            for n, r in enumerate(lector, start=2)
        ]
