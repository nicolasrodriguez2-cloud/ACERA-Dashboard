"""Cruces de nombres: une un nombre comercial (el de la prensa) con un proyecto del mapa a través
del reporte del Ministerio (`datos/registro_ministerio.csv`). Sin red.

Paso 1, nombre -> registro: el nombre núcleo (palabras distintivas, sin palabras de tipo) del nombre
buscado debe estar dentro del de `nombre` o de `nombre_anterior` de una fila del registro, y los
ordinales ("II", "2", "fase I") deben ser los mismos: "BESS Arica" no cruza "BESS Arica II". Con
dos o más filas no hay cruce. Solo cuenta el mes más reciente del registro.

Paso 2, registro -> mapa. Anclas:
  nombre       nombre núcleo del registro igual al del proyecto del mapa (A1)
  region       misma región (A2)
  mwh          MWh del mapa dentro de la tolerancia del MWh del registro (A3);
  mwh_unidad   lo mismo tras multiplicar por 1000 el MWh del mapa (error de unidad del mapa)
  grupo        el titular del mapa contiene el grupo del registro, un patrón de
               `datos/grupos.csv` o una palabra distintiva del nombre del grupo (A4)

Un candidato es un proyecto de la misma región con A1 o A3, sin conflicto de ordinales con la
fila del registro. Si algún candidato tiene A1 (nombre núcleo idéntico), solo cuentan los que
tienen A1: uno solo gana aunque otros coincidan únicamente por cifra (coincidencia casual), y dos o
más con A1 no cruzan (`candidatos_multiples`). Sin A1, manda la cifra: 0 candidatos es
`sin_candidato`, 2 o más `candidatos_multiples` (nada cruza), y uno solo pasa si cumple A2, A3 y A4.
Con el candidato elegido, pasa si cumple (A1 y A2) o (A2, A3 y A4), si no `anclas_insuficientes`.
Es "fuerte" con A1 y A2, o con A4 por el nombre del grupo o por un
patrón de grupos.csv que no es una palabra del nombre del grupo (p. ej. "GR " de Grenergy); es
"debil" si el único ancla de grupo es una palabra del nombre del grupo contenida en el titular
(p. ej. "verano" en "LAYLA DE VERANO SPA"). `estado_distinto` marca que el mapa y el registro no
están en la misma etapa.

Cada cruce se guarda en `datos/cruces.csv`, que solo lee la verificación de filas de proveedor y
nunca la identidad de proyectos (`identidad.py`). El mapa cambia cada mes, así que lo guardado
puede derivar: `validar` solo exige lo que no deriva solo (formato, `fuente_url`, que el
`nombre_registro` y la `cita` sean una línea del registro de ese mes, y fuerza `fuerte` si `nombre`
está en las anclas). La deriva va al PR (`ya_no_se_sostienen`, `con_deriva`) y no bloquea nada ni
borra nada. Los consumidores (nombres comerciales de `verificar-datos` y `fragmentos`, la ruta
oficial de las correcciones) no confían en la fuerza ni en las anclas guardadas: usan `vigentes`,
los cruces que HOY re-evalúan al mismo proyecto, con la fuerza y las anclas de hoy.
"""
import csv
import io
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass, fields, replace
from datetime import date
from pathlib import Path
from typing import TextIO

from acera import registro as _registro
from acera.identidad import Registro, leer_estado
from acera.normalizar import REGIONES, normalizar, normalizar_region
from acera.registro import FilaRegistro
from acera.render import leer_config

CSV = Path("datos") / "cruces.csv"
GRUPOS = Path("datos") / "grupos.csv"
PREFIJO_TMP = ".tmp-"
FUERZAS = ("fuerte", "debil")
SEPARADOR_ANCLAS = ";"
TOLERANCIA_CIFRAS = 0.15  # `config["tolerancia_cifras"]` (opcional): ancla A3, citas, `distintas`
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre")

# Valores por defecto cuando `config/pais.json` no trae las listas (las reales viven allí).
PALABRAS_TIPO = ("bess", "pfv", "pmgd", "parque", "fotovoltaico", "proyecto", "sistema",
                 "almacenamiento", "energía", "central", "planta", "de", "del", "la", "el", "ex")
PALABRAS_GENERICAS = ("solar", "sur", "norte", "este", "oeste", "fase", "etapa", "energy", "power",
                      "renewables", "renovables", "group", "grupo")

