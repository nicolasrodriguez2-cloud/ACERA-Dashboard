"""Peso del BESS en la matriz eléctrica, leído de la Tabla 1 del boletín mensual de ACERA.

El formato real del PDF aún no se ha visto: el parser trabaja sobre el texto de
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
        # Exactamente GWh y %: con otra cantidad de cifras no se pueden identificar las columnas.
        if len(numeros) != 2 or any(n.group().startswith("-") for n in numeros):
            continue
        if re.match(r"\s*%", resto[numeros[0].end():]):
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
