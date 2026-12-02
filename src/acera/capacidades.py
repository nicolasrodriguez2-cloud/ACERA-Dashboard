"""Correcciones de capacidad (MWh): detecta MWh con error de unidad, registra la corrección con su
fuente y la aplica sin tocar nunca el CSV del mapa. Sin red.

Detección: duración = MWh / MW de almacenamiento. Es sospechosa si cae fuera de la banda
`duracion_sospecha_min`..`duracion_sospecha_max` (0,25 a 16 h). Solo se propone corregir (factor
1000 o 1/1000) cuando el factor deja la duración entre `duracion_min` y `duracion_max` (0,5 a 12 h):
BESS Cochrane (20 MW, 4 MWh) solo se avisa. Las cuatro cifras son opcionales en `config/pais.json`.

Una corrección es una fila de `datos/correcciones_mwh.csv` con su fuente y su cita literal; la
escribe el comando `corregir-capacidad` y la revisa `validar` (`errores`). El factor es 1000 o 1/1000;
cualquier otro solo si la persona dueña confirmó ese MWh en `datos/capacidades_confirmadas.csv` y la
fuente es el registro del Ministerio con cruce fuerte (`validar_correccion`). `aplicar` la usa solo si
el MWh actual de la fila del mapa es igual a `mwh_mapa`: si ACERA ya corrigió el mapa, la corrección
queda "obsoleta" (sale en el PR como "no se aplica": el mapa cambió o ya está corregido) y así nunca se corrige dos veces.
`pipeline._corregir` la llama justo después de que existen los ids de proyecto.

`distintas` compara el MWh del mapa con el del registro del Ministerio (último mes) para los
proyectos que cruzan con él, sin corregir nada; `datos/capacidades_confirmadas.csv` guarda lo que
la persona dueña confirma en el chat (`cargar_confirmadas`) y `separar_confirmadas` lo cruza con
las distintas para el resumen del PR.
"""
import csv
import io
import math
import os
import tempfile
from dataclasses import dataclass, fields, replace
from datetime import date
from pathlib import Path
from typing import TextIO
from urllib.parse import urlparse

from acera import cruces as _cruces
from acera import registro as _registro
from acera.identidad import Registro, leer_estado
from acera.lectura import Fila
from acera.render import leer_config

CSV = Path("datos") / "correcciones_mwh.csv"
CSV_CONFIRMADAS = Path("datos") / "capacidades_confirmadas.csv"
COLUMNAS_CONFIRMADAS = ("id_proyecto", "mw", "mwh", "confirmado_por", "fecha", "nota")
PREFIJO_TMP = ".tmp-"
FACTORES = (1000.0, 0.001)
TIPOS_FUENTE = ("oficial", "empresa", "prensa")
TOLERANCIA_FACTOR = 0.01  # mwh_corregido = mwh_mapa * factor, con ±1 %

# Valores por defecto cuando `config/pais.json` no trae las cifras (las reales viven allí).
DURACIONES = {"duracion_min": 0.5, "duracion_max": 12.0,
              "duracion_sospecha_min": 0.25, "duracion_sospecha_max": 16.0}


@dataclass(frozen=True)
class Correccion:
    id_proyecto: str
    mwh_mapa: float  # el MWh que traía el mapa cuando se registró
    mwh_corregido: float
    factor: float  # 1000.0 o 0.001
    duracion_antes: float  # horas (MWh / MW)
    duracion_despues: float
    fuente_url: str
    tipo_fuente: str  # oficial | empresa | prensa
    cita: str  # frase literal de la fuente (o la línea del registro del Ministerio)
    fecha: str  # AAAA-MM-DD en que se registró
    fecha_fuente: str  # fecha de publicación de la fuente; "" si no se conoce


COLUMNAS = tuple(f.name for f in fields(Correccion))
_NUMERICAS = ("mwh_mapa", "mwh_corregido", "factor", "duracion_antes", "duracion_despues")


formato = _cruces.formato_mwh  # una sola función de formato de cifras (ver `cruces`)


def banda(config: dict) -> tuple[float, float, float, float]:
    """(duracion_min, duracion_max, duracion_sospecha_min, duracion_sospecha_max) con los valores
    por defecto de `DURACIONES` para las claves que `config` no trae."""
    d = {**DURACIONES, **{k: config[k] for k in DURACIONES if k in config}}
    return d["duracion_min"], d["duracion_max"], d["duracion_sospecha_min"], d["duracion_sospecha_max"]


# --- detección ---------------------------------------------------------------------------------

def duracion(mw: float | None, mwh: float | None) -> float | None:
    """Horas de descarga (MWh / MW), o None si falta alguna cifra o no es positiva."""
    if mw is None or mwh is None or mw <= 0 or mwh <= 0:
        return None
    return mwh / mw


def _sospechosa(d: float | None, config: dict) -> bool:
    _, _, smin, smax = banda(config)
    return d is not None and not smin <= d <= smax


