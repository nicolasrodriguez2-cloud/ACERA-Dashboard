"""Lectura y validación de las entradas del mes (CSV, alias, proveedores, config).

Todo error esperado de datos se anota como texto, sin traceback: `preparar` devuelve la lista
completa de problemas para que la alerta los liste todos de una vez.
"""
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

from acera.comparar import validar
from acera.datos import Dato, cargar_proveedores, errores_avisos
from acera.lectura import EsquemaError, Fila, leer_csv
from acera import capacidades, cruces, registro
from acera.normalizar import Alias, normalizar_region
from acera.render import canonizar_datos, leer_config

NOMBRE_CSV = "Mapa de Proyectos ACERA.csv"
CLAVES_CONFIG = ("estados", "estados_por_defecto", "umbral_mwh", "tolerancia")
MAX_CIFRAS_LISTADAS = 10


class ErrorDatos(Exception):
    """Error esperado en los datos de entrada; `errores` es el texto de cada problema."""

    def __init__(self, errores: list[str]):
        self.errores = list(errores)
        super().__init__("; ".join(self.errores))


@dataclass
class Entradas:
    filas: list[Fila]
    alias: Alias
    config: dict
    publicos: list[Dato]  # proveedores públicos, ya con el proveedor canónico


def _intentar(errores: list[str], nombre: str, fn):
    """Resultado de fn(), o None tras anotar en `errores` el problema (sin traceback)."""
    try:
        return fn()
    except FileNotFoundError:
        errores.append(f"No se encontró {nombre}")
    except EsquemaError as e:
        errores.append(str(e))
    except (ValueError, KeyError, csv.Error, OSError) as e:
        texto = str(e)
        errores.append(texto if Path(nombre).name in texto else f"{nombre}: {texto}")
    return None


def o_error(nombre: str, fn):
    errores: list[str] = []
    resultado = _intentar(errores, nombre, fn)
    if errores:
        raise ErrorDatos(errores)
    return resultado


def _leer_filas(ruta: Path) -> list[Fila]:
    try:
        return leer_csv(ruta)
    except AttributeError:  # fila con menos columnas que la cabecera
        raise ValueError(f"{ruta.name}: hay filas con menos columnas que la cabecera") from None


def _numero_positivo(valor) -> bool:
    return (isinstance(valor, int | float) and not isinstance(valor, bool)
            and math.isfinite(valor) and valor > 0)


def _entero(valor, minimo: int) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and valor >= minimo


def _lista_de_texto(valor) -> bool:
    return (isinstance(valor, list) and bool(valor)
            and all(isinstance(v, str) and v.strip() for v in valor))


def _validar_config(config: dict) -> list[str]:
    """Problemas de tipo en `config/pais.json`, uno por clave, con el valor que se leyó."""
    problemas = []

    def malo(clave: str, debe: str) -> None:
        problemas.append(f"config/pais.json: {clave} debe ser {debe} (se leyó "
                         f"{json.dumps(config[clave], ensure_ascii=False)})")

    for clave in ("tolerancia", "umbral_mwh"):
        if not _numero_positivo(config[clave]):
            malo(clave, "un número mayor que 0")
    for clave in ("estados", "estados_por_defecto"):
        if not _lista_de_texto(config[clave]):
            malo(clave, "una lista no vacía de textos")
    if (_lista_de_texto(config["estados"]) and _lista_de_texto(config["estados_por_defecto"])
            and not set(config["estados_por_defecto"]) <= set(config["estados"])):
        fuera = [e for e in config["estados_por_defecto"] if e not in config["estados"]]
        problemas.append("config/pais.json: estados_por_defecto debe ser un subconjunto de "
                         f"estados (no están en estados: {', '.join(fuera)})")
    if "dias_revision" in config and not _entero(config["dias_revision"], 1):
        malo("dias_revision", "un entero mayor que 0")
    if "tope_busquedas" in config and not _entero(config["tope_busquedas"], 1):
        malo("tope_busquedas", "un entero de al menos 1")
    if "tope_copias_mes" in config and not _entero(config["tope_copias_mes"], 1):
        malo("tope_copias_mes", "un entero de al menos 1")
    if "plantilla_url_reporte" in config:  # opcional: solo se exige con PDF en entrada/ministerio/
        url = config["plantilla_url_reporte"]
        if not (isinstance(url, str) and "{mes_nombre}" in url and "{anio}" in url):
            malo("plantilla_url_reporte", "un texto con {mes_nombre} y {anio}")
    for clave in ("palabras_tipo", "palabras_genericas", "palabras_etapa"):  # opcionales: cruces usa valores por defecto
        if clave in config and not _lista_de_texto(config[clave]):
            malo(clave, "una lista no vacía de textos")
    if "tolerancia_cifras" in config and not _numero_positivo(config["tolerancia_cifras"]):
        malo("tolerancia_cifras", "un número mayor que 0")  # opcional: 0,15 por defecto
    for clave in capacidades.DURACIONES:  # opcionales: capacidades usa valores por defecto
        if clave in config and not _numero_positivo(config[clave]):
            malo(clave, "un número mayor que 0")
    if all(_numero_positivo(config[c]) for c in capacidades.DURACIONES if c in config):
        lo, hi, smin, smax = capacidades.banda(config)
        if not smin <= lo < hi <= smax:
            problemas.append("config/pais.json: las duraciones deben cumplir duracion_sospecha_min "
                             "<= duracion_min < duracion_max <= duracion_sospecha_max (se leyó "
                             f"{smin:g}, {lo:g}, {hi:g}, {smax:g})")
    return problemas