# Etapa del registro -> estado del mapa (normalizado). Los demás estados del mapa (Aprobado, En
# Calificación...) no tienen equivalente: el cruce sale con `estado_distinto`.
ETAPA_DEL_MAPA = {"en operacion": "operacion", "en pruebas": "pruebas",
                  "en construccion": "construccion"}

_MES = re.compile(r"(\d{4})-(0[1-9]|1[0-2])", re.ASCII)
_CAPACIDAD = re.compile(r"\b\d+(?:[.,]\d+)*\s*(?:mwh|mw|gwh|gw|kwh|kw)\b", re.I)
_ORDINAL = re.compile(r"(?:x{0,2}(?:ix|iv|v?i{0,3}))|\d+")


@dataclass(frozen=True)
class Cruce:
    id_proyecto: str
    nombre_comercial: str
    nombre_registro: str
    anclas: tuple[str, ...]
    fuerza: str  # fuerte | debil
    estado_distinto: bool
    mes_registro: str
    fuente_url: str
    cita: str  # la fila del registro: nombre | grupo | región | comuna | MWh
    fecha: str  # AAAA-MM-DD en que se evaluó


COLUMNAS = tuple(f.name for f in fields(Cruce))


# --- nombre núcleo -----------------------------------------------------------------------------

def _palabras(config: dict, clave: str, defecto: tuple[str, ...]) -> frozenset[str]:
    return frozenset(normalizar(p) for p in config.get(clave, defecto)) - {""}


def _es_ordinal(palabra: str) -> bool:
    return bool(_ORDINAL.fullmatch(palabra))


def nucleo_ordenado(texto: str, config: dict) -> tuple[str, ...]:
    """Las palabras de `nombre_nucleo` en el orden en que se escriben (para buscarlas como frase)."""
    tipo = _palabras(config, "palabras_tipo", PALABRAS_TIPO)
    palabras = normalizar(_CAPACIDAD.sub(" ", texto)).split()
    return tuple(p for p in palabras if p not in tipo)


def nombre_nucleo(texto: str, config: dict) -> frozenset[str]:
    """Palabras del nombre normalizado, sin las palabras de tipo (`config["palabras_tipo"]`) ni las
    cifras de capacidad ("200 MW"). Conserva ordinales y palabras genéricas: `_coincide` decide."""
    return frozenset(nucleo_ordenado(texto, config))


def frase_nucleo(texto: str, config: dict, min_largo: int = 5) -> str | None:
    """El nombre núcleo como frase contigua ("gran teno"), o None si no sirve para buscar: sin una
    palabra distintiva (no genérica ni ordinal) o de menos de `min_largo` caracteres."""
    palabras = nucleo_ordenado(texto, config)
    frase = " ".join(palabras)
    if len(frase) < min_largo or not _distintivas(frozenset(palabras), config):
        return None
    return frase


def es_buscable(texto: str, config: dict, min_largo: int = 5) -> bool:
    """El nombre sirve para buscarlo en un artículo: su núcleo trae una palabra distintiva y mide
    al menos `min_largo` caracteres (el mismo filtro de `frase_nucleo`)."""
    return frase_nucleo(texto, config, min_largo) is not None


def es_ordinal(palabra: str) -> bool:
    """La palabra normalizada es un ordinal de etapa ("ii", "iv", "2")."""
    return _es_ordinal(palabra)


def _distintivas(nucleo: frozenset[str], config: dict) -> frozenset[str]:
    genericas = _palabras(config, "palabras_genericas", PALABRAS_GENERICAS)
    return frozenset(p for p in nucleo if p not in genericas and not _es_ordinal(p))


def _coincide(buscado: frozenset[str], otro: frozenset[str], config: dict) -> bool:
    """Las palabras del buscado están, completas, en las del otro; los ordinales son los mismos;
    y el buscado trae al menos una palabra distintiva (no genérica)."""
    if not _distintivas(buscado, config) or not buscado <= otro:
        return False
    return {p for p in buscado if _es_ordinal(p)} == {p for p in otro if _es_ordinal(p)}


def _ordinal_en_conflicto(a: frozenset[str], b: frozenset[str], config: dict) -> bool:
    """Mismas palabras distintivas (al menos una en común) pero ordinales distintos: otra etapa
    del mismo nombre ("BESS Arica" frente a "BESS Arica II"), nunca el mismo proyecto."""
    return ({p for p in a if _es_ordinal(p)} != {p for p in b if _es_ordinal(p)}
            and bool(_distintivas(a, config) & _distintivas(b, config)))


