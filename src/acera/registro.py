"""Registro del Ministerio: filas BESS del reporte mensual de proyectos, en `datos/registro_ministerio.csv`.

La persona dueña sube el PDF del reporte a `entrada/ministerio/` (el nombre trae el mes y el año,
p. ej. `reporte_de_proyectos_-_octubre_2026.pdf`). Se convierte con `pdftotext -layout`
(`boletin._pdf_a_texto`) y se leen solo las tablas "Sistemas de almacenamiento en operación /
pruebas / construcción", y en ellas solo las filas cuya tecnología dice "BESS".

Una fila entra solo si se puede leer completa (nombre, titular, región, comuna, MWh y, si la tabla
la tiene, MW). Las que no, se cuentan y se avisan; nunca se adivinan. Los nombres y titulares
partidos en 2 o 3 líneas (con el número de fila en medio) se unen; "(Ex-…)" separa el nombre actual
del anterior. Los números usan el punto como separador de miles ("1.360").

El registro acumula los meses: el mes de un PDF reemplaza al mismo mes del CSV y los demás se
conservan. `errores` hace fallar `validar` si el PDF no trae filas BESS o trae un 30 % menos que el
mes anterior (el formato cambió y hay que revisar el lector).
"""
import csv
import io
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass, fields
from pathlib import Path

from acera import boletin
from acera.normalizar import REGIONES, normalizar_region
from acera.render import leer_config

CARPETA = Path("entrada") / "ministerio"
CSV = Path("datos") / "registro_ministerio.csv"
PREFIJO_TMP = ".tmp-"
CLAVE_URL = "plantilla_url_reporte"
ESTADOS = ("operacion", "pruebas", "construccion")
CAIDA_MAXIMA_PCT = 30  # un mes con más de 30 % menos filas que el anterior hace fallar `validar`
TOLERANCIA = 2  # columnas de desfase aceptadas entre el encabezado y las filas del layout
MAX_LINEAS_ENCABEZADO = 8


@dataclass(frozen=True)
class FilaRegistro:
    mes: str  # AAAA-MM del reporte
    nombre: str
    nombre_anterior: str  # lo que dice "(Ex-…)"; vacío si no hay
    grupo: str  # el titular tal como lo escribe el reporte
    region: str  # canónica (`normalizar_region`)
    comuna: str
    mw: float | None  # None si el encabezado de la tabla no trae la columna de MW
    mwh: float
    estado: str  # operacion | pruebas | construccion
    fecha_prevista: str  # fecha estimada de interconexión (solo construcción); si no, ""


COLUMNAS = tuple(f.name for f in fields(FilaRegistro))

_TABLA = re.compile(r"^\s*Tabla\s+\d+\.\s*(?P<titulo>.*)$")
_ESTADO_TABLA = re.compile(
    r"^sistemas de almacenamiento en (operaci[oó]n|pruebas|construcci[oó]n)\b", re.I)
_ESTADOS_DEL_TITULO = {"operacion": "operacion", "operación": "operacion", "pruebas": "pruebas",
                       "construccion": "construccion", "construcción": "construccion"}
# Fila de datos: `... <sistema> <tecnología> <cifras...>` (la tecnología lleva solo palabras sueltas
# separadas por un espacio; las cifras empiezan con un dígito).
_PRINCIPAL = re.compile(
    r"^(?P<cabeza>.*?\S)\s{2,}(?P<sistema>[^\W\d_]+)\s+"
    r"(?P<tec>[^\W\d]\S*(?:\s[^\W\d]\S*)*)\s+(?P<cifras>\d\S*(?:\s+\S+)*)\s*$")
_SEGMENTO = re.compile(r"\S+(?: \S+)*")  # texto con espacios simples; 2 o más espacios separan
_NUMERO_FILA = re.compile(r"\d{1,3}")
_EX = re.compile(r"^(?P<nombre>.*?)\s*\(\s*ex[\s-]+(?P<anterior>.+?)\s*\)\s*$", re.I)
_FIN_DE_TABLA = ("Total", "Nota", "Fuente")
_MILES = re.compile(r"\d{1,3}(?:\.\d{3})+")
_REGIONES_DEL_REPORTE = {**{v: v for v in REGIONES.values()}, **REGIONES}
_REGION_RE = re.compile(
    r"(?<!\S)(?:" + "|".join(re.escape(r) for r in sorted(_REGIONES_DEL_REPORTE, key=len,
                                                           reverse=True)) + r")(?!\S)")
_MES_ARCHIVO = re.compile(r"[^\W_]+")
_MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
          "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11,
          "diciembre": 12}


