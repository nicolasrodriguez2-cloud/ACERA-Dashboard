"""Matriz eléctrica del boletín mensual de ACERA: peso del BESS (Tabla 1) y potencia instalada (Tabla 3).

El parser (visto contra el PDF real de octubre 2026) trabaja sobre el texto de
`pdftotext -layout`, tolera espacios, acentos y separadores de miles, y devuelve None en vez de
adivinar cuando no encuentra el periodo o la fila BESS.
"""
import csv
import re
import subprocess
import unicodedata
from pathlib import Path

COLUMNAS = ("periodo", "gwh_bess", "pct_electricidad")
MESES = {
    "ene": 1, "enero": 1, "feb": 2, "febrero": 2, "mar": 3, "marzo": 3, "abr": 4, "abril": 4,
    "may": 5, "mayo": 5, "jun": 6, "junio": 6, "jul": 7, "julio": 7, "ago": 8, "agosto": 8,
    "sep": 9, "sept": 9, "set": 9, "septiembre": 9, "setiembre": 9, "oct": 10, "octubre": 10,
    "nov": 11, "noviembre": 11, "dic": 12, "diciembre": 12,
}
# El texto se normaliza antes (sin acentos, espacios finos como " "), así que las expresiones
# trabajan en ASCII y sin distinguir mayúsculas.
_TITULO = re.compile(r"tabla\s*1\s*[:.\-]?\s*generacion\s+de\s+energia\s+electrica\s+sen\s+"
                     r"([a-z]+)\.?[\s\-/]*(?:de\s+)?(\d{4}|\d{2})\b", re.IGNORECASE)
_OTRA_TABLA = re.compile(r"tabla\s*\d+(?!\d)", re.IGNORECASE)
_BESS = re.compile(r"\bBESS\b", re.IGNORECASE)
# El espacio separa columnas: solo el punto agrupa miles ("1.234"); la coma es el decimal.
_NUMERO = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)")
_MILES = re.compile(r"\d{1,3}(?:\.\d{3})+")
MAX_GWH = 50000.0


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[    ]", " ", texto)


def _a_float(token: str) -> float:
    if "," in token:
        return float(token.replace(".", "").replace(",", "."))
    if _MILES.fullmatch(token):
        return float(token.replace(".", ""))
    return float(token)


def _fila_en_seccion(seccion: str) -> tuple[float, float] | None:
    for linea in seccion.splitlines():
        m = _BESS.search(linea)
        if not m or re.search(r"\d", linea[:m.start()]):
            continue
        resto = linea[m.end():]
        numeros = list(_NUMERO.finditer(resto))
        # Dos formatos: solo GWh y %, o el de la Tabla 1 real (GWh, % y tres variaciones con %,
        # que pueden ser negativas). Con otra cantidad de cifras no se identifican las columnas.
        con_pct = [bool(re.match(r"\s*%", resto[n.end():])) for n in numeros]
        if len(numeros) == 5:
            if con_pct[0] or not all(con_pct[1:]) or numeros[0].group().startswith("-") \
                    or numeros[1].group().startswith("-"):
                continue
            numeros = numeros[:2]
        elif len(numeros) != 2 or any(n.group().startswith("-") for n in numeros) or con_pct[0]:
            continue
        gwh, pct = _a_float(numeros[0].group()), _a_float(numeros[1].group())
        if 0 < gwh <= MAX_GWH and 0 < pct <= 100:
            return gwh, pct
    return None


def leer_fila_bess(texto: str) -> tuple[str, float, float] | None:
    """(periodo AAAA-MM, GWh, % de la generación) de la fila BESS de la Tabla 1, o None."""
    texto = _normalizar(texto)
    for titulo in _TITULO.finditer(texto):
        mes = MESES.get(titulo.group(1).lower())
        if mes is None:
            continue
        anio = int(titulo.group(2))
        anio = anio + 2000 if anio < 100 else anio
        siguiente = _OTRA_TABLA.search(texto, titulo.end())
        seccion = texto[titulo.end():siguiente.start() if siguiente else len(texto)]
        fila = _fila_en_seccion(seccion)
        if fila:
            return f"{anio:04d}-{mes:02d}", fila[0], fila[1]
    return None