# --- cifras y grupos ---------------------------------------------------------------------------

def tolerancia_cifras(config: dict) -> float:
    """Tolerancia relativa para comparar cifras de MWh (ancla A3 de los cruces, citas de las
    correcciones, `distintas`, `verificar-datos`): `config["tolerancia_cifras"]` o 0,15. Es otra
    clave que `config["tolerancia"]`, que solo controla los totales mensuales del CSV."""
    return config.get("tolerancia_cifras", TOLERANCIA_CIFRAS)


def _cerca(valor: float | None, ref: float, tolerancia: float) -> bool:
    return valor is not None and ref > 0 and abs(valor - ref) / ref <= tolerancia


def _contiene(texto_norm: str, patron_norm: str) -> bool:
    return bool(patron_norm) and f" {patron_norm} " in f" {texto_norm} "


def formato_mwh(valor: float) -> str:
    """Cifra al estilo del reporte: "3.010" y "3,01" (punto de miles, coma decimal, hasta 3
    decimales). La única función de formato de cifras: la usan las citas, los avisos y el PR."""
    entero, _, dec = f"{valor:,.3f}".partition(".")
    dec = dec.rstrip("0")
    entero = entero.replace(",", ".")
    return f"{entero},{dec}" if dec else entero


def _cita(f: FilaRegistro) -> str:
    nombre = f"{f.nombre} (Ex-{f.nombre_anterior})" if f.nombre_anterior else f.nombre
    return f"{nombre} | {f.grupo} | {f.region} | {f.comuna} | {formato_mwh(f.mwh)} MWh"


def _clave_cita(texto: str) -> tuple:
    """Clave de comparación de una cita de línea del registro (`_cita`): los cuatro primeros campos
    tal cual y el MWh como número, así "3,01 MWh" y "3,010 MWh" son la misma cifra. Un texto que no
    tiene esa forma se compara por su texto con los espacios normalizados."""
    partes = [" ".join(x.split()) for x in texto.split(" | ")]
    if len(partes) == 5 and partes[4].endswith(" MWh"):
        try:
            return (*partes[:4], round(float(partes[4][:-4].replace(".", "").replace(",", ".")), 6))
        except ValueError:
            pass
    return (" ".join(texto.split()),)


def misma_cita(a: str, b: str) -> bool:
    """¿Son la misma línea del registro? Compara el MWh como número, no como texto, para que el
    número de decimales con que se escribió la cita no cambie el resultado."""
    return _clave_cita(a) == _clave_cita(b)


def _ancla_grupo(titular_norm: str, grupo: str, grupos: dict[str, tuple[str, ...]],
                 config: dict) -> str | None:
    """"fuerte" si el titular trae el nombre del grupo o un patrón de grupos.csv que no es una
    palabra del nombre del grupo; "debil" si solo trae una palabra del nombre; None si nada."""
    nombre = normalizar(grupo)
    if not nombre:
        return None
    palabras_nombre = frozenset(nombre.split())
    if _contiene(titular_norm, nombre):
        return "fuerte"
    debil = False
    for clave, patrones in grupos.items():
        if normalizar(clave) != nombre:
            continue
        for patron in patrones:
            p = normalizar(patron)
            if _contiene(titular_norm, p):
                if not set(p.split()) <= palabras_nombre:
                    return "fuerte"
                debil = True  # el patrón es una palabra del nombre del grupo (p. ej. "verano")
    if debil or any(len(w) >= 3 and _contiene(titular_norm, w)
                    for w in _distintivas(palabras_nombre, config)):
        return "debil"
    return None


def _etapa_distinta(proyecto: Registro, fila: FilaRegistro) -> bool:
    return ETAPA_DEL_MAPA.get(normalizar(proyecto.estado)) != fila.estado


def _mes_valido(mes: str) -> bool:
    return bool(_MES.fullmatch(mes))


def _fecha_valida(texto: str) -> bool:
    try:
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto, re.ASCII)
                    ) and date.fromisoformat(texto).isoformat() == texto
    except ValueError:
        return False


def _con_control(texto: str) -> bool:
    return any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in texto)


def _url_fuente(config: dict, mes: str) -> str:
    """URL del reporte del Ministerio de `mes` ("AAAA-MM"); "" si no hay plantilla o el mes no
    tiene ese formato."""
    plantilla = config.get("plantilla_url_reporte", "")
    m = _MES.fullmatch(mes)
    if not plantilla or not m:
        return ""
    return plantilla.format(mes_nombre=MESES[int(m[2]) - 1], anio=m[1])