def _numero(texto: str) -> float | None:
    """Número del reporte: enteros con punto de miles ("1.360"), con coma decimal ("9,5") o
    sin separadores; cualquier otra cosa ("s/i", "9.5", "757*") no se lee."""
    t = texto.strip()
    if _MILES.fullmatch(t):
        return float(t.replace(".", ""))
    if re.fullmatch(r"\d+", t):
        return float(t)
    if re.fullmatch(r"\d+,\d+", t):
        return float(t.replace(",", "."))
    return None


def _region(texto: str) -> str | None:
    if texto not in _REGIONES_DEL_REPORTE:
        return None
    try:
        return normalizar_region(texto)
    except ValueError:  # el reporte ya trae la forma canónica ("O'Higgins")
        return _REGIONES_DEL_REPORTE[texto]


# --- lector ------------------------------------------------------------------------------------

@dataclass
class _Encabezado:
    c_nombre: int
    c_titular: int
    c_region: int
    columnas: tuple[str, ...]  # orden de las cifras: subconjunto de inversion, mw, mwh, fecha


def _leer_encabezado(lineas: list[str]) -> _Encabezado | None:
    """Columnas del encabezado de una tabla; None si falta Nombre/Titular/Región o los MWh."""
    texto = "\n".join(lineas)
    if "MWh" not in texto:
        return None
    base = next((l for l in lineas if "Nombre" in l and "Titular" in l and "Región" in l), None)
    if base is None:
        return None
    posiciones: dict[str, int] = {}
    for clave, palabra in (("inversion", "Inversión"), ("mw", "Capacidad"), ("mwh", "Energía"),
                           ("fecha", "Fecha")):
        halladas = [l.index(palabra) for l in lineas if palabra in l]
        if halladas:
            posiciones[clave] = min(halladas)
    if "mwh" not in posiciones:
        return None
    columnas = tuple(sorted(posiciones, key=posiciones.get))
    return _Encabezado(base.index("Nombre"), base.index("Titular"), base.index("Región"), columnas)


def _segmentos(linea: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group()) for m in _SEGMENTO.finditer(linea)]


def _clasificar(linea: str, enc: _Encabezado) -> tuple[list[int], list[str], list[str]] | None:
    """(números de fila, partes de nombre, partes de titular) de una línea sin datos; None si algo
    cae fuera de las columnas (no se adivina)."""
    numeros: list[int] = []
    nombre: list[str] = []
    titular: list[str] = []
    for ini, fin, texto in _segmentos(linea):
        if fin <= enc.c_nombre and _NUMERO_FILA.fullmatch(texto):
            numeros.append(int(texto))
        elif ini < enc.c_titular - TOLERANCIA:
            if fin > enc.c_titular + TOLERANCIA:  # el nombre invade la columna del titular
                return None
            nombre.append(texto)
        elif ini < enc.c_region - TOLERANCIA:
            titular.append(texto)
        else:
            return None
    return numeros, nombre, titular


def _separar_ex(nombre: str) -> tuple[str, str]:
    m = _EX.match(nombre)
    if m and m.group("nombre"):
        return m.group("nombre"), m.group("anterior")
    return nombre, ""


def _partir_principal(m: re.Match, enc: _Encabezado) -> tuple[str, str, str] | None:
    """(texto antes de la región, región canónica, comuna) de una línea principal; None si la
    región no se reconoce o no hay una sola lectura posible."""
    cabeza = m.group("cabeza")
    candidatas = []
    for r in _REGION_RE.finditer(cabeza):
        comuna = cabeza[r.end():].strip()
        if comuna and not re.search(r"\s{2,}", comuna):  # la comuna es un solo bloque de texto
            candidatas.append((abs(r.start() - enc.c_region), r.start(), r.group(), comuna))
    candidatas.sort()
    if not candidatas or (len(candidatas) > 1 and candidatas[0][0] == candidatas[1][0]):
        return None
    _, inicio, region_texto, comuna = candidatas[0]
    region = _region(region_texto)
    return None if region is None else (cabeza[:inicio], region, comuna)


