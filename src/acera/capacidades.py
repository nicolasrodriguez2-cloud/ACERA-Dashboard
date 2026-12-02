"""Correcciones de capacidad (MWh): detecta MWh con error de unidad, registra la corrección con su
fuente y la aplica sin tocar nunca el CSV del mapa. Sin red.

Detección: duración = MWh / MW de almacenamiento. Es sospechosa si cae fuera de la banda
`duracion_sospecha_min`..`duracion_sospecha_max` (0,25 a 16 h). Solo se propone corregir (factor
1000 o 1/1000) cuando el factor deja la duración entre `duracion_min` y `duracion_max` (0,5 a 12 h):
BESS Cochrane (20 MW, 4 MWh) solo se avisa. Las cuatro cifras son opcionales en `config/pais.json`.

Una corrección es una fila de `datos/correcciones_mwh.csv` con su fuente y su cita literal; la
escribe el comando `corregir-capacidad` y la revisa `validar` (`errores`). `aplicar` la usa solo si
el MWh actual de la fila del mapa es igual a `mwh_mapa`: si ACERA ya corrigió el mapa, la corrección
queda "obsoleta" (sale en el PR como "no se aplica": el mapa cambió o ya está corregido) y así nunca se corrige dos veces.
`pipeline._corregir` la llama justo después de que existen los ids de proyecto.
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

from acera import cruces as _cruces
from acera import registro as _registro
from acera.identidad import Registro, leer_estado
from acera.lectura import Fila
from acera.render import leer_config

CSV = Path("datos") / "correcciones_mwh.csv"
PREFIJO_TMP = ".tmp-"
FACTORES = (1000.0, 0.001)
TIPOS_FUENTE = ("oficial", "empresa", "prensa")
TOLERANCIA_FACTOR = 0.01  # mwh_corregido = mwh_mapa * factor, con ±1 %
TOLERANCIA_DEFECTO = 0.15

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


def formato(valor: float) -> str:
    """Cifra al estilo del reporte: "3.010" y "3,01" (punto de miles, coma decimal)."""
    entero, _, dec = f"{valor:,.3f}".partition(".")
    dec = dec.rstrip("0")
    entero = entero.replace(",", ".")
    return f"{entero},{dec}" if dec else entero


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


def validar_correccion(c: Correccion, mw: float | None, config: dict) -> list[str]:
    """Fallos de una corrección (lista vacía si pasa): factor distinto de 1000 y 1/1000,
    `mwh_corregido` que no es `mwh_mapa * factor` (±1 %), duración final fuera de la banda plausible
    o sin MW para calcularla, y cita sin una cifra de MWh igual al `mwh_corregido` (±`tolerancia`).
    La cita entiende "1.300 MWh" (punto de miles), "3,01 GWh" (coma decimal, ×1000) y MWh."""
    from acera import verificar  # import tardío: verificar importa entradas, que importa este módulo
    fallos = []
    if not any(math.isclose(c.factor, f, rel_tol=1e-9) for f in FACTORES):
        fallos.append(f"factor {c.factor:g} inválido: solo 1000 o 0,001 (error de unidad)")
    elif not _cerca(c.mwh_corregido, c.mwh_mapa * c.factor, TOLERANCIA_FACTOR):
        fallos.append(f"mwh_corregido {formato(c.mwh_corregido)} no es mwh_mapa "
                      f"{formato(c.mwh_mapa)} por el factor {c.factor:g} (±1 %)")
    lo, hi, _, _ = banda(config)
    d = duracion(mw, c.mwh_corregido)
    if d is None:
        fallos.append("no se puede comprobar la duración final: el proyecto no tiene MW de "
                      "almacenamiento")
    elif not lo <= d <= hi:
        fallos.append(f"la duración final ({d:.3g} h) queda fuera de {lo:g} a {hi:g} h")
    tolerancia = config.get("tolerancia", TOLERANCIA_DEFECTO)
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
    `validar_correccion` (factor distinto de 1000 y 0,001, duración final o cita incoherentes)."""
    try:
        lineas, problemas = _leer(raiz)
    except ValueError as e:
        return [str(e)]
    nombre = CSV.as_posix()
    por_id = {r.id: r for r in leer_estado(Path(raiz) / "estado")}
    config = _config(raiz)
    vistos: set[str] = set()
    for n, c in lineas:
        donde = f"{nombre}, línea {n} ({c.id_proyecto})"
        if c.id_proyecto in vistos:
            problemas.append(f"{donde}: el id está más de una vez (un id solo una corrección)")
        vistos.add(c.id_proyecto)
        reg = por_id.get(c.id_proyecto)
        if reg is None:
            problemas.append(f"{donde}: el id {c.id_proyecto} no existe en el estado de proyectos")
            continue
        problemas += [f"{donde}: {f}" for f in validar_correccion(c, reg.mw_alm, config)]
    return problemas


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
    todos = [c for c in _cruces.cargar(raiz) if c.id_proyecto == id_]  # ya leídos sin error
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

    urls_registro = {u for m in meses if (u := _cruces._url_fuente(config, m))}
    if url in urls_registro:  # fuente: el registro del Ministerio; la cita es su línea
        if tipo_fuente not in (None, "oficial"):
            print("ACERA: el registro del Ministerio es una fuente oficial.", file=err)
            return 1
        r = _registro_del_ministerio(raiz, id_, url, config)
        if isinstance(r, str):
            print(f"ACERA: {r}.", file=err)
            return 1
        cruce, fila = r
        if not _cerca(mwh, fila.mwh, config.get("tolerancia", TOLERANCIA_DEFECTO)):
            print(f"ACERA: el MWh del registro ({formato(fila.mwh)}) no coincide con {formato(mwh)} "
                  f"(±{config.get('tolerancia', TOLERANCIA_DEFECTO):.0%}).", file=err)
            return 1
        tipo_fuente, cita = "oficial", cruce.cita
    else:
        if not url.startswith(("http://", "https://")) or tipo_fuente is None or not (cita or "").strip():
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
    fallos = validar_correccion(c, p.mw_alm, config)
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