def mes_de_url(config: dict, url: str) -> str | None:
    """"AAAA-MM" del reporte del Ministerio que `url` nombra según `config["plantilla_url_reporte"]`
    (lo inverso de `_url_fuente`), o None si la URL no es de un reporte."""
    plantilla = config.get("plantilla_url_reporte", "")
    if not plantilla:
        return None
    patron = (re.escape(plantilla).replace(re.escape("{mes_nombre}"), "(?P<mes>[a-z]+)")
              .replace(re.escape("{anio}"), r"(?P<anio>\d{4})"))
    m = re.fullmatch(patron, url, re.ASCII)
    if not m or m["mes"] not in MESES:
        return None
    return f"{m['anio']}-{MESES.index(m['mes']) + 1:02d}"


def _region_canonica(texto: str) -> str:
    """Región como la escribe el mapa ("Gral. Bdo O'higgins") o ya canónica ("O'Higgins"), sin
    importar tildes ni mayúsculas; ValueError si no es una región conocida."""
    try:
        return normalizar_region(texto)
    except ValueError:
        for clave, canonica in REGIONES.items():
            if normalizar(texto) in (normalizar(clave), normalizar(canonica)):
                return canonica
        raise


# --- regla de cruce ----------------------------------------------------------------------------

def _filas_del_nombre(nombre: str, registro: list[FilaRegistro], config: dict,
                      mwh: float | None, region: str | None) -> list[FilaRegistro]:
    if not registro:
        return []
    ultimo = max(f.mes for f in registro)
    buscado = nombre_nucleo(nombre, config)
    filas = [f for f in registro if f.mes == ultimo and (
        _coincide(buscado, nombre_nucleo(f.nombre, config), config)
        or (f.nombre_anterior
            and _coincide(buscado, nombre_nucleo(f.nombre_anterior, config), config)))]
    if region is not None:
        canonica = _region_canonica(region)
        filas = [f for f in filas if f.region == canonica]
    if mwh is not None:
        filas = [f for f in filas if _cerca(mwh, f.mwh, tolerancia_cifras(config))]
    return filas


def _buscar(nombre: str, registro: list[FilaRegistro], proyectos: list[Registro],
            grupos: dict[str, tuple[str, ...]], config: dict, mwh: float | None = None,
            region: str | None = None):
    """(fila, proyecto, anclas, fuerza, estado_distinto) o el motivo de rechazo."""
    tol = tolerancia_cifras(config)
    filas = _filas_del_nombre(nombre, registro, config, mwh, region)
    if not filas:
        return "sin_registro"
    if len(filas) > 1:
        return "registro_ambiguo"
    fila = filas[0]
    nucleo = nombre_nucleo(fila.nombre, config)
    candidatos = []
    for p in proyectos:
        if p.retirado or p.region != fila.region:
            continue
        a1 = nombre_nucleo(p.nombre, config) == nucleo
        a3 = ""
        if _cerca(p.mwh, fila.mwh, tol):
            a3 = "mwh"
        elif p.mwh and _cerca(p.mwh * 1000, fila.mwh, tol):
            a3 = "mwh_unidad"
        if not (a1 or a3) or _ordinal_en_conflicto(nombre_nucleo(p.nombre, config), nucleo, config):
            continue
        candidatos.append((p, a1, a3))
    con_a1 = [c for c in candidatos if c[1]]
    if con_a1:  # un candidato con nombre igual gana a los que solo coinciden por cifra
        candidatos = con_a1
    if not candidatos:
        return "sin_candidato"
    if len(candidatos) > 1:
        return "candidatos_multiples"
    p, a1, a3 = candidatos[0]
    grupo = _ancla_grupo(p.titular_norm, fila.grupo, grupos, config)
    if not (a1 or (a3 and grupo)):
        return "anclas_insuficientes"
    anclas = (("nombre",) if a1 else ()) + ("region",) + ((a3,) if a3 else ()) \
        + (("grupo",) if grupo else ())
    fuerza = "fuerte" if a1 or grupo == "fuerte" else "debil"
    return fila, p, anclas, fuerza, _etapa_distinta(p, fila)