def factor_sospechado(mw: float | None, mwh: float | None, config: dict) -> float | None:
    """1000.0 o 0.001 si la duración está fuera de la banda sospechosa y ese factor la deja entre
    `duracion_min` y `duracion_max`; si no, None (duración normal, o error que no es de unidad)."""
    d = duracion(mw, mwh)
    if not _sospechosa(d, config):
        return None
    lo, hi, _, _ = banda(config)
    return next((f for f in FACTORES if lo <= d * f <= hi), None)


def sospechas(filas: list[Fila], ids: dict[int, str], correcciones: list[Correccion],
              config: dict) -> list[tuple[str, str, float, float]]:
    """(id, nombre, mwh, duración) de las filas con duración sospechosa y sin corrección.

    `ids` es fila -> id. Primero las que un factor 1000 o 1/1000 arregla, de mayor a menor MWh
    corregido; luego las que solo se avisan (error que no es de unidad)."""
    con_correccion = {c.id_proyecto for c in correcciones}
    salida = []
    for f in filas:
        id_ = ids.get(f.fila)
        d = duracion(f.mw_alm, f.mwh)
        if id_ is None or id_ in con_correccion or not _sospechosa(d, config):
            continue
        factor = factor_sospechado(f.mw_alm, f.mwh, config)
        clave = (factor is None, -(f.mwh * (factor or 1.0)), id_)
        salida.append((clave, (id_, f.nombre, f.mwh, d)))
    return [s for _, s in sorted(salida)]


# --- validación --------------------------------------------------------------------------------

def _cerca(a: float, b: float, tolerancia: float) -> bool:
    return b != 0 and abs(a - b) <= tolerancia * abs(b) + 1e-9


def _url_http(url: str) -> bool:
    """True si `url` es `http://` o `https://` (esquema en mayúsculas o minúsculas) con host, sin
    espacios, caracteres de control ni saltos de línea y sin usuario ni contraseña (`user:pw@`).
    Es el único criterio de URL de una corrección: lo usan `validar_correccion` y la CLI."""
    if not isinstance(url, str) or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        return False
    try:
        p = urlparse(url)
        p.port  # noqa: B018 (lanza ValueError si el puerto no es un número)
    except ValueError:
        return False
    return (p.scheme in ("http", "https") and bool(p.hostname)
            and p.username is None and p.password is None and "@" not in p.netloc)


MENSAJE_FACTOR_LIBRE = ("factor distinto de 1000: falta confirmación de la persona dueña en "
                        f"{CSV_CONFIRMADAS.as_posix()}")
MENSAJE_FUENTE_FACTOR_LIBRE = ("factor distinto de 1000: solo se acepta con la fuente oficial del "
                               "reporte del Ministerio")


def _fallos_de_factor(c: Correccion, confirmadas: dict[str, tuple[float | None, float]] | None,
                      config: dict) -> list[str]:
    """Fallos del factor: 1000 o 0,001 (error de unidad) con `mwh_corregido = mwh_mapa * factor`
    (±1 %); cualquier otro factor solo si `confirmadas` trae el id con un MWh confirmado igual al
    `mwh_corregido` (±1 %), el factor cambia el MWh (no está a ±1 % de 1) y la fuente es el reporte
    del Ministerio: `tipo_fuente` oficial y `fuente_url` la URL del reporte de algún mes
    (`config["plantilla_url_reporte"]`). Que la línea del registro y su cruce fuerte existan lo
    exigen `corregir-capacidad` y `verificar-datos`."""
    cifras = (c.factor, c.mwh_mapa, c.mwh_corregido)
    if not all(math.isfinite(x) and x > 0 for x in cifras):
        return [f"factor {c.factor:g} inválido: factor, mwh_mapa y mwh_corregido deben ser números "
                "finitos mayores que 0"]
    esperado = _cerca(c.mwh_corregido, c.mwh_mapa * c.factor, TOLERANCIA_FACTOR)
    detalle = (f"mwh_corregido {formato(c.mwh_corregido)} no es mwh_mapa "
               f"{formato(c.mwh_mapa)} por el factor {c.factor:g} (±1 %)")
    if any(math.isclose(c.factor, f, rel_tol=1e-9) for f in FACTORES):
        return [] if esperado else [detalle]
    confirmada = (confirmadas or {}).get(c.id_proyecto)
    if confirmada is None:
        return [f"factor {c.factor:g} inválido: {MENSAJE_FACTOR_LIBRE}"]
    if not _cerca(confirmada[1], c.mwh_corregido, TOLERANCIA_FACTOR):
        return [f"factor {c.factor:g} inválido: la confirmación de la persona dueña en "
                f"{CSV_CONFIRMADAS.as_posix()} ({formato(confirmada[1])} MWh) no coincide con el "
                f"MWh propuesto ({formato(c.mwh_corregido)} MWh)"]
    if _cerca(c.factor, 1.0, TOLERANCIA_FACTOR):
        return [f"factor {c.factor:g} inválido: no cambia el MWh del mapa (el factor libre es una "
                "corrección, no una confirmación)"]
    if c.tipo_fuente != "oficial" or _cruces.mes_de_url(config, c.fuente_url) is None:
        return [f"factor {c.factor:g} inválido: {MENSAJE_FUENTE_FACTOR_LIBRE}"]
    return [] if esperado else [detalle]


