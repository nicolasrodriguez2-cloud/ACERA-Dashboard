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
    relacionado: str = ""  # Proyecto Relacionado: planta o plantas con las que va

    @property
    def tiene_almacenamiento(self) -> bool:
        return ((self.mw_alm or 0) > 0 or (self.mwh or 0) > 0
                or "BESS" in self.tecnologia.upper())


PISTA = "exporta de nuevo con el botón del mapa: CSV UTF-8 separado por comas."
DELIMITADORES = ((";", "punto y coma"), ("\t", "tabulador"))
COLUMNAS_CIFRAS = ("Potencia Neta [MW]", "Potencia Almacenamiento [MW]",
                   "Capacidad Almacenamiento [MWh]")
MAX_INVALIDAS = 10


def _limpio(texto: str) -> str:
    """Sin espacios en los bordes ni U+FEFF incrustados (marcas de orden de bytes que quedan
    dentro de algunos campos del mapa al pegar o concatenar archivos)."""
    return texto.replace("\ufeff", "").strip()


def leer_csv(ruta: Path) -> list[Fila]:
    ruta = Path(ruta)
    try:
        return _leer(ruta)
    except UnicodeDecodeError:
        if ruta.read_bytes()[:2] == b"PK":
            raise ValueError(f"{ruta.name}: parece un archivo de Excel (.xlsx) renombrado a "
                             f".csv; {PISTA}") from None
        raise ValueError(f"{ruta.name}: el archivo no está en UTF-8; {PISTA}") from None


def _leer(ruta: Path) -> list[Fila]:
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        campos = lector.fieldnames or []
        faltantes = [c for c in COLUMNAS_ESPERADAS if c not in campos]
        if faltantes:
            for sep, nombre in DELIMITADORES:
                if any(sep in c for c in campos):
                    raise ValueError(f"{ruta.name}: el CSV está separado por {nombre}; {PISTA}")
            raise EsquemaError(faltantes)
        filas, invalidas = [], []
        for n, r in enumerate(lector, start=2):
            cifras = []
            for columna in COLUMNAS_CIFRAS:
                texto = _limpio(r[columna])
                valor = parse_numero(texto)
                if texto and valor is None:
                    invalidas.append(f"fila {n} ({_limpio(r['Nombre'])}) {columna}: «{texto}»")
                cifras.append(valor)
            filas.append(Fila(
                fila=n,
                nombre=_limpio(r["Nombre"]),
                estado=_limpio(r["Estado"]),
                titular=_limpio(r["Titular"]),
                fecha_estado=_limpio(r["Fecha Estado"]),
                tecnologia=_limpio(r["Tecnología"]),
                segmento=_limpio(r["Segmento"]),
                sistema=_limpio(r["Sistema Eléctrico"]),
                region=_limpio(r["Región"]),
                clasificacion=_limpio(r["Clasificación"]),
                url_seia=_limpio(r["Url SEIA"]),
                incluye_almacenamiento=_limpio(r["Incluye Almacenamiento"]) == "Sí",
                mw=cifras[0], mw_alm=cifras[1], mwh=cifras[2],
                relacionado=_limpio(r["Proyecto Relacionado"])))
    if invalidas:
        listado = "; ".join(invalidas[:MAX_INVALIDAS])
        resto = f" (y {len(invalidas) - MAX_INVALIDAS} más)" if len(invalidas) > MAX_INVALIDAS else ""
        raise ValueError(
            f"{ruta.name}: cifras que no son números válidos (NaN, infinito, negativos, notación "
            f"científica u otro formato) en {len(invalidas)} celda(s): {listado}{resto}")
    return filas