def evaluar(nombre: str, registro: list[FilaRegistro], proyectos: list[Registro],
            grupos: dict[str, tuple[str, ...]], config: dict, hoy: date, *,
            mwh: float | None = None, region: str | None = None) -> "Cruce | str":
    """El cruce del nombre comercial con un proyecto del mapa, o el motivo de rechazo
    (`sin_registro`, `registro_ambiguo`, `sin_candidato`, `candidatos_multiples`,
    `anclas_insuficientes`). `mwh` y `region` son pistas de la fuente que cita el nombre: si se dan,
    la fila del registro debe coincidir con ellas."""
    r = _buscar(nombre, registro, proyectos, grupos, config, mwh, region)
    if isinstance(r, str):
        return r
    fila, p, anclas, fuerza, distinto = r
    return Cruce(id_proyecto=p.id, nombre_comercial=nombre.strip(), nombre_registro=fila.nombre,
                 anclas=anclas, fuerza=fuerza, estado_distinto=distinto, mes_registro=fila.mes,
                 fuente_url=_url_fuente(config, fila.mes), cita=_cita(fila),
                 fecha=hoy.isoformat())


# --- grupos.csv --------------------------------------------------------------------------------

def _leer_grupos(raiz: Path) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """({grupo: patrones} de las líneas válidas, problemas por línea). ValueError si el archivo no
    se puede leer o las columnas no son las esperadas."""
    ruta = Path(raiz) / GRUPOS
    if not ruta.is_file():
        return {}, []
    nombre = GRUPOS.as_posix()
    grupos: dict[str, list[str]] = {}
    problemas: list[str] = []
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            lector = csv.reader(f)
            if next(lector, None) != ["grupo", "titular_contiene"]:
                raise ValueError(f"{nombre}: las columnas deben ser grupo, titular_contiene")
            for n, r in enumerate(lector, start=2):
                if len(r) != 2 or not r[0].strip() or not normalizar(r[1]):
                    problemas.append(f"{nombre}, línea {n}: grupo y titular_contiene son "
                                     "obligatorios")
                    continue
                grupos.setdefault(r[0].strip(), []).append(r[1])
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{nombre}: no se pudo leer ({e})") from None
    return {g: tuple(p) for g, p in grupos.items()}, problemas


def cargar_grupos(raiz: Path) -> dict[str, tuple[str, ...]]:
    """`datos/grupos.csv` (`grupo,titular_contiene`) -> {grupo: patrones}. {} si no existe;
    ValueError con un mensaje por línea si está dañado."""
    grupos, problemas = _leer_grupos(raiz)
    if problemas:
        raise ValueError("; ".join(problemas))
    return grupos


def errores_grupos(raiz: Path) -> list[str]:
    """Problemas de `datos/grupos.csv` para `validar` (uno por línea)."""
    try:
        return _leer_grupos(raiz)[1]
    except ValueError as e:
        return [str(e)]


# --- cruces.csv --------------------------------------------------------------------------------

def _clave(c: Cruce) -> tuple[str, str]:
    return c.id_proyecto, normalizar(c.nombre_comercial)


def _leer(raiz: Path) -> tuple[list[Cruce], list[tuple[int, Cruce]], list[str]]:
    """(cruces válidos, (línea, cruce) de cada uno, problemas por fila). ValueError si el archivo
    no se puede leer o las columnas no son las esperadas."""
    ruta = Path(raiz) / CSV
    if not ruta.is_file():
        return [], [], []
    nombre = CSV.as_posix()
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            lector = csv.reader(f)
            cabecera = next(lector, None)
            if cabecera is None or tuple(cabecera) != COLUMNAS:
                raise ValueError(f"{nombre}: las columnas deben ser {', '.join(COLUMNAS)}")
            lineas, problemas = [], []
            for n, r in enumerate(lector, start=2):
                if len(r) != len(COLUMNAS):
                    problemas.append(f"{nombre}, línea {n}: debe tener {len(COLUMNAS)} columnas")
                    continue
                d = dict(zip(COLUMNAS, r))
                if d["fuerza"] not in FUERZAS:
                    problemas.append(f"{nombre}, línea {n}: fuerza {d['fuerza']!r} inválida "
                                     f"(válidas: {', '.join(FUERZAS)})")
                    continue
                if d["estado_distinto"] not in ("0", "1"):
                    problemas.append(f"{nombre}, línea {n}: estado_distinto debe ser 0 o 1")
                    continue
                if not d["id_proyecto"] or not d["nombre_comercial"]:
                    problemas.append(f"{nombre}, línea {n}: faltan id_proyecto o nombre_comercial")
                    continue
                if _con_control(d["nombre_comercial"]) or _con_control(d["id_proyecto"]):
                    problemas.append(f"{nombre}, línea {n}: nombre_comercial e id_proyecto no "
                                     "pueden traer saltos de línea ni caracteres de control")
                    continue
                if not _mes_valido(d["mes_registro"]):
                    problemas.append(f"{nombre}, línea {n}: mes_registro {d['mes_registro']!r} "
                                     "debe ser AAAA-MM (mes 01 a 12)")
                    continue
                if not _fecha_valida(d["fecha"]):
                    problemas.append(f"{nombre}, línea {n}: fecha {d['fecha']!r} debe ser una "
                                     "fecha AAAA-MM-DD válida")
                    continue
                anclas = tuple(a for a in d["anclas"].split(SEPARADOR_ANCLAS) if a)
                lineas.append((n, Cruce(**{**d, "anclas": anclas,
                                           "estado_distinto": d["estado_distinto"] == "1"})))
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{nombre}: no se pudo leer ({e})") from None
    return [c for _, c in lineas], lineas, problemas