def validar_correccion(c: Correccion, mw: float | None, config: dict,
                       confirmadas: dict[str, tuple[float | None, float]] | None = None
                       ) -> list[str]:
    """Fallos de una corrección (lista vacía si pasa): `fuente_url` que no es `http(s)://` con host,
    factor distinto de 1000 y 1/1000 sin la confirmación de la persona dueña (`confirmadas`, de
    `cargar_confirmadas`: con ella y el registro del Ministerio como fuente se acepta cualquier
    factor), `mwh_corregido` que no es `mwh_mapa * factor` (±1 %), duración final fuera de la banda
    plausible o sin MW para calcularla, y cita sin una cifra de MWh igual al `mwh_corregido`
    (±`tolerancia_cifras`). La cita entiende "1.300 MWh" (punto de miles), "3,01 GWh" (coma decimal, ×1000)
    y MWh."""
    from acera import verificar  # import tardío: verificar importa entradas, que importa este módulo
    fallos = []
    if not _url_http(c.fuente_url):
        fallos.append(f"fuente_url {c.fuente_url!r} inválida: debe ser http:// o https:// con un host")
    fallos += _fallos_de_factor(c, confirmadas, config)
    lo, hi, _, _ = banda(config)
    d = duracion(mw, c.mwh_corregido)
    if d is None:
        fallos.append("no se puede comprobar la duración final: el proyecto no tiene MW de "
                      "almacenamiento")
    elif not lo <= d <= hi:
        fallos.append(f"la duración final ({d:.4g} h) queda fuera de {lo:g} a {hi:g} h")
    tolerancia = _cruces.tolerancia_cifras(config)
    coincide = verificar.cifras_coinciden(c.cita, None, c.mwh_corregido, tolerancia)
    if coincide is None:
        fallos.append("la cita no trae ninguna cifra de MW o MWh")
    elif not coincide:
        fallos.append(f"ninguna cifra de MWh de la cita coincide con {formato(c.mwh_corregido)} "
                      f"MWh (±{tolerancia:.0%})")
    return fallos


# --- correcciones_mwh.csv ----------------------------------------------------------------------

def _num(valor: float) -> str:
    return str(int(valor)) if float(valor).is_integer() else repr(float(valor))


def _fecha_valida(texto: str) -> bool:
    try:
        return date.fromisoformat(texto).isoformat() == texto
    except ValueError:
        return False


def _leer(raiz: Path) -> tuple[list[tuple[int, Correccion]], list[str]]:
    """((línea, corrección) de cada fila válida, problemas por fila). ValueError si el archivo no
    se puede leer o las columnas no son las esperadas."""
    ruta = Path(raiz) / CSV
    if not ruta.is_file():
        return [], []
    nombre = CSV.as_posix()
    lineas: list[tuple[int, Correccion]] = []
    problemas: list[str] = []
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            lector = csv.reader(f)
            cabecera = next(lector, None)
            if cabecera is None or tuple(cabecera) != COLUMNAS:
                raise ValueError(f"{nombre}: las columnas deben ser {', '.join(COLUMNAS)}")
            for n, r in enumerate(lector, start=2):
                donde = f"{nombre}, línea {n}"
                if len(r) != len(COLUMNAS):
                    problemas.append(f"{donde}: debe tener {len(COLUMNAS)} columnas")
                    continue
                d = dict(zip(COLUMNAS, r))
                try:
                    numeros = {k: float(d[k]) for k in _NUMERICAS}
                except ValueError:
                    problemas.append(f"{donde}: mwh_mapa, mwh_corregido, factor y las duraciones "
                                     "deben ser números")
                    continue
                if not all(math.isfinite(v) for v in numeros.values()):
                    problemas.append(f"{donde}: las cifras deben ser números finitos")
                elif not d["id_proyecto"]:
                    problemas.append(f"{donde}: falta id_proyecto")
                elif d["tipo_fuente"] not in TIPOS_FUENTE:
                    problemas.append(f"{donde}: tipo_fuente {d['tipo_fuente']!r} inválido "
                                     f"(válidos: {', '.join(TIPOS_FUENTE)})")
                elif not _fecha_valida(d["fecha"]) or (
                        d["fecha_fuente"] and not _fecha_valida(d["fecha_fuente"])):
                    problemas.append(f"{donde}: fecha y fecha_fuente deben ser AAAA-MM-DD")
                elif not d["fuente_url"] or not d["cita"]:
                    problemas.append(f"{donde}: faltan fuente_url o cita")
                else:
                    lineas.append((n, Correccion(**{**d, **numeros})))
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{nombre}: no se pudo leer ({e})") from None
    return lineas, problemas