def _fila_principal(m: re.Match, enc: _Encabezado, previas: list[tuple], mes: str,
                    estado: str) -> FilaRegistro | None:
    """La fila de una línea principal, con las líneas sueltas que la preceden; None si no se
    puede leer completa."""
    partes = _partir_principal(m, enc)
    if partes is None:
        return None
    antes, region, comuna = partes
    clasificado = _clasificar(antes, enc)
    if clasificado is None:
        return None
    _, nombre, titular = clasificado
    for _, n, t in previas:
        nombre = n + nombre
        titular = t + titular
    cifras = m.group("cifras").split()
    if len(cifras) != len(enc.columnas):
        return None
    valores = dict(zip(enc.columnas, cifras))
    mwh = _numero(valores["mwh"])
    mw = _numero(valores["mw"]) if "mw" in valores else None
    if mwh is None or ("mw" in valores and mw is None):
        return None
    if not nombre or not titular:
        return None
    actual, anterior = _separar_ex(" ".join(nombre))
    return FilaRegistro(mes, actual, anterior, " ".join(titular), region, comuna, mw, mwh, estado,
                        valores.get("fecha", ""))


def _celda_bess_ilegible(linea: str, enc: "_Encabezado | None") -> bool:
    """La línea trae la tecnología BESS (a la derecha de la región, o tras sistema y 2+ espacios si
    no hay encabezado legible) aunque `_PRINCIPAL` no pudo leerla: es una fila BESS rota."""
    if enc is not None:
        return bool(re.search(r"\bBESS\b", linea[enc.c_region:]))
    return bool(re.search(r"\s{2,}[^\W\d_]+\s+BESS\b", linea))


def _numero_propio(linea: str, enc: _Encabezado) -> bool:
    """La línea empieza con su número de fila (antes de la columna Nombre)."""
    primero = next(iter(_segmentos(linea)), None)
    return bool(primero and primero[1] <= enc.c_nombre and _NUMERO_FILA.fullmatch(primero[2]))


def _leer_tabla(lineas: list[str], estado: str, mes: str) -> tuple[list[FilaRegistro], int]:
    """Filas BESS de una tabla ya recortada (sin la línea "Tabla N.") y las que no se leyeron."""
    cabecera: list[str] = []
    i = 0
    while i < len(lineas) and len(cabecera) < MAX_LINEAS_ENCABEZADO:
        linea = lineas[i]
        if cabecera and re.match(r"\s*\d{1,3}(\s|$)", linea):
            break
        cabecera.append(linea)
        i += 1
        if "MWh" in linea:
            break
    enc = _leer_encabezado(cabecera)
    cuerpo = lineas[i:] if enc else lineas
    filas: list[FilaRegistro] = []
    malas = 0
    previas: list[tuple] = []  # (números, nombre, titular) de las líneas sueltas sin cerrar
    sin_leer = False  # alguna línea suelta cayó fuera de las columnas

    def descartar_sueltas() -> int:
        n = sum(len(nums) for nums, _, _ in previas)
        resultado = max(n, 1) if (previas or sin_leer) else 0
        previas.clear()
        return resultado

    for linea in cuerpo:
        if not linea.strip():
            continue
        if linea.strip().startswith(_FIN_DE_TABLA):
            malas += descartar_sueltas()
            sin_leer = False
            continue
        m = _PRINCIPAL.match(linea)
        if m is None:
            if _celda_bess_ilegible(linea, enc):
                # fila BESS con las cifras rotas ("s/i", ausentes): se cuenta ya, sin esperar a la
                # fila siguiente (que, si no es BESS, borraría las líneas sueltas)
                sueltas = sum(len(nums) for nums, _, _ in previas)
                propio = enc is not None and _numero_propio(linea, enc)
                malas += descartar_sueltas() + 1 if propio else max(sueltas, 1)
                previas.clear()
                sin_leer = False
                continue
            if enc is None:
                continue
            clasificado = _clasificar(linea, enc)
            if clasificado is None:
                sin_leer = True
            else:
                previas.append(clasificado)
            continue
        if not re.search(r"\bBESS\b", m.group("tec"), re.I):
            previas.clear()
            sin_leer = False
            continue
        if enc is None:
            malas += 1
            previas.clear()
            continue
        partes = _partir_principal(m, enc)
        propio = _clasificar(partes[0], enc) if partes else None
        numero_propio = bool(propio and propio[0])
        sueltas = sum(len(nums) for nums, _, _ in previas)
        if (previas or sin_leer) and numero_propio:
            malas += descartar_sueltas()  # lo suelto era otra fila que no se pudo leer
            sin_leer = False
        elif sin_leer or (not numero_propio and sueltas != 1):
            malas += max(sueltas, 1)
            previas.clear()
            sin_leer = False
            continue
        fila = _fila_principal(m, enc, previas, mes, estado)
        previas.clear()
        sin_leer = False
        if fila is None:
            malas += 1
        else:
            filas.append(fila)
    malas += descartar_sueltas()
    return filas, malas