def cargar(raiz: Path) -> list[Cruce]:
    """Cruces de `datos/cruces.csv` ([] si no existe); ValueError si está dañado."""
    cruces, _, problemas = _leer(raiz)
    if problemas:
        raise ValueError("; ".join(problemas))
    return cruces


def _texto_csv(cruces: list[Cruce]) -> str:
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(COLUMNAS)
    for c in cruces:
        w.writerow([c.id_proyecto, c.nombre_comercial, c.nombre_registro,
                    SEPARADOR_ANCLAS.join(c.anclas), c.fuerza, "1" if c.estado_distinto else "0",
                    c.mes_registro, c.fuente_url, c.cita, c.fecha])
    return salida.getvalue()


def guardar(raiz: Path, cruce: Cruce) -> None:
    """Agrega el cruce a `datos/cruces.csv`; si el par (id, nombre comercial) ya está, lo
    reemplaza en su lugar. Escritura atómica (temporal en la misma carpeta y `os.replace`)."""
    existentes = cargar(raiz)
    clave = _clave(cruce)
    if any(_clave(c) == clave for c in existentes):
        nuevos = [cruce if _clave(c) == clave else c for c in existentes]
    else:
        nuevos = existentes + [cruce]
    destino = Path(raiz) / CSV
    contenido = _texto_csv(nuevos).encode("utf-8")
    if destino.is_file() and destino.read_bytes() == contenido:
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=PREFIJO_TMP, dir=destino.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(contenido)
        os.replace(tmp, destino)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def errores(raiz: Path) -> list[str]:
    """Problemas de `datos/cruces.csv` para `validar`: columnas, fuerza inválida, id que no existe
    en el estado de proyectos y un mismo nombre comercial en más de un proyecto."""
    try:
        _, lineas, problemas = _leer(raiz)
    except ValueError as e:
        return [str(e)]
    nombre = CSV.as_posix()
    ids = {r.id for r in leer_estado(Path(raiz) / "estado")}
    for n, c in lineas:
        if c.id_proyecto not in ids:
            problemas.append(f"{nombre}, línea {n}: el id {c.id_proyecto} no existe en el "
                             "estado de proyectos")
    por_nombre: dict[str, set[str]] = {}
    for _, c in lineas:
        por_nombre.setdefault(normalizar(c.nombre_comercial), set()).add(c.id_proyecto)
    for _, c in lineas:
        destinos = por_nombre.pop(normalizar(c.nombre_comercial), None)
        if destinos and len(destinos) > 1:
            problemas.append(f"{nombre}: el nombre comercial {c.nombre_comercial!r} está en más "
                             f"de un proyecto ({', '.join(sorted(destinos))})")
    problemas += _incoherencias(Path(raiz), lineas)
    return problemas + errores_grupos(raiz)