def cargar(raiz: Path) -> list[Correccion]:
    """Correcciones de `datos/correcciones_mwh.csv` ([] si no existe); ValueError si está dañado."""
    lineas, problemas = _leer(raiz)
    if problemas:
        raise ValueError("; ".join(problemas))
    return [c for _, c in lineas]


def _texto_csv(correcciones: list[Correccion]) -> str:
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(COLUMNAS)
    for c in correcciones:
        w.writerow([c.id_proyecto, _num(c.mwh_mapa), _num(c.mwh_corregido), _num(c.factor),
                    _num(c.duracion_antes), _num(c.duracion_despues), c.fuente_url,
                    c.tipo_fuente, c.cita, c.fecha, c.fecha_fuente])
    return salida.getvalue()


def guardar(raiz: Path, c: Correccion) -> None:
    """Agrega la corrección a `datos/correcciones_mwh.csv`. Un id solo una vez: con otra fila ya
    registrada para el mismo id, ValueError (si es idéntica no hace nada). Escritura atómica
    (temporal en la misma carpeta y `os.replace`)."""
    existentes = cargar(raiz)
    previa = next((e for e in existentes if e.id_proyecto == c.id_proyecto), None)
    if previa is not None:
        if previa == c:
            return
        raise ValueError(f"{CSV.as_posix()}: {c.id_proyecto} ya tiene una corrección; si hay que "
                         "rehacerla, bórrala a mano del archivo y vuelve a registrarla")
    destino = Path(raiz) / CSV
    contenido = _texto_csv(existentes + [c]).encode("utf-8")
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=PREFIJO_TMP, dir=destino.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(contenido)
        os.replace(tmp, destino)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _config(raiz: Path) -> dict:
    try:
        config = leer_config(Path(raiz) / "config" / "pais.json")
    except (OSError, ValueError):
        return {}  # los problemas de la configuración los informa `preparar`
    return config if isinstance(config, dict) else {}


def errores(raiz: Path) -> list[str]:
    """Problemas de `datos/correcciones_mwh.csv` para `validar`: columnas, tipo de fuente o fecha
    inválidos, id que no existe en el estado de proyectos, un id repetido y cada fallo de
    `validar_correccion` (fuente_url, factor, duración final o cita incoherentes; un factor distinto
    de 1000 y 0,001 solo con lo que confirma `datos/capacidades_confirmadas.csv`).
    Suma los de `datos/capacidades_confirmadas.csv` (`errores_confirmadas`)."""
    try:
        lineas, problemas = _leer(raiz)
    except ValueError as e:
        return [str(e)] + errores_confirmadas(raiz)
    nombre = CSV.as_posix()
    por_id = {r.id: r for r in leer_estado(Path(raiz) / "estado")}
    config = _config(raiz)
    try:
        confirmadas = _leer_confirmadas(raiz)[0]
    except ValueError:
        confirmadas = {}  # el archivo dañado lo informa `errores_confirmadas`
    vistos: set[str] = set()
    oficiales = _oficiales_del_registro(raiz, config)
    for n, c in lineas:
        donde = f"{nombre}, línea {n} ({c.id_proyecto})"
        if c.id_proyecto in vistos:
            problemas.append(f"{donde}: el id está más de una vez (un id solo una corrección)")
        vistos.add(c.id_proyecto)
        reg = por_id.get(c.id_proyecto)
        if reg is None:
            problemas.append(f"{donde}: el id {c.id_proyecto} no existe en el estado de proyectos")
            continue
        problemas += [f"{donde}: {f}" for f in validar_correccion(c, reg.mw_alm, config, confirmadas)]
        problemas += [f"{donde}: {f}" for f in oficiales(c)]
    return problemas + errores_confirmadas(raiz)


def _oficiales_del_registro(raiz: Path, config: dict):
    """Función `c -> fallos` de una corrección `oficial` cuya URL es la del reporte del Ministerio de
    algún mes: se comprueba sin red con `verificar.verificar_registro` (la cita es una línea de
    `datos/registro_ministerio.csv` de ese mes, con el MWh corregido y un cruce fuerte de esa línea).
    Así `validar` no deja pasar un factor libre o un factor 1000 con una cita que no sale del
    registro (sea cual sea su `tipo_fuente`: una URL del Ministerio con tipo prensa o empresa es un
    error). Aquí se usan los cruces guardados, no los de hoy: si el registro o el mapa cambian y
    el cruce deja de re-evaluar, una corrección ya registrada no frena el mes (R13: la deriva va
    al PR); `verificar-datos` sí exige la fuerza de hoy (`cruces.vigentes`). Las demás
    correcciones no se tocan. Un registro o `cruces.csv` dañado cuenta como
    vacío (lo informan sus propios errores): la corrección falla igual."""
    from acera import verificar  # import tardío: verificar importa este módulo
    try:
        filas = _registro.cargar(raiz)
    except ValueError:
        filas = []
    try:
        cruzados = _cruces.cargar(raiz)  # lo guardado: la deriva del mapa no detiene `validar`
    except ValueError:
        cruzados = []
    tolerancia = _cruces.tolerancia_cifras(config)

    def fallos(c: Correccion) -> list[str]:
        mes = _cruces.mes_de_url(config, c.fuente_url)
        if mes is None:
            return []
        previos = ([] if c.tipo_fuente == "oficial" else
                   [f"la URL es la del reporte del Ministerio: tipo_fuente debe ser oficial "
                    f"(dice {c.tipo_fuente})"])
        return previos + verificar.verificar_registro(c, mes, filas, cruzados, tolerancia)
    return fallos