def _pdf_a_texto(ruta: Path) -> str | None:
    """Texto del PDF con `pdftotext -layout`; None si no se puede leer o pdftotext no existe."""
    try:
        r = subprocess.run(["pdftotext", "-layout", str(ruta), "-"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8", errors="replace")


def _leer_csv(ruta: Path) -> dict[str, tuple[float, float]]:
    filas: dict[str, tuple[float, float]] = {}
    if not Path(ruta).exists():
        return filas
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                filas[(r["periodo"] or "").strip()] = (float(r["gwh_bess"]), float(r["pct_electricidad"]))
            except (KeyError, TypeError, ValueError):
                continue
    filas.pop("", None)
    return filas


def _escribir_csv(ruta: Path, filas: dict[str, tuple[float, float]]) -> None:
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNAS)
        for periodo in sorted(filas):
            w.writerow([periodo, *filas[periodo]])


def actualizar_matriz(dir_boletines: Path, csv_salida: Path) -> list[str]:
    """Agrega a csv_salida los periodos de los PDF de dir_boletines; devuelve avisos.

    Regla de los duplicados: los PDF se leen en orden alfabético por nombre de archivo y, si dos
    dan el mismo periodo, gana el último (`boletin_v2.pdf` gana a `boletin.pdf`); además, un PDF
    que trae un valor distinto del ya guardado en el CSV para su periodo lo reemplaza. En ambos
    casos se avisa (lista de avisos), porque suele ser una corrección del boletín.
    """
    avisos: list[str] = []
    filas = _leer_csv(csv_salida)
    cambios = False
    carpeta = Path(dir_boletines)
    pdfs = sorted(p for p in carpeta.iterdir() if p.suffix.lower() == ".pdf") if carpeta.is_dir() else []
    por_periodo: dict[str, list[tuple[str, float, float]]] = {}
    for pdf in pdfs:
        texto = _pdf_a_texto(pdf)
        if texto is None:
            avisos.append(f"{pdf.name}: no se pudo leer el PDF (¿ilegible o pdftotext no instalado?)")
            continue
        fila = leer_fila_bess(texto)
        if fila is None:
            avisos.append(f"{pdf.name}: no se encontró la fila BESS de la Tabla 1 o el periodo")
            continue
        periodo, gwh, pct = fila
        por_periodo.setdefault(periodo, []).append((pdf.name, gwh, pct))
    for periodo, lecturas in sorted(por_periodo.items()):
        if len(lecturas) > 1:
            nombres = " y ".join(n for n, _, _ in lecturas)
            igual = len({(g, p) for _, g, p in lecturas}) == 1
            avisos.append(f"{nombres} dan el mismo periodo {periodo}"
                          f"{' con el mismo valor' if igual else ' con valores distintos'}: "
                          f"se usa {lecturas[-1][0]} (el último por nombre de archivo)")
        nombre, gwh, pct = lecturas[-1]
        previo = filas.get(periodo)
        if previo is not None and previo != (gwh, pct):
            avisos.append(f"{nombre} trae para {periodo} {gwh:g} GWh y {pct:g} %, distinto de lo "
                          f"guardado ({previo[0]:g} GWh y {previo[1]:g} %): gana el PDF")
        if previo != (gwh, pct):
            filas[periodo] = (gwh, pct)
            cambios = True
    if cambios or not Path(csv_salida).exists():
        _escribir_csv(csv_salida, filas)
    return avisos


def ultimo_valor(csv_entrada: Path) -> dict | None:
    """Fila del periodo más reciente como {"periodo", "gwh_bess", "pct_electricidad"}, o None."""
    filas = _leer_csv(csv_entrada)
    if not filas:
        return None
    periodo = max(filas)
    gwh, pct = filas[periodo]
    return {"periodo": periodo, "gwh_bess": gwh, "pct_electricidad": pct}


# --- Potencia instalada: tabla "Potencia Neta [MW]" (Tabla 3, Capacidad instalada) ---

# Almacenamiento asociado a otras tecnologías (columna "Almacenamiento [MW] / Capacidad [MWh]" de
# la Tabla 3): son subconjuntos de Eólica, Solar e Hidráulica, no filas nuevas del total.
ASOCIADO = ("eolica", "solar", "hidraulica", "total")
COLUMNAS_POTENCIA = ("periodo", "mw_termica", "mw_ernc", "mw_hidraulica", "mw_ernc_h2",
                     "mw_almacenamiento", "mw_total", "mwh_almacenamiento",
                     *(f"{u}_alm_{a}" for a in ASOCIADO for u in ("mw", "mwh")))
CATEGORIAS = ("termica", "ernc", "hidraulica", "ernc_h2", "almacenamiento")
# Solo las filas de nivel superior de la tabla; Biogás, Eólica, Solar, Carbón, BESS, etc. son
# subfilas de una de ellas y sumarlas aparte contaría dos veces.
_FILAS_POTENCIA = {
    "termica": "termica", "ernc": "ernc", "hidraulica convencional": "hidraulica",
    "ernc + h2": "ernc_h2", "almacenamiento": "almacenamiento", "total general": "total",
}
_FILA_POTENCIA = re.compile(r"^\s*(ernc \+ h2|ernc|termica|hidraulica convencional|almacenamiento|total general)"
                            r"(?:\s*\[\d+\])*(?=\s)(.*)$", re.IGNORECASE)
_TITULO_CAPACIDAD = re.compile(r"tabla\s*\d+\s*[:.\-]?\s*capacidad\s+instalada\s+"
                               r"([a-z]+)\.?[\s\-/]*(?:de\s+)?(\d{4}|\d{2})\b", re.IGNORECASE)
_MW_MWH = re.compile(r"(\d+(?:\.\d{3})*(?:,\d+)?)\s*MW\s*/\s*(\d+(?:\.\d{3})*(?:,\d+)?)\s*MWh", re.IGNORECASE)
TOLERANCIA_SUMA = 0.005  # las cinco categorías deben sumar el total con 0,5 % de diferencia como máximo
MAX_MW = 200000.0
_FILA_ASOCIADO = {
    "eolica": re.compile(r"^\s*eolica(?:\s*\[\d+\])*\s+\d", re.IGNORECASE),
    "solar": re.compile(r"^\s*solar fotovoltaica(?:\s*\[\d+\])*\s+\d", re.IGNORECASE),
    "hidraulica": re.compile(r"^\s*hidraulica convencional(?:\s*\[\d+\])*\s+\d", re.IGNORECASE),
    "total": re.compile(r"^\s*total general(?:\s*\[\d+\])*\s+\d", re.IGNORECASE),
}


# Subfilas de la Tabla 3 (desglose por tipo). Se leen tal cual; si no suman su fila padre (±1 %) no se
# usan, y nunca se estima una fila que la tabla no trae. (clave, padre, nombre, patrón del nombre)
SUBFILAS = (
    ("solar", "ernc", "Solar fotovoltaica", r"solar fotovoltaica"),
    ("eolica", "ernc", "Eólica", r"eolica"),
    ("biogas", "ernc", "Biogás", r"biogas"),
    ("biomasa", "ernc", "Biomasa", r"biomasa"),
    ("geotermica", "ernc", "Geotérmica", r"geotermica"),
    ("mini_hidro", "ernc", "Mini hidráulica de pasada", r"mini hidraulica pasada"),
    ("termosolar", "ernc", "Termosolar", r"termosolar"),
    ("hid_embalse", "hidraulica", "Hidráulica de embalse", r"hidraulica de embalse"),
    ("hid_pasada", "hidraulica", "Hidráulica de pasada", r"hidraulica de pasada"),
    ("carbon", "termica", "Carbón", r"carbon"),
    ("cogeneracion", "termica", "Cogeneración", r"cogeneracion"),
    ("fuel_oil", "termica", "Fuel oil N°6", r"fuel oil n\S*\s*6"),
    ("gas_natural", "termica", "Gas natural", r"gas natural"),
    ("diesel", "termica", "Petróleo diésel", r"petroleo diesel"),
    ("propano", "termica", "Propano", r"propano"),
    ("petcoke", "termica", "Petcoke", r"petcoke"),
    ("eolica_h2", "ernc_h2", "Eólica + H2", r"eolica \+ h2"),
)
CLAVES_SUB = tuple(c for c, *_ in SUBFILAS)
_FILA_SUB = {c: re.compile(rf"^\s*{pat}(?:\s*\[\d+\])*\s+(\d[\d.,]*)(?=\s)", re.IGNORECASE)
             for c, _, _, pat in SUBFILAS}
TOLERANCIA_SUB = 0.01
COLUMNAS_POTENCIA = (*COLUMNAS_POTENCIA, *(f"mw_sub_{c}" for c in CLAVES_SUB))
_N_BASE = 7 + 2 * len(ASOCIADO)  # posiciones de la tupla antes de las subfilas


def _leer_subfilas(seccion: str, valores: dict[str, float]) -> dict[str, float]:
    """MW de cada subfila de la tabla. Vacío si alguna falta o si un grupo no suma su fila padre."""
    sub: dict[str, float] = {}
    for linea in seccion.splitlines():
        for clave, patron in _FILA_SUB.items():
            m = patron.match(linea)
            if m and clave not in sub:
                sub[clave] = _a_float(m.group(1))
    if len(sub) != len(SUBFILAS):
        return {}
    for padre in ("ernc", "hidraulica", "termica", "ernc_h2"):
        suma = sum(sub[c] for c, p, *_ in SUBFILAS if p == padre)
        # ERNC: las subfilas listadas deben sumar la fila ERNC (solar y eólica incluidas).
        if abs(suma - valores[padre]) > max(TOLERANCIA_SUB * valores[padre], 2.5):
            return {}
    return sub


def _periodo_de(titulo: re.Match) -> str | None:
    mes = MESES.get(titulo.group(1).lower())
    if mes is None:
        return None
    anio = int(titulo.group(2))
    return f"{anio + 2000 if anio < 100 else anio:04d}-{mes:02d}"


_INICIO_CAPACIDAD = re.compile(r"tabla\s*\d+\s*[:.\-]?\s*capacidad\s+instalada", re.IGNORECASE)


def _periodo_potencia(texto: str) -> tuple[str | None, int | None]:
    """(periodo, posición donde empieza la tabla de capacidad instalada).

    El periodo sale del título de esa tabla ("Capacidad instalada Octubre-26") y, si no lo trae, del
    de la Tabla 1. Sin título de capacidad instalada la posición es None (no hay tabla que leer).
    """
    inicio = _INICIO_CAPACIDAD.search(texto)
    if inicio is None:
        return None, None
    for titulo in _TITULO_CAPACIDAD.finditer(texto):
        if titulo.start() == inicio.start() and _periodo_de(titulo):
            return _periodo_de(titulo), inicio.end()
    for titulo in _TITULO.finditer(texto):
        if _periodo_de(titulo):
            return _periodo_de(titulo), inicio.end()
    return None, inicio.end()


def _leer_potencia(texto: str) -> tuple[dict | None, str]:
    """(potencia, motivo): motivo explica el None para el aviso del pipeline."""
    texto = _normalizar(texto)
    periodo, inicio = _periodo_potencia(texto)
    if inicio is None:
        return None, "no se encontró la tabla de capacidad instalada"
    if periodo is None:
        return None, "no se encontró el periodo"
    siguiente = _OTRA_TABLA.search(texto, inicio)
    seccion = texto[inicio:siguiente.start() if siguiente else len(texto)]
    valores: dict[str, float] = {}
    mwh_alm: float | None = None
    for linea in seccion.splitlines():
        m = _FILA_POTENCIA.match(linea)
        if not m:
            continue
        clave = _FILAS_POTENCIA[re.sub(r"\s+", " ", m.group(1).lower())]
        if clave in valores:
            continue
        resto = m.group(2)
        primero = _NUMERO.match(resto.lstrip())
        if not primero or primero.group().startswith("-"):
            continue
        valores[clave] = _a_float(primero.group())
        if clave == "almacenamiento":
            par = _MW_MWH.search(resto[len(resto) - len(resto.lstrip()) + primero.end():])
            if par:
                mwh_alm = _a_float(par.group(2))
    faltan = [c for c in (*CATEGORIAS, "total") if c not in valores]
    if faltan:
        return None, f"falta la fila de nivel superior {', '.join(faltan)}"
    total = valores["total"]
    if not 0 < total <= MAX_MW or any(not 0 <= valores[c] <= MAX_MW for c in CATEGORIAS):
        return None, "cifras fuera de rango"
    suma = sum(valores[c] for c in CATEGORIAS)
    if abs(suma - total) > TOLERANCIA_SUMA * total:
        return None, f"las cinco categorías no suman el total ({suma:g} MW contra {total:g} MW)"
    # Almacenamiento asociado: solo lo que la tabla trae como "N MW / M MWh"; nunca se estima.
    asociado: dict[str, list[float]] = {}
    for linea in seccion.splitlines():
        for clave, patron in _FILA_ASOCIADO.items():
            if clave not in asociado and patron.match(linea):
                par = _MW_MWH.search(linea)
                if par:
                    asociado[clave] = [_a_float(par.group(1)), _a_float(par.group(2))]
    pot = {"periodo": periodo, "mw": {c: valores[c] for c in CATEGORIAS}, "mw_total": total,
           "mwh_almacenamiento": mwh_alm}
    sub = _leer_subfilas(seccion, valores)
    if sub:
        pot["desglose"] = sub
    if asociado:
        pot["almacenamiento_asociado"] = asociado
    return pot, ""


def leer_potencia(texto: str) -> dict | None:
    """Potencia neta instalada por categoría del boletín, o None (nunca se adivina).

    Devuelve {"periodo", "mw": {termica, ernc, hidraulica, ernc_h2, almacenamiento}, "mw_total",
    "mwh_almacenamiento"} y, si la tabla lo trae, "almacenamiento_asociado" {eolica, solar,
    hidraulica, total: [MW, MWh]} (baterías dentro de esas tecnologías). `mwh_almacenamiento` es el
    MWh de la fila Almacenamiento (stand-alone) y es None si la tabla no lo trae. None también si falta una fila de nivel superior o si las
    cinco categorías no suman el total con 0,5 % de tolerancia.
    """
    return _leer_potencia(texto)[0]


def _tupla_potencia(p: dict) -> tuple:
    aso = p.get("almacenamiento_asociado") or {}
    extra = []
    for a in ASOCIADO:
        extra.extend(aso[a] if a in aso else (None, None))
    sub = p.get("desglose") or {}
    return (*(p["mw"][c] for c in CATEGORIAS), p["mw_total"], p["mwh_almacenamiento"], *extra,
            *(sub.get(c) for c in CLAVES_SUB))


def _desde_tupla(periodo: str, t: tuple) -> dict:
    p = {"periodo": periodo, "mw": dict(zip(CATEGORIAS, t[:5])), "mw_total": t[5],
         "mwh_almacenamiento": t[6]}
    aso = {a: [t[7 + 2 * i], t[8 + 2 * i]] for i, a in enumerate(ASOCIADO)
           if len(t) > 8 + 2 * i and t[7 + 2 * i] is not None and t[8 + 2 * i] is not None}
    if aso:
        p["almacenamiento_asociado"] = aso
    sub = {c: v for c, v in zip(CLAVES_SUB, t[_N_BASE:]) if v is not None}
    if len(sub) == len(CLAVES_SUB):
        p["desglose"] = sub
    return p


def _leer_csv_potencia(ruta: Path) -> dict[str, tuple]:
    filas: dict[str, tuple] = {}
    if not Path(ruta).exists():
        return filas
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                mwh = (r["mwh_almacenamiento"] or "").strip()
                extra = []
                for a in ASOCIADO:
                    for u in ("mw", "mwh"):
                        v = (r.get(f"{u}_alm_{a}") or "").strip()
                        extra.append(float(v) if v else None)
                for c in CLAVES_SUB:
                    v = (r.get(f"mw_sub_{c}") or "").strip()
                    extra.append(float(v) if v else None)
                filas[(r["periodo"] or "").strip()] = (
                    *(float(r[f"mw_{c}"]) for c in CATEGORIAS), float(r["mw_total"]),
                    float(mwh) if mwh else None, *extra)
            except (KeyError, TypeError, ValueError):
                continue
    filas.pop("", None)
    return filas


def _escribir_csv_potencia(ruta: Path, filas: dict[str, tuple]) -> None:
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(COLUMNAS_POTENCIA)
        for periodo in sorted(filas):
            w.writerow([periodo, *("" if v is None else v for v in filas[periodo])])


def _resumen(t: tuple) -> str:
    return f"{t[5]:g} MW en total"


def actualizar_potencia(dir_boletines: Path, csv_salida: Path) -> list[str]:
    """Agrega a csv_salida la potencia de los PDF de dir_boletines (una fila por periodo); avisos.

    Mismas reglas que `actualizar_matriz`: orden alfabético por nombre y gana el último PDF de un
    periodo; un PDF con cifras distintas de las guardadas para su periodo las reemplaza. Un PDF
    sin tabla legible o con una tabla que no cuadra avisa y no escribe nada para ese periodo.
    """
    avisos: list[str] = []
    filas = _leer_csv_potencia(csv_salida)
    cambios = False
    carpeta = Path(dir_boletines)
    pdfs = sorted(p for p in carpeta.iterdir() if p.suffix.lower() == ".pdf") if carpeta.is_dir() else []
    por_periodo: dict[str, list[tuple[str, tuple]]] = {}
    for pdf in pdfs:
        texto = _pdf_a_texto(pdf)
        if texto is None:
            avisos.append(f"{pdf.name}: no se pudo leer el PDF (¿ilegible o pdftotext no instalado?)")
            continue
        pot, motivo = _leer_potencia(texto)
        if pot is None:
            avisos.append(f"{pdf.name}: no se pudo leer la potencia instalada (tabla Potencia Neta): {motivo}")
            continue
        por_periodo.setdefault(pot["periodo"], []).append((pdf.name, _tupla_potencia(pot)))
    for periodo, lecturas in sorted(por_periodo.items()):
        if len(lecturas) > 1:
            nombres = " y ".join(n for n, _ in lecturas)
            igual = len({t for _, t in lecturas}) == 1
            avisos.append(f"{nombres} dan la potencia del mismo periodo {periodo}"
                          f"{' con el mismo valor' if igual else ' con valores distintos'}: "
                          f"se usa {lecturas[-1][0]} (el último por nombre de archivo)")
        nombre, tupla = lecturas[-1]
        previo = filas.get(periodo)
        if previo is not None and previo != tupla:
            avisos.append(f"{nombre} trae para {periodo} {_resumen(tupla)}, distinto de lo "
                          f"guardado ({_resumen(previo)}): gana el PDF")
        if previo != tupla:
            filas[periodo] = tupla
            cambios = True
    if cambios or not Path(csv_salida).exists():
        _escribir_csv_potencia(csv_salida, filas)
    return avisos


def ultima_potencia(csv_entrada: Path) -> dict | None:
    """Potencia del periodo más reciente, con la misma forma que `leer_potencia`, o None."""
    filas = _leer_csv_potencia(csv_entrada)
    if not filas:
        return None
    periodo = max(filas)
    return _desde_tupla(periodo, filas[periodo])