def _incoherencias(raiz: Path, lineas: list[tuple[int, Cruce]]) -> list[str]:
    """Cruces de `datos/cruces.csv` que no son lo que `cruzar-nombres` habría guardado: lo que no
    puede derivar solo cuando cambia el mapa. La `fuente_url` debe ser la del reporte de
    `mes_registro`; con `nombre` en las anclas la `fuerza` debe ser "fuerte"; y, si el registro de
    ese mes está presente, el `nombre_registro` y la `cita` deben ser una línea de ese mes. Un cruce
    editado a mano no pasa. Lo que sí deriva (anclas o fuerza que difieren de re-evaluar contra el
    mapa de hoy, un cruce que ya no cruza) no es un error: sale en el PR (`con_deriva`,
    `ya_no_se_sostienen`). Si falta la config o el registro, solo se revisa lo que se puede (esos
    archivos los informan sus propios errores)."""
    try:
        config = leer_config(raiz / "config" / "pais.json")
    except (OSError, ValueError, KeyError):
        return []
    if not isinstance(config, dict):
        return []
    try:
        filas = _registro.cargar(raiz)
    except (OSError, ValueError, KeyError):
        filas = []
    por_mes: dict[str, list[FilaRegistro]] = {}
    for f in filas:
        por_mes.setdefault(f.mes, []).append(f)
    nombre = CSV.as_posix()
    problemas = []
    for n, c in lineas:
        donde = f"{nombre}, línea {n} ({c.id_proyecto}, {c.nombre_comercial!r})"
        url = _url_fuente(config, c.mes_registro)
        if c.fuente_url != url:
            problemas.append(f"{donde}: fuente_url debe ser la del reporte de {c.mes_registro} "
                             f"({url or 'falta plantilla_url_reporte en config/pais.json'})")
        if "nombre" in c.anclas and c.fuerza != "fuerte":
            problemas.append(f"{donde}: con el ancla nombre la fuerza debe ser fuerte (dice "
                             f"{c.fuerza})")
        del_mes = por_mes.get(c.mes_registro)
        if not del_mes:
            continue
        mismas = [f for f in del_mes if f.nombre == c.nombre_registro]
        if not mismas:
            problemas.append(f"{donde}: nombre_registro {c.nombre_registro!r} no está en el "
                             f"reporte de {c.mes_registro} (datos/registro_ministerio.csv)")
        elif not any(misma_cita(_cita(f), c.cita) for f in mismas):
            problemas.append(f"{donde}: la cita no es la línea del registro de {c.mes_registro} "
                             "(datos/registro_ministerio.csv)")
    return problemas


def _reevaluar(c: Cruce, registro: list[FilaRegistro], ultimo: str, proyectos: list[Registro],
               grupos: dict[str, tuple[str, ...]], config: dict):
    """Resultado de `_buscar` (tupla o motivo) del nombre comercial de `c` contra el mapa de hoy.

    Al guardarlo, un cruce pudo desambiguar un nombre con la región o el MWh de la fuente
    (`registro_ambiguo` sin pista). Para no dar falsas alarmas se vuelve a evaluar solo con las
    filas del último mes del registro que se llaman como el `nombre_registro` guardado y están en
    la región de su `cita`; si el registro cambió de nombre, de región o perdió la fila, no cruza."""
    region = c.cita.split(" | ")[2] if c.cita.count(" | ") == 4 else None
    filas = [f for f in registro if f.mes == ultimo and f.nombre == c.nombre_registro
             and (region is None or f.region == region)]
    return _buscar(c.nombre_comercial, filas, proyectos, grupos, config)


def _hoy(raiz: Path, registro: list[FilaRegistro], proyectos: list[Registro],
         grupos: dict[str, tuple[str, ...]], config: dict) -> list[tuple[Cruce, "tuple | str"]]:
    ultimo = max((f.mes for f in registro), default="")
    return [(c, _reevaluar(c, registro, ultimo, proyectos, grupos, config)) for c in cargar(raiz)]


def ya_no_se_sostienen(raiz: Path, registro: list[FilaRegistro], proyectos: list[Registro],
                       grupos: dict[str, tuple[str, ...]], config: dict) -> list[Cruce]:
    """Cruces guardados que, evaluados otra vez con el registro y el mapa de ahora, ya no llevan a
    su proyecto (no cruzan, o cruzan con otro id; ver `_reevaluar`). No cambia ni borra nada."""
    return [c for c, r in _hoy(raiz, registro, proyectos, grupos, config)
            if isinstance(r, str) or r[1].id != c.id_proyecto]