# --- capacidades_confirmadas.csv ---------------------------------------------------------------

def _leer_confirmadas(raiz: Path) -> tuple[dict[str, tuple[float | None, float]], list[str]]:
    """({id: (mw, mwh)} de las filas válidas, problemas por línea). Un archivo ausente es "ninguna";
    ValueError solo si no se puede leer o las columnas no son las esperadas."""
    ruta = Path(raiz) / CSV_CONFIRMADAS
    if not ruta.is_file():
        return {}, []
    nombre = CSV_CONFIRMADAS.as_posix()
    por_id = {r.id for r in leer_estado(Path(raiz) / "estado")}
    confirmadas: dict[str, tuple[float | None, float]] = {}
    problemas: list[str] = []
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            lector = csv.reader(f)
            cabecera = next(lector, None)
            if cabecera is None or tuple(cabecera) != COLUMNAS_CONFIRMADAS:
                raise ValueError(f"{nombre}: las columnas deben ser "
                                 f"{', '.join(COLUMNAS_CONFIRMADAS)}")
            for n, r in enumerate(lector, start=2):
                donde = f"{nombre}, línea {n}"
                if len(r) != len(COLUMNAS_CONFIRMADAS):
                    problemas.append(f"{donde}: debe tener {len(COLUMNAS_CONFIRMADAS)} columnas")
                    continue
                d = dict(zip(COLUMNAS_CONFIRMADAS, r))
                id_ = d["id_proyecto"].strip()
                if not id_:
                    problemas.append(f"{donde}: falta id_proyecto")
                    continue
                donde = f"{donde} ({id_})"
                if id_ not in por_id:
                    problemas.append(f"{donde}: el id {id_} no existe en el estado de proyectos")
                    continue
                if id_ in confirmadas:
                    problemas.append(f"{donde}: el id está más de una vez (un id solo una "
                                     "confirmación)")
                    continue
                if not d["mwh"].strip():
                    problemas.append(f"{donde}: falta mwh (el MWh confirmado es obligatorio)")
                    continue
                try:
                    mw = float(d["mw"]) if d["mw"].strip() else None
                    mwh = float(d["mwh"])
                except ValueError:
                    problemas.append(f"{donde}: mw y mwh deben ser números (con punto decimal, "
                                     "sin separador de miles)")
                    continue
                if not (math.isfinite(mwh) and mwh > 0 and (mw is None or (math.isfinite(mw) and mw > 0))):
                    problemas.append(f"{donde}: mw y mwh deben ser números finitos y positivos")
                elif not d["confirmado_por"].strip():
                    problemas.append(f"{donde}: falta confirmado_por")
                elif not _fecha_valida(d["fecha"]):
                    problemas.append(f"{donde}: fecha debe ser AAAA-MM-DD")
                else:
                    confirmadas[id_] = (mw, mwh)
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{nombre}: no se pudo leer ({e})") from None
    return confirmadas, problemas


def cargar_confirmadas(raiz: Path) -> dict[str, tuple[float | None, float]]:
    """`datos/capacidades_confirmadas.csv` -> {id: (mw, mwh)} con lo que la persona dueña confirmó
    en el chat (`mw` puede ir vacío: None). {} si el archivo no existe; ValueError con un mensaje
    por línea si hay un id que no existe en el estado de proyectos, cifras que no son números
    positivos, un id repetido o columnas distintas de las esperadas."""
    confirmadas, problemas = _leer_confirmadas(raiz)
    if problemas:
        raise ValueError("; ".join(problemas))
    return confirmadas


def errores_confirmadas(raiz: Path) -> list[str]:
    """Problemas de `datos/capacidades_confirmadas.csv` para `validar` (uno por línea)."""
    try:
        return _leer_confirmadas(raiz)[1]
    except ValueError as e:
        return [str(e)]


# --- capacidades distintas: mapa frente a registro ---------------------------------------------