def leer_reporte(texto: str, mes: str) -> tuple[list[FilaRegistro], int]:
    """(filas BESS leídas, filas BESS que no se pudieron leer) del texto de `pdftotext -layout`.

    Solo las tablas "Sistemas de almacenamiento en operación/pruebas/construcción"; las demás
    (generación, transmisión, aprobados) y las filas que no son BESS se ignoran.
    """
    lineas = texto.replace("\x0c", "").split("\n")
    filas: list[FilaRegistro] = []
    malas = 0
    estado: str | None = None
    tabla: list[str] = []

    def cerrar() -> None:
        nonlocal malas
        if estado is not None:
            f, m = _leer_tabla(tabla, estado, mes)
            filas.extend(f)
            malas += m

    for linea in lineas:
        t = _TABLA.match(linea)
        if t:
            cerrar()
            tabla = []
            e = _ESTADO_TABLA.match(t.group("titulo"))
            estado = _ESTADOS_DEL_TITULO[e.group(1).lower()] if e else None
        else:
            tabla.append(linea)
    cerrar()
    return filas, malas


def mes_del_archivo(nombre: str) -> str:
    """"reporte_de_proyectos_-_octubre_2026.pdf" -> "2026-10"; ValueError si no trae un solo mes
    (nombre completo, en español) y un solo año de cuatro cifras."""
    palabras = [p.lower() for p in _MES_ARCHIVO.findall(Path(nombre).stem)]
    meses = {_MESES[p] for p in palabras if p in _MESES}
    anios = {p for p in palabras if re.fullmatch(r"(?:19|20)\d\d", p)}
    if len(meses) != 1 or len(anios) != 1:
        raise ValueError(f"{nombre}: no se entiende el mes y el año del nombre del archivo")
    return f"{anios.pop()}-{meses.pop():02d}"


# --- registro en disco -------------------------------------------------------------------------

def _num_csv(valor: float | None) -> str:
    if valor is None:
        return ""
    return str(int(valor)) if float(valor).is_integer() else repr(float(valor))


def _texto_csv(filas: list[FilaRegistro]) -> str:
    salida = io.StringIO()
    w = csv.writer(salida, lineterminator="\n")
    w.writerow(COLUMNAS)
    for f in filas:
        w.writerow([f.mes, f.nombre, f.nombre_anterior, f.grupo, f.region, f.comuna,
                    _num_csv(f.mw), _num_csv(f.mwh), f.estado, f.fecha_prevista])
    return salida.getvalue()


def _guardar(raiz: Path, filas: list[FilaRegistro]) -> None:
    """Escritura atómica (temporal en la misma carpeta y `os.replace`), como `fuentes.guardar`."""
    destino = Path(raiz) / CSV
    contenido = _texto_csv(filas).encode("utf-8")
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


def cargar(raiz: Path) -> list[FilaRegistro]:
    """Filas de `datos/registro_ministerio.csv` ([] si no existe); ValueError si está dañado."""
    ruta = Path(raiz) / CSV
    if not ruta.is_file():
        return []
    nombre = CSV.as_posix()
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            lector = csv.reader(f)
            cabecera = next(lector, None)
            if cabecera is None or tuple(cabecera) != COLUMNAS:
                raise ValueError(f"{nombre}: las columnas deben ser {', '.join(COLUMNAS)}")
            filas = []
            for n, r in enumerate(lector, start=2):
                if len(r) != len(COLUMNAS):
                    raise ValueError(f"{nombre}, línea {n}: debe tener {len(COLUMNAS)} columnas")
                d = dict(zip(COLUMNAS, r))
                try:
                    mwh = float(d["mwh"])
                    mw = float(d["mw"]) if d["mw"] else None
                except ValueError:
                    raise ValueError(f"{nombre}, línea {n}: mw y mwh deben ser números") from None
                if not re.fullmatch(r"\d{4}-\d{2}", d["mes"]) or d["estado"] not in ESTADOS:
                    raise ValueError(f"{nombre}, línea {n}: mes (AAAA-MM) o estado "
                                     f"({'/'.join(ESTADOS)}) inválido")
                if not d["nombre"]:
                    raise ValueError(f"{nombre}, línea {n}: falta el nombre")
                filas.append(FilaRegistro(**{**d, "mw": mw, "mwh": mwh}))
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{nombre}: no se pudo leer ({e})") from None
    return filas