def _leer_config(ruta: Path) -> dict:
    config = leer_config(ruta)
    if not isinstance(config, dict):
        raise ValueError(f"config/{ruta.name}: debe ser un objeto JSON con las claves "
                         f"{', '.join(CLAVES_CONFIG)}")
    faltan = [c for c in CLAVES_CONFIG if c not in config]
    if faltan:
        raise ValueError(f"{ruta.name}: faltan las claves {', '.join(faltan)}")
    problemas = _validar_config(config)
    if problemas:
        raise ValueError("; ".join(problemas))
    return config


def _leer_resumen(base_diff: Path) -> dict | None:
    ruta = base_diff / "resumen.json"
    if not ruta.is_file():
        return None
    resumen = json.loads(ruta.read_text(encoding="utf-8"))
    if not all(isinstance(resumen.get(k), int | float) for k in ("proyectos", "mwh_alm")):
        raise ValueError(f"{ruta.name}: debe tener los números proyectos y mwh_alm")
    return resumen


def totales(filas: list[Fila]) -> dict:
    """Totales que se guardan en estado/resumen.json: los mismos que compara `validar`."""
    return {"proyectos": len(filas),
            "mwh_alm": sum(f.mwh or 0 for f in filas if f.tiene_almacenamiento)}


def _errores_csv(filas: list[Fila], resumen_previo: dict | None, tolerancia: float) -> list[str]:
    errores = validar(filas, resumen_previo, tolerancia)
    desconocidas: dict[str, list[Fila]] = {}
    for f in filas:
        try:
            normalizar_region(f.region)
        except ValueError:
            desconocidas.setdefault(f.region, []).append(f)
    for region, grupo in desconocidas.items():
        errores.append(f"Región desconocida {region!r} en {len(grupo)} fila(s) del CSV "
                       f"(p. ej. fila {grupo[0].fila}: {grupo[0].nombre})")
    malas = [f for f in filas
             if any(v is not None and not math.isfinite(v) for v in (f.mw, f.mw_alm, f.mwh))]
    if malas:
        listado = ", ".join(f"fila {f.fila} ({f.nombre})" for f in malas[:MAX_CIFRAS_LISTADAS])
        errores.append(f"Cifras que no son números finitos (NaN o infinito) en {len(malas)} "
                       f"fila(s) del CSV: {listado}")
    return errores


def preparar(raiz: Path, base_diff: Path | None) -> tuple[Entradas | None, list[str]]:
    """Lee y valida todas las entradas; devuelve (entradas, []) o (None, errores)."""
    errores: list[str] = []
    config = _intentar(errores, "config/pais.json",
                       lambda: _leer_config(raiz / "config" / "pais.json"))
    ruta_alias = raiz / "datos" / "alias.csv"
    alias = _intentar(errores, "datos/alias.csv",
                      lambda: Alias.cargar(ruta_alias) if ruta_alias.is_file() else Alias({}))
    filas = _intentar(errores, f"entrada/{NOMBRE_CSV}",
                      lambda: _leer_filas(raiz / "entrada" / NOMBRE_CSV))
    ruta_prov = raiz / "datos" / "proveedores.csv"
    publicos = _intentar(errores, "datos/proveedores.csv",
                         lambda: cargar_proveedores(ruta_prov) if ruta_prov.is_file() else [])
    previo = _intentar(errores, "estado/resumen.json",
                       lambda: _leer_resumen(base_diff)) if base_diff else None
    if filas is not None and config is not None:
        errores += _errores_csv(filas, previo, config["tolerancia"])
    if errores:
        return None, errores
    return Entradas(filas, alias, config, canonizar_datos(publicos, alias)), []


def validar_entrada(raiz: Path, base_diff: Path | None = None) -> list[str]:
    """Errores de las entradas (lista vacía si todo está bien). `base_diff` aporta el resumen
    contra el que se comparan los totales; si no existe, solo se exige un CSV no vacío. Suma los
    errores del reporte del Ministerio (`entrada/ministerio/`, ver `registro.errores`), los de
    `datos/cruces.csv` (ver `cruces.errores`) y los de `datos/correcciones_mwh.csv` (ver
    `capacidades.errores`) y los de `datos/avisos_verificacion.csv` (ver `datos.errores_avisos`)."""
    return (preparar(Path(raiz), base_diff)[1] + registro.errores(Path(raiz))
            + cruces.errores(Path(raiz)) + capacidades.errores(Path(raiz))
            + errores_avisos(Path(raiz)))