def _cruzados(registro: list[_registro.FilaRegistro], proyectos: list[Registro],
              grupos: dict[str, tuple[str, ...]], config: dict, hoy: date
              ) -> dict[str, list[_registro.FilaRegistro]]:
    """{id del proyecto: filas del último mes del registro que cruzan con él}, con la regla de
    `cruces.evaluar` (cada fila con su propio nombre; nada se guarda). Una fila cuyo nombre se
    repite en el mes es ambigua y no cruza. Filas con MWh que no es un número positivo no entran."""
    if not registro:
        return {}
    ultimo = max(f.mes for f in registro)
    filas: dict[str, list[_registro.FilaRegistro]] = {}
    for f in registro:
        if f.mes == ultimo:
            filas.setdefault(f.nombre, []).append(f)
    cruzados: dict[str, list[_registro.FilaRegistro]] = {}
    for nombre, mismas in filas.items():
        if len(mismas) > 1 or not math.isfinite(mismas[0].mwh) or mismas[0].mwh <= 0:
            continue
        c = _cruces.evaluar(nombre, registro, proyectos, grupos, config, hoy)
        if not isinstance(c, str) and c.mes_registro == ultimo:
            cruzados.setdefault(c.id_proyecto, []).append(mismas[0])
    return cruzados


def distintas(registro: list[_registro.FilaRegistro], proyectos: list[Registro],
              grupos: dict[str, tuple[str, ...]], config: dict,
              hoy: date) -> list[tuple[str, str, float, float, float]]:
    """(id, nombre, MWh del mapa, MWh del registro, razón mapa/registro) de los proyectos que
    cruzan con el registro del mes más reciente y cuyo MWh del mapa difiere del del registro en más
    de `config["tolerancia_cifras"]` sin ser un error de unidad (×1000 o ÷1000: esos salen como
    correcciones o como sospechas). De mayor a menor distancia entre las cifras.

    Cada fila del último mes se evalúa con su propio nombre y la misma regla que `cruces.evaluar`
    (un cruce fuerte por nombre basta; nada se guarda). `proyectos` trae el MWh que se quiere
    comparar: con el MWh ya corregido, un proyecto corregido sale de la lista cuando coincide con el
    registro. Un proyecto al que llegan dos filas no se compara (ver `dos_filas`), y una fila
    ambigua o con un MWh que no es un número positivo no cruza. Los proyectos retirados o sin MWh no
    entran."""
    tolerancia = _cruces.tolerancia_cifras(config)
    por_id = {p.id: p for p in proyectos}
    salida = []
    for id_, lista in _cruzados(registro, proyectos, grupos, config, hoy).items():
        p = por_id[id_]
        if len(lista) != 1 or p.retirado or not p.mwh or p.mwh <= 0:
            continue
        mwh_registro = lista[0].mwh
        if _cerca(p.mwh, mwh_registro, tolerancia):
            continue
        if any(_cerca(p.mwh * f, mwh_registro, tolerancia) for f in FACTORES):
            continue  # error de unidad: va como corrección o como sospecha
        salida.append((id_, p.nombre, p.mwh, mwh_registro, p.mwh / mwh_registro))
    return sorted(salida, key=lambda s: (-abs(math.log(s[4])), s[0]))


def dos_filas(registro: list[_registro.FilaRegistro], proyectos: list[Registro],
              grupos: dict[str, tuple[str, ...]], config: dict, hoy: date
              ) -> list[tuple[str, str, float | None, tuple[tuple[str, float], ...]]]:
    """(id, nombre, MWh del mapa, ((nombre de la fila, MWh), ...)) de los proyectos vigentes a los
    que cruzan dos o más filas del último mes del registro. `distintas` no los compara (no hay una
    cifra única del registro y no se suman); el PR los lista para que la persona dueña los mire."""
    por_id = {p.id: p for p in proyectos}
    salida = [(id_, por_id[id_].nombre, por_id[id_].mwh, tuple((f.nombre, f.mwh) for f in lista))
              for id_, lista in _cruzados(registro, proyectos, grupos, config, hoy).items()
              if len(lista) > 1 and not por_id[id_].retirado]
    return sorted(salida, key=lambda s: s[0])


def separar_confirmadas(distintas_: list[tuple[str, str, float, float, float]],
                        confirmadas: dict[str, tuple[float | None, float]], config: dict
                        ) -> tuple[list[tuple[str, str, float, float, float]],
                                   list[tuple[str, str, float, float]],
                                   list[tuple[str, str, float, float, float]]]:
    """(por revisar, correctas, por corregir) a partir de `distintas` y `cargar_confirmadas`.

    - por revisar: las distintas sin confirmación de la persona dueña (misma tupla que `distintas`);
    - correctas: (id, nombre, MWh del registro, MWh confirmado) cuando el MWh confirmado coincide con
      el del mapa (±`tolerancia_cifras`): el mapa es correcto y el registro está mal;
    - por corregir: (id, nombre, MWh del mapa, MWh del registro, MWh confirmado) cuando el confirmado
      difiere del mapa: falta registrar la corrección (`corregir-capacidad`).
    Una confirmación de un proyecto que no es distinto no aparece en ningún grupo."""
    tolerancia = _cruces.tolerancia_cifras(config)
    por_revisar, correctas, por_corregir = [], [], []
    for d in distintas_:
        id_, nombre, mwh_mapa, mwh_registro, _ = d
        if id_ not in confirmadas:
            por_revisar.append(d)
            continue
        mwh_confirmado = confirmadas[id_][1]
        if _cerca(mwh_mapa, mwh_confirmado, tolerancia):
            correctas.append((id_, nombre, mwh_registro, mwh_confirmado))
        else:
            por_corregir.append((id_, nombre, mwh_mapa, mwh_registro, mwh_confirmado))
    return por_revisar, correctas, por_corregir