def _pdfs(raiz: Path) -> tuple[dict[str, Path], list[str]]:
    """(mes -> PDF más reciente por nombre de archivo, nombres de PDF sin mes entendible)."""
    carpeta = Path(raiz) / CARPETA
    por_mes: dict[str, Path] = {}
    sin_mes: list[str] = []
    if not carpeta.is_dir():
        return por_mes, sin_mes
    for pdf in sorted(p for p in carpeta.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"):
        try:
            por_mes[mes_del_archivo(pdf.name)] = pdf
        except ValueError:
            sin_mes.append(pdf.name)
    return por_mes, sin_mes


def _leer_pdf(pdf: Path, mes: str) -> tuple[list[FilaRegistro], int] | None:
    texto = boletin._pdf_a_texto(pdf)
    return None if texto is None else leer_reporte(texto, mes)


def actualizar(raiz: Path) -> tuple[list[FilaRegistro], list[str]]:
    """Pone al día `datos/registro_ministerio.csv` con el PDF más reciente de cada mes de
    `entrada/ministerio/`: el mes se reemplaza, los demás se conservan. Devuelve todas las filas
    y los avisos (PDF ilegible, filas que no se pudieron leer). ValueError si el CSV está dañado."""
    raiz = Path(raiz)
    por_mes, sin_mes = _pdfs(raiz)
    avisos = [f"{CARPETA.as_posix()}/{n}: no se entiende el mes del nombre del archivo (se omite)"
              for n in sin_mes]
    guardadas = cargar(raiz)
    nuevas: dict[str, list[FilaRegistro]] = {}
    for mes, pdf in por_mes.items():
        ref = f"{CARPETA.as_posix()}/{pdf.name}"
        leido = _leer_pdf(pdf, mes)
        if leido is None:
            avisos.append(f"{ref}: no se pudo leer el PDF (¿ilegible o pdftotext no instalado?); "
                          f"se conserva el registro de {mes}")
            continue
        filas, malas = leido
        if malas:
            avisos.append(f"{ref}: {malas} fila{'s' if malas != 1 else ''} BESS no se pudo leer "
                          "completa y no entra al registro")
        if not filas:
            avisos.append(f"{ref}: no trae ninguna fila BESS; se conserva el registro de {mes}")
            continue
        nuevas[mes] = filas
    todas = sorted([f for f in guardadas if f.mes not in nuevas]
                   + [f for filas in nuevas.values() for f in filas], key=lambda f: f.mes)
    if todas:
        _guardar(raiz, todas)
    return todas, avisos


def errores(raiz: Path) -> list[str]:
    """Problemas del reporte para `validar` (lista vacía si no hay carpeta `entrada/ministerio/`)."""
    raiz = Path(raiz)
    if not (raiz / CARPETA).is_dir():
        return []
    carpeta = CARPETA.as_posix()
    por_mes, sin_mes = _pdfs(raiz)
    problemas = [f"{carpeta}/{n}: no se entiende el mes y el año del nombre del archivo "
                 "(ej. reporte_de_proyectos_-_octubre_2026.pdf)" for n in sin_mes]
    if por_mes:
        try:
            config = leer_config(raiz / "config" / "pais.json")
        except (OSError, ValueError):
            config = {}
        if not isinstance(config, dict) or CLAVE_URL not in config:
            problemas.append(f"config/pais.json: falta {CLAVE_URL} (texto con {{mes_nombre}} y "
                             f"{{anio}}): hay PDF en {carpeta}/ y los cruces de nombres arman la "
                             "URL de la fuente con ella")
    try:
        cuentas = Counter(f.mes for f in cargar(raiz))
    except ValueError as e:
        problemas.append(str(e))
        cuentas = Counter()
    for mes in sorted(por_mes):
        pdf = por_mes[mes]
        ref = f"{carpeta}/{pdf.name}"
        leido = _leer_pdf(pdf, mes)
        if leido is None:
            problemas.append(f"{ref}: no se pudo leer el PDF (¿ilegible o pdftotext no instalado?)")
            continue
        n = len(leido[0])
        if n == 0:
            problemas.append(f"{ref}: ninguna fila BESS legible en las tablas de almacenamiento: "
                             "el formato del reporte pudo cambiar, revisa el lector "
                             "(src/acera/registro.py)")
            continue
        anteriores = [m for m in cuentas if m < mes and cuentas[m] > 0]
        if anteriores:
            previo = max(anteriores)
            if n * 100 < cuentas[previo] * (100 - CAIDA_MAXIMA_PCT):
                problemas.append(f"{ref}: trae {n} filas BESS contra {cuentas[previo]} de {previo}"
                                 f" (cae más de {CAIDA_MAXIMA_PCT} %): el formato del reporte pudo"
                                 " cambiar, revisa el lector (src/acera/registro.py)")
        cuentas[mes] = n
    return problemas