def con_deriva(raiz: Path, registro: list[FilaRegistro], proyectos: list[Registro],
               grupos: dict[str, tuple[str, ...]], config: dict) -> list[tuple[Cruce, str]]:
    """(cruce, motivo) de los cruces guardados que hoy siguen llevando al mismo proyecto pero con
    otra fuerza (guardado "fuerte", hoy "debil") u otras anclas: lo normal cuando el mapa cambia
    (el MWh del mapa se mueve o ACERA corrige un error de unidad). Solo informa: va al PR."""
    salida = []
    for c, r in _hoy(raiz, registro, proyectos, grupos, config):
        if isinstance(r, str) or r[1].id != c.id_proyecto:
            continue
        motivos = []
        if c.fuerza == "fuerte" and r[3] != "fuerte":
            motivos.append(f"la fuerza guardada es fuerte y hoy es {r[3]}")
        if tuple(c.anclas) != tuple(r[2]):
            motivos.append(f"el mapa cambió: anclas guardadas {', '.join(c.anclas)}, hoy "
                           f"{', '.join(r[2])}")
        if motivos:
            salida.append((c, "; ".join(motivos)))
    return salida


def vigentes(raiz: Path, registro: list[FilaRegistro], proyectos: list[Registro],
             grupos: dict[str, tuple[str, ...]], config: dict) -> list[Cruce]:
    """Los cruces de `datos/cruces.csv` que hoy re-evalúan al mismo proyecto, con la `fuerza` y las
    `anclas` de HOY (no las guardadas). Es lo único que usan los consumidores: un cruce "fuerte"
    viejo o editado a mano que hoy es débil, o que ya no cruza, no suma nada. Evalúa una sola vez
    por cruce; llámalo una vez por corrida, no por fila ni por fragmento."""
    return [replace(c, fuerza=r[3], anclas=r[2]) for c, r in _hoy(
        raiz, registro, proyectos, grupos, config)
        if not isinstance(r, str) and r[1].id == c.id_proyecto]


def vigentes_de(raiz: Path) -> list[Cruce]:
    """`vigentes` con todo leído de `raiz` (config, registro, estado, grupos y cruces). Sin
    `datos/cruces.csv`, sin registro o sin proyectos no hay cruces vigentes ([]); un archivo dañado
    levanta ValueError (lo informan sus propios errores)."""
    raiz = Path(raiz)
    if not cargar(raiz):
        return []
    try:
        config = leer_config(raiz / "config" / "pais.json")
    except (OSError, ValueError, KeyError):
        config = {}
    if not isinstance(config, dict):
        config = {}
    return vigentes(raiz, _registro.cargar(raiz), leer_estado(raiz / "estado"),
                    cargar_grupos(raiz), config)


# --- comando -----------------------------------------------------------------------------------

def ejecutar(raiz: Path, nombre: str, mwh: float | None, region: str | None, hoy: date,
             salida: TextIO, err: TextIO) -> int:
    """`cruzar-nombres`: guarda e imprime el cruce, o imprime `no cruza: <motivo>` (ambos 0).
    2 si faltan datos (registro, estado, config) o son inválidos."""
    raiz = Path(raiz)
    if not nombre.strip() or _con_control(nombre):
        print("ACERA: --nombre no puede estar vacío ni traer saltos de línea o caracteres de "
              "control.", file=err)
        return 2
    try:
        config = leer_config(raiz / "config" / "pais.json")
        filas = _registro.cargar(raiz)
        proyectos = leer_estado(raiz / "estado")
        grupos = cargar_grupos(raiz)
        if region is not None:
            _region_canonica(region)
    except (OSError, ValueError, KeyError) as e:
        print(f"ACERA: {e}", file=err)
        return 2
    if not filas:
        print(f"ACERA: falta {_registro.CSV.as_posix()} (sube el reporte a entrada/ministerio/ "
              "y corre `procesar`).", file=err)
        return 2
    if not proyectos:
        print("ACERA: falta estado/proyectos.csv (no hay proyectos del mapa).", file=err)
        return 2
    try:
        cruce = evaluar(nombre, filas, proyectos, grupos, config, hoy, mwh=mwh, region=region)
        if isinstance(cruce, Cruce):
            guardar(raiz, cruce)
    except (OSError, ValueError, KeyError) as e:
        print(f"ACERA: {e}", file=err)
        return 2
    if isinstance(cruce, str):
        print(f"no cruza: {cruce}", file=salida)
        return 0
    print(f"cruce guardado: {cruce.id_proyecto} <- {cruce.nombre_comercial!r} "
          f"({cruce.nombre_registro}) fuerza={cruce.fuerza} "
          f"anclas={SEPARADOR_ANCLAS.join(cruce.anclas)} "
          f"estado_distinto={'si' if cruce.estado_distinto else 'no'}", file=salida)
    print(f"  fuente: {cruce.fuente_url}", file=salida)
    print(f"  cita: {cruce.cita}", file=salida)
    return 0