# --- aplicación --------------------------------------------------------------------------------

def aplicar(filas: list[Fila], correcciones: list[Correccion],
            pares: dict[int, str]) -> tuple[list[Fila], list[Correccion], list[Correccion]]:
    """(filas corregidas, correcciones aplicadas, correcciones obsoletas). No toca la lista que
    recibe ni el CSV del mapa.

    `pares` es el mismo `fila -> id` (número de línea del CSV, `Fila.fila`) que usa `_ensamblar`.
    Una corrección se aplica solo si el MWh actual de su fila es igual a `mwh_mapa`; si no (ACERA ya
    arregló el mapa, o el proyecto ya no está), queda obsoleta y no se aplica."""
    por_id = {c.id_proyecto: c for c in correcciones}
    corregidas, aplicadas = [], {}
    for f in filas:
        c = por_id.get(pares.get(f.fila, ""))
        if c is not None and f.mwh is not None and math.isclose(f.mwh, c.mwh_mapa, rel_tol=1e-9):
            corregidas.append(replace(f, mwh=c.mwh_corregido))
            aplicadas[c.id_proyecto] = c
        else:
            corregidas.append(f)
    return (corregidas, [c for c in correcciones if c.id_proyecto in aplicadas],
            [c for c in correcciones if c.id_proyecto not in aplicadas])


def aplicar_a_registros(regs: list[Registro], aplicadas: list[Correccion]) -> list[Registro]:
    """Copias de `regs` con el MWh corregido de las correcciones aplicadas."""
    nuevo = {c.id_proyecto: c.mwh_corregido for c in aplicadas}
    return [replace(r, mwh=nuevo[r.id]) if r.id in nuevo and not r.retirado else r for r in regs]


def avisos(obsoletas: list[Correccion], regs: list[Registro]) -> list[str]:
    """Avisos de las correcciones que no se aplican porque su proyecto ya no está en el mapa
    (retirado, o un id que no existe). Las demás obsoletas van en el PR."""
    por_id = {r.id: r for r in regs}
    salida = []
    for c in obsoletas:
        r = por_id.get(c.id_proyecto)
        if r is None:
            salida.append(f"datos/correcciones_mwh.csv: la corrección de `{c.id_proyecto}` es de "
                          "un proyecto que no existe en el mapa y no se aplica.")
        elif r.retirado:
            salida.append(f"datos/correcciones_mwh.csv: la corrección de `{c.id_proyecto}` "
                          f"({' '.join(r.nombre.split())}) es de un proyecto retirado del mapa y "
                          "no se aplica.")
    return salida


# --- comando -----------------------------------------------------------------------------------

def _registro_del_ministerio(raiz: Path, id_: str, url: str, config: dict):
    """(cruce, fila del registro) del cruce fuerte de `id_` cuya fuente es `url`, o un texto con
    el motivo. La URL es la del reporte del mes (`config["plantilla_url_reporte"]`)."""
    todos = [c for c in _cruces.vigentes_de(raiz) if c.id_proyecto == id_]  # fuerza de hoy
    del_registro = [c for c in todos if url in (c.fuente_url, _cruces._url_fuente(config, c.mes_registro))]
    if not del_registro:
        return (f"{id_} no tiene un cruce con el registro del Ministerio para esa URL: corre "
                "`cruzar-nombres` con el nombre del proyecto")
    fuertes = [c for c in del_registro if c.fuerza == "fuerte"]
    if not fuertes:
        return (f"el cruce de {id_} con el registro es débil (anclas {', '.join(del_registro[0].anclas)})"
                ": una corrección oficial exige un cruce fuerte; busca una fuente con cita literal")
    cruce = max(fuertes, key=lambda c: c.mes_registro)
    filas = [f for f in _registro.cargar(raiz)
             if f.mes == cruce.mes_registro and f.nombre == cruce.nombre_registro]
    if len(filas) != 1:
        return (f"la fila «{cruce.nombre_registro}» de {cruce.mes_registro} ya no está (o está "
                "repetida) en datos/registro_ministerio.csv")
    return cruce, filas[0]


def ejecutar(raiz: Path, id_: str, mwh: float, url: str, tipo_fuente: str | None,
             cita: str | None, fecha_fuente: str | None, hoy: date, salida: TextIO,
             err: TextIO) -> int:
    """`corregir-capacidad`: valida y guarda la corrección. 0 si se guardó; 1 si se rechazó (el
    motivo va a `err`); 2 si faltan datos (estado, config) o son inválidos."""
    raiz = Path(raiz)
    try:
        config = leer_config(raiz / "config" / "pais.json")
        proyectos = {r.id: r for r in leer_estado(raiz / "estado")}
        guardadas = cargar(raiz)
        confirmadas = cargar_confirmadas(raiz)
        meses = ({f.mes for f in _registro.cargar(raiz)}
                 | {c.mes_registro for c in _cruces.cargar(raiz)})
    except (OSError, ValueError, KeyError) as e:
        print(f"ACERA: {e}", file=err)
        return 2
    if not proyectos:
        print("ACERA: falta estado/proyectos.csv (no hay proyectos del mapa).", file=err)
        return 2
    p = proyectos.get(id_)
    if p is None or p.retirado:
        print(f"ACERA: {id_} no es un proyecto vigente del mapa.", file=err)
        return 1
    if not (p.mwh and p.mwh > 0) or not math.isfinite(mwh) or mwh <= 0:
        print(f"ACERA: {id_} necesita un MWh del mapa y un --mwh positivos.", file=err)
        return 1
    if any(c.id_proyecto == id_ for c in guardadas):
        print(f"ACERA: {id_} ya tiene una corrección en {CSV.as_posix()}.", file=err)
        return 1
    if tipo_fuente is not None and tipo_fuente not in TIPOS_FUENTE:
        print(f"ACERA: tipo de fuente {tipo_fuente!r} inválido (válidos: {', '.join(TIPOS_FUENTE)}).",
              file=err)
        return 2
    if fecha_fuente and not _fecha_valida(fecha_fuente):
        print(f"ACERA: {fecha_fuente!r} no es una fecha AAAA-MM-DD.", file=err)
        return 2

    mes_url = _cruces.mes_de_url(config, url)
    if mes_url is not None and mes_url not in meses:
        print(f"ACERA: {url} es el reporte del Ministerio de {mes_url}, que no está en "
              f"{_registro.CSV.as_posix()}: sube el PDF a entrada/ministerio/ y corre `procesar`, "
              "o usa otra fuente (--tipo-fuente, --cita y --fecha-fuente).", file=err)
        return 1
    if mes_url is not None:  # fuente: el registro del Ministerio; la cita es su línea
        if tipo_fuente not in (None, "oficial"):
            print("ACERA: el registro del Ministerio es una fuente oficial.", file=err)
            return 1
        r = _registro_del_ministerio(raiz, id_, url, config)
        if isinstance(r, str):
            print(f"ACERA: {r}.", file=err)
            return 1
        cruce, fila = r
        if not _cerca(mwh, fila.mwh, _cruces.tolerancia_cifras(config)):
            print(f"ACERA: el MWh del registro ({formato(fila.mwh)}) no coincide con {formato(mwh)} "
                  f"(±{_cruces.tolerancia_cifras(config):.0%}).", file=err)
            return 1
        tipo_fuente, cita = "oficial", cruce.cita
    else:
        if not _url_http(url) or tipo_fuente is None or not (cita or "").strip():
            print("ACERA: una fuente que no es el registro del Ministerio necesita una URL "
                  "http(s), --tipo-fuente y --cita.", file=err)
            return 2
        if not fecha_fuente:
            print("ACERA: falta --fecha-fuente (AAAA-MM-DD).", file=err)
            return 2

    ratio = mwh / p.mwh
    factor = next((f for f in FACTORES if _cerca(ratio, f, TOLERANCIA_FACTOR)), ratio)
    c = Correccion(
        id_proyecto=id_, mwh_mapa=p.mwh, mwh_corregido=mwh, factor=factor,
        duracion_antes=duracion(p.mw_alm, p.mwh) or 0.0,
        duracion_despues=duracion(p.mw_alm, mwh) or 0.0, fuente_url=url,
        tipo_fuente=tipo_fuente, cita=" ".join(cita.split()), fecha=hoy.isoformat(),
        fecha_fuente=fecha_fuente or "")
    fallos = validar_correccion(c, p.mw_alm, config, confirmadas)
    if fallos:
        for f in fallos:
            print(f"ACERA: corrección rechazada: {f}", file=err)
        return 1
    try:
        guardar(raiz, c)
    except (OSError, ValueError) as e:
        print(f"ACERA: {e}", file=err)
        return 2
    print(f"corrección guardada: {id_} {p.nombre!r}: {formato(c.mwh_mapa)} -> "
          f"{formato(c.mwh_corregido)} MWh (factor {c.factor:g}; duración "
          f"{c.duracion_antes:.3g} h -> {c.duracion_despues:.3g} h)", file=salida)
    print(f"  fuente: {c.fuente_url} ({c.tipo_fuente})", file=salida)
    print(f"  cita: {c.cita}", file=salida)
    return 0
