"""Fragmentos de un texto donde aparece un proyecto, sin gastar tokens.

El script baja el artículo (`red`), busca ahí los nombres de los proyectos pendientes con
`normalizar` (sin tildes, mayúsculas ni puntuación) y entrega solo la frase completa que contiene
cada coincidencia, entre ~300 (`ANCHO`: si la frase es más corta se completa con el texto vecino,
a ambos lados) y 500 caracteres (`ANCHO_MAX`: una frase más larga se recorta alrededor de la
coincidencia, con su inicio si cabe). Así el proveedor que abre la frase no queda fuera del
fragmento. Eso es lo único que Claude lee de un artículo.

La prensa casi nunca escribe el nombre completo del mapa ("BESS Gran Teno", "Parque Fotovoltaico
Monte Águila"): por eso, además del nombre completo, los alias y el titular, se busca el nombre
núcleo (sin las palabras de tipo de `config/pais.json`) y los nombres comerciales guardados en
`datos/cruces.csv`. Un nombre de dos o más proyectos pendientes (núcleo o comercial) no se usa, y
uno sin palabra distintiva o de menos de 5 caracteres tampoco; un ordinal distinto ("Arica" frente
a "Arica II", "Gran Teno Phase 2") nunca coincide, pero una medida ("Gran Teno 1,2 GWh", "5 %") no
es un ordinal.

Fin de frase: `.`, `!` o `?` seguidos de espacio o del final del texto, y los saltos de línea. Un
punto no corta entre dígitos ("1.234"), tras una abreviatura ("S.A.", "SpA.", "Ltda.") ni si lo
sigue una minúscula.
"""
import json
import re
import sys
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator
from functools import lru_cache
from pathlib import Path
from typing import TextIO
from urllib.parse import urlsplit

from acera import cruces
from acera.normalizar import POSESIVO, Alias, normalizar
from acera.red import Sesion
from acera.render import leer_config

ANCHO = 300  # mínimo: una frase más corta se rellena con el texto vecino
ANCHO_MAX = 500  # máximo: una frase más larga se recorta alrededor de la coincidencia
TOPE_POR_PROYECTO = 5
MIN_LARGO = 4  # un nombre más corto coincidiría con cualquier cosa

_FIN_DE_FRASE = re.compile(r"[.!?][\"'”’»)\]]*(?=\s|$)|[\r\n]")
_ULTIMA_PALABRA = re.compile(r"\S+$")
_SIGUIENTE = re.compile(r"\s+(\S)")
_ABREVIATURAS = frozenset({
    "spa", "sa", "ltda", "ltd", "inc", "corp", "co", "cia", "cía", "llc", "gmbh", "sr", "sra",
    "srta", "dr", "dra", "ing", "lic", "prof", "mr", "mrs", "ms", "vs", "aprox", "núm", "num"})
_INICIALES = re.compile(r"(?:[A-Za-z]{1,3}\.)+[A-Za-z]{1,3}|[A-Z]")  # "S.A", "EE.UU", "J"
# Palabras que anuncian una etapa ("Gran Teno fase 2", "Gran Teno Phase II"); `palabras_etapa` en
# `config/pais.json` las reemplaza.
PALABRAS_ETAPA = ("fase", "etapa", "phase", "stage")
# Sobre texto normalizado: la palabra que sigue a un nombre (tras una palabra de etapa) y, si es una
# cifra, sus decimales ("1,2" se normaliza a "1 2") y la unidad que le sigue. "Planchón 402 MWh",
# "Gran Teno 1,2 GWh" y "Gran Teno 2027" no traen un ordinal.
_UNIDAD = r"(mwh?|gwh?|kwh?)(?= |$)"
# Sobre el texto original: un porcentaje ("Gran Teno 5 %") tampoco es un ordinal.
_PORCENTAJE = re.compile(r"\s*\d+(?:[.,]\d+)?\s*(?:%|por\s+ciento)", re.I)


@lru_cache(maxsize=8)
def _palabra_siguiente(etapas: tuple[str, ...]) -> re.Pattern:
    palabras = "|".join(re.escape(e) for e in sorted(set(etapas), key=len, reverse=True) if e)
    previa = f"(?:(?:{palabras}) )?" if palabras else ""
    return re.compile(rf"{previa}([a-z0-9_]+)(?: (\d+))?(?: {_UNIDAD})?")


def _es_abreviatura(texto: str, punto: int) -> bool:
    """El punto en `punto` cierra una abreviatura ("S.A.", "SpA.", "J.") y no una frase."""
    m = _ULTIMA_PALABRA.search(texto, max(0, punto - 24), punto)
    if not m:
        return False
    palabra = m.group().lstrip("([\"'“«¿¡")
    return palabra.lower() in _ABREVIATURAS or bool(_INICIALES.fullmatch(palabra))


def _fines_de_frase(texto: str) -> list[int]:
    """Posiciones (exclusivas) donde termina cada frase de `texto`, en orden."""
    fines: list[int] = []
    for m in _FIN_DE_FRASE.finditer(texto):
        if m.group()[0] == ".":
            sigue = _SIGUIENTE.match(texto, m.end())
            if (sigue and sigue.group(1).islower()) or _es_abreviatura(texto, m.start()):
                continue
        fines.append(m.start() if m.group() in ("\r", "\n") else m.end())
    return fines


def _indexar(texto: str) -> tuple[str, list[int]]:
    """Texto normalizado (como `normalizar`, sin quitar sufijos societarios) y, por cada carácter suyo,
    la posición del carácter original del que viene."""
    norm: list[str] = []
    mapa: list[int] = []
    posesivos = {k for m in POSESIVO.finditer(texto) for k in (m.start(), m.start() + 1)}
    for i, c in enumerate(texto):
        if i in posesivos:  # "BYD’s" se indexa como "byd", igual que `normalizar`
            continue
        if c.isascii():
            partes = c.lower()
        else:
            partes = "".join(x for x in unicodedata.normalize("NFKD", c)
                             if not unicodedata.combining(x)).lower()
        for x in partes:
            if x in ".'’":
                continue
            if x.isalnum() or x == "_":
                norm.append(x)
                mapa.append(i)
            elif norm and norm[-1] != " ":
                norm.append(" ")
                mapa.append(i)
    return "".join(norm), mapa


class Documento:
    """Un texto indexado una sola vez para buscar en él muchos nombres."""

    def __init__(self, texto: str):
        self.texto = texto
        self._norm, self._mapa = _indexar(texto)
        self._fines: list[int] | None = None

    def buscar(self, nombre: str, min_largo: int = MIN_LARGO) -> list[tuple[int, int]]:
        """Posiciones (inicio, fin) en el texto original de cada coincidencia de palabra entera."""
        aguja = normalizar(nombre)
        if len(aguja) < min_largo:
            return []
        norm, spans, pos = self._norm, [], 0
        while (k := norm.find(aguja, pos)) != -1:
            fin = k + len(aguja)
            if (k == 0 or norm[k - 1] == " ") and (fin == len(norm) or norm[fin] == " "):
                spans.append((self._mapa[k], self._mapa[fin - 1] + 1))
            pos = fin
        return spans

    def tras(self, fin: int, patron: re.Pattern) -> tuple[re.Match, int] | None:
        """Coincidencia de `patron` justo después de la posición `fin` del texto original.

        Se busca en el texto normalizado, al inicio de lo que sigue (sin el espacio separador).
        Devuelve (coincidencia, posición en el texto original donde termina) o None.
        """
        k = bisect_left(self._mapa, fin)
        while k < len(self._norm) and self._norm[k] == " ":
            k += 1
        m = patron.match(self._norm, k)
        return (m, self._mapa[m.end() - 1] + 1) if m and m.end() > k else None

    def sigue_ordinal(self, fin: int, etapas: Iterable[str] = PALABRAS_ETAPA) -> bool:
        """Tras la posición `fin` viene un ordinal de etapa ("II", "3", "fase 2", "Phase 2"): otro
        proyecto. Una cifra con unidad ("402 MWh", "1,2 GWh"), un año o un porcentaje no lo es."""
        if _PORCENTAJE.match(self.texto, fin):
            return False
        sigue = self.tras(fin, _palabra_siguiente(tuple(normalizar(e) for e in etapas)))
        if not sigue:
            return False
        palabra, unidad = sigue[0].group(1), sigue[0].group(3)
        if palabra.isdigit() and (unidad or len(palabra) > 2):  # capacidad o año, no etapa
            return False
        return cruces.es_ordinal(palabra)

    def menciona(self, nombre: str, min_largo: int = MIN_LARGO) -> bool:
        return bool(self.buscar(nombre, min_largo))

    def _frase(self, ini: int, fin: int) -> tuple[int, int]:
        """Límites de la frase que contiene [ini, fin), sin espacios en los bordes."""
        if self._fines is None:
            self._fines = _fines_de_frase(self.texto)
        texto, fines = self.texto, self._fines
        k = bisect_right(fines, ini)
        a = fines[k - 1] if k else 0
        j = bisect_left(fines, fin)
        b = fines[j] if j < len(fines) else len(texto)
        while a < ini and texto[a].isspace():
            a += 1
        while b > fin and texto[b - 1].isspace():
            b -= 1
        return a, b

    def _ajustar(self, a: int, b: int, ini: int, fin: int) -> tuple[int, int]:
        """Mueve los bordes a límites de palabra sin dejar fuera [ini, fin)."""
        texto, n = self.texto, len(self.texto)
        if a > 0 and not texto[a - 1].isspace():
            k = texto.find(" ", a, ini)
            a = k + 1 if k != -1 else a
        if b < n and not texto[b].isspace():
            k = texto.rfind(" ", fin, b)
            b = k if k != -1 else b
        return a, b

    def ventana(self, ini: int, fin: int, ancho: int = ANCHO,
                ancho_max: int = ANCHO_MAX) -> tuple[int, int]:
        """Ventana de la coincidencia [ini, fin): la frase que la contiene.

        Una frase de menos de `ancho` caracteres se completa con el texto vecino, centrada, y una
        de más de `ancho_max` se recorta a esa medida alrededor de la coincidencia, con el inicio
        de la frase si la coincidencia queda a menos de `ancho_max` de él. Los bordes que se
        recortan caen en límites de palabra.
        """
        n = len(self.texto)
        ancho_max = max(ancho, ancho_max)
        a, b = self._frase(ini, fin)
        largo = b - a
        if ancho <= largo <= ancho_max:
            return a, b
        if largo < ancho:  # completar con el vecino, a ambos lados de la frase
            ancho_final, centro = ancho, (a + b) // 2
            a2 = max(0, centro - ancho // 2)
        elif fin - a <= ancho_max:  # frase larga: desde su inicio
            ancho_final, a2 = ancho_max, a
        else:  # frase larga y la coincidencia está lejos del inicio: centrada en ella
            ancho_final, a2 = ancho_max, max(0, (ini + fin) // 2 - ancho_max // 2)
        b2 = min(n, a2 + ancho_final)
        a2 = max(0, b2 - ancho_final)
        if largo < ancho:  # el relleno nunca recorta la frase
            a2, b2 = min(a2, a), max(b2, b)
            a2, b2 = self._ajustar(a2, b2, a, b)
        else:
            a2, b2 = self._ajustar(a2, b2, ini, fin)
        return a2, b2

    def recorte(self, ventana: tuple[int, int]) -> str:
        return " ".join(self.texto[ventana[0]:ventana[1]].split())


def _ventanas(doc: Documento, nombres: list[str], ancho: int, ancho_max: int,
              ocupadas: list[tuple[int, int]], sin_ordinal: bool = False,
              etapas: Iterable[str] = PALABRAS_ETAPA) -> Iterator[tuple[int, int]]:
    """Ventanas, en orden de aparición, de las coincidencias que ninguna de `ocupadas` cubre.

    Con `sin_ordinal`, una coincidencia seguida de un ordinal ("Arica" en "Arica II") se descarta.

    Es un generador: quien tiene un tope deja de pedir ventanas sin calcular las demás. Como las
    coincidencias van ordenadas, toda ventana ya entregada empieza antes que la actual y solo
    importa hasta dónde llega la que llega más lejos (así la búsqueda es lineal).
    """
    spans = sorted(s for nombre in nombres for s in doc.buscar(nombre))
    if sin_ordinal:
        spans = [(ini, fin) for ini, fin in spans if not doc.sigue_ordinal(fin, etapas)]
    hasta = -1  # el final más lejano de las ventanas ya entregadas
    for ini, fin in spans:
        if fin <= hasta or any(a <= ini and fin <= b for a, b in ocupadas):
            continue
        ventana = doc.ventana(ini, fin, ancho, ancho_max)
        hasta = max(hasta, ventana[1])
        yield ventana


def fragmentos(texto: str, nombres: list[str], ancho: int = ANCHO,
               ancho_max: int = ANCHO_MAX) -> list[str]:
    """La frase de cada coincidencia de algún nombre, de `ancho` a `ancho_max` caracteres."""
    doc = Documento(texto)
    return [doc.recorte(v) for v in _ventanas(doc, nombres, ancho, ancho_max, [])]


def fragmentos_de_proyecto(doc: Documento, pendiente: dict, alias: Alias, ancho: int = ANCHO,
                           tope: int = TOPE_POR_PROYECTO, ancho_max: int = ANCHO_MAX,
                           extra: dict[str, list[str]] | None = None,
                           etapas: Iterable[str] = PALABRAS_ETAPA) -> list[dict]:
    """[{por, fragmento}] de un proyecto pendiente, hasta `tope`.

    `por` es nombre (el del proyecto), alias (otras formas de `alias.csv`), nucleo (el nombre sin
    palabras de tipo), comercial (un nombre comercial guardado en `datos/cruces.csv`) o titular
    (señal más débil). Se llena en ese orden; una coincidencia ya cubierta por una ventana anterior
    no se repite. `extra` trae los nombres de `nucleo` y `comercial` (ver `nombres_extra`); esos
    dos no coinciden si les sigue un ordinal (tras alguna de las palabras de `etapas`).
    """
    extra = extra or {}
    nombre = pendiente["nombre"]
    titular = pendiente.get("titular") or ""
    propios = normalizar(nombre)
    grupos = [("nombre", [nombre]),
              ("alias", [a for a in alias.equivalentes("proyecto", nombre) if a != propios]),
              ("nucleo", extra.get("nucleo", [])),
              ("comercial", extra.get("comercial", [])),
              ("titular", alias.equivalentes("titular", titular) if titular else [])]
    salida: list[dict] = []
    ocupadas: list[tuple[int, int]] = []
    for por, nombres in grupos:
        for ventana in _ventanas(doc, nombres, ancho, ancho_max, ocupadas,
                                 sin_ordinal=por in ("nucleo", "comercial"), etapas=etapas):
            if len(salida) == tope:
                return salida
            ocupadas.append(ventana)
            salida.append({"por": por, "fragmento": doc.recorte(ventana)})
    return salida


LARGO_APERTURA = 900


def apertura(texto: str, titular: str, largo: int = LARGO_APERTURA) -> str:
    """El texto desde el inicio del titular (incluido) hasta `largo` caracteres; "" si no está."""
    if not titular:
        return ""
    spans = Documento(texto).buscar(titular, min_largo=1)
    if not spans:
        return ""
    return " ".join(texto[spans[0][0]:].split())[:largo]


def apertura_de_urls(urls: list[str], sesion: Sesion, err: TextIO = sys.stderr
                     ) -> tuple[list[dict], list[tuple[str, str]]]:
    """[{url, titular, apertura}] de cada URL legible y la lista de (url, motivo) omitidas."""
    resultados: list[dict] = []
    omitidas: list[tuple[str, str]] = []
    for url in urls:
        d = sesion.descargar(url)
        if d.texto is None:
            print(f"omitida {url}: {d.motivo}", file=err)
            omitidas.append((url, d.motivo))
            continue
        resultados.append({"url": d.url_final, "titular": d.titular,
                           "apertura": apertura(d.texto, d.titular)})
        print(f"leída {url}: apertura", file=err)
    return resultados, omitidas


def leer_urls(texto: str) -> list[str]:
    """Una URL por línea; se ignoran líneas vacías, comentarios (#) y repetidas."""
    vistas: dict[str, None] = {}
    for linea in texto.splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#"):
            vistas.setdefault(linea)
    return list(vistas)


def nombres_extra(pendientes: list[dict], config: dict,
                  guardados: list[cruces.Cruce]) -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    """({id: {nucleo: [frase], comercial: [nombres]}}, avisos) de los proyectos pendientes.

    El núcleo es `cruces.frase_nucleo` del nombre. Los comerciales son los de `datos/cruces.csv` de
    cada proyecto pendiente, con el mismo filtro (`cruces.es_buscable`: al menos 5 caracteres de
    núcleo y una palabra distintiva); los vacíos, cortos o genéricos se omiten. Un nombre que
    comparten 2 o más pendientes, sea como núcleo o como comercial ("Aurora" comercial de uno y
    núcleo de "BESS Aurora"), no se usa para ninguno, para no atribuir el fragmento a todos, y
    queda en los avisos.
    """
    ids = {p["id"] for p in pendientes}
    candidatos: dict[str, list[tuple[str, str]]] = {}  # frase -> [(id, tipo)]

    def agregar(frase: str, id_: str, tipo: str) -> None:
        de = candidatos.setdefault(frase, [])
        if (id_, tipo) not in de:
            de.append((id_, tipo))

    for p in pendientes:
        frase = cruces.frase_nucleo(p["nombre"], config)
        if frase:
            agregar(frase, p["id"], "nucleo")
    for c in guardados:
        if c.id_proyecto in ids and cruces.es_buscable(c.nombre_comercial, config):
            agregar(normalizar(c.nombre_comercial), c.id_proyecto, "comercial")
    extra: dict[str, dict[str, list[str]]] = {i: {"nucleo": [], "comercial": []} for i in ids}
    avisos: list[str] = []
    for frase, de in candidatos.items():
        if len({i for i, _ in de}) == 1:
            for i, tipo in de:
                extra[i][tipo].append(frase)
            continue
        etiquetas = {"nucleo": "núcleo", "comercial": "nombre comercial"}
        quienes = ", ".join(f"{i} ({etiquetas[tipo]})" for i, tipo in de)
        avisos.append(f"{frase!r} de {quienes} no se usa (varios proyectos)")
    return extra, avisos


def buscar_en_urls(urls: list[str], pendientes: list[dict], alias: Alias, sesion: Sesion,
                   err: TextIO = sys.stderr,
                   extra: dict[str, dict[str, list[str]]] | None = None,
                   etapas: Iterable[str] = PALABRAS_ETAPA
                   ) -> tuple[list[dict], list[tuple[str, str]]]:
    """[{url, id, por, fragmento}] de todas las URL y la lista de (url, motivo) omitidas.

    El avance y los motivos de omisión se escriben en `err`; nunca se reintenta una URL.
    """
    resultados: list[dict] = []
    omitidas: list[tuple[str, str]] = []
    for url in urls:
        d = sesion.descargar(url)
        if d.texto is None:
            print(f"omitida {url}: {d.motivo}", file=err)
            omitidas.append((url, d.motivo))
            continue
        doc = Documento(d.texto)
        antes = len(resultados)
        for p in pendientes:
            for f in fragmentos_de_proyecto(doc, p, alias, extra=(extra or {}).get(p["id"]),
                                            etapas=etapas):
                resultados.append({"url": d.url_final, "id": p["id"], **f})
        print(f"leída {url}: {len(resultados) - antes} fragmento(s)", file=err)
    return resultados, omitidas


def _leer_pendientes(ruta: Path) -> list[dict]:
    try:
        pendientes = json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"No se encontró {ruta.name}") from None
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"{ruta.name}: {e}") from None
    if not (isinstance(pendientes, list)
            and all(isinstance(p, dict) and isinstance(p.get("id"), str)
                    and isinstance(p.get("nombre"), str) for p in pendientes)):
        raise ValueError(f"{ruta.name}: debe ser una lista de proyectos con id y nombre")
    return pendientes


def _resumen(total: int, omitidas: list[tuple[str, str]]) -> str:
    motivos: dict[str, list[str]] = {}
    for url, motivo in omitidas:
        motivos.setdefault(urlsplit(url).netloc or url, []).append(motivo)
    resumen = f"Resumen: {total - len(omitidas)} URL leída(s), {len(omitidas)} omitida(s)"
    if motivos:
        detalle = "; ".join(f"{host} ({', '.join(dict.fromkeys(ms))})"
                            for host, ms in motivos.items())
        resumen += f". Hosts con URL omitidas: {detalle}"
    return resumen


def _ejecutar_apertura(texto_urls: str, sesion: Sesion, out: TextIO, err: TextIO) -> int:
    urls_unicas = leer_urls(texto_urls)
    resultados, omitidas = apertura_de_urls(urls_unicas, sesion, err)
    print(json.dumps(resultados, ensure_ascii=False, indent=2), file=out)
    print(_resumen(len(urls_unicas), omitidas), file=err)
    return 0


def ejecutar(raiz: Path, urls: str, pendientes: Path, alias: Path | None, sesion: Sesion,
             entrada: TextIO, out: TextIO, err: TextIO, solo_apertura: bool = False) -> int:
    """`fragmentos`: imprime en `out` el JSON [{url, id, por, fragmento}]; avance en `err`.

    Con `solo_apertura` imprime en cambio [{url, titular, apertura}] (sin pendientes ni búsqueda).
    `urls` es un archivo con una URL por línea o "-" para leer `entrada`. Que algunos hosts se
    omitan (robots, bloqueos, tipos no soportados) no es un error: se listan al final en `err`.
    """
    try:
        if urls == "-":
            texto_urls = entrada.read()
        else:
            try:
                texto_urls = (raiz / urls).read_text(encoding="utf-8")
            except OSError as e:
                raise ValueError(f"No se pudo leer {urls}: {e.strerror or e}") from None
        if solo_apertura:
            return _ejecutar_apertura(texto_urls, sesion, out, err)
        lista = _leer_pendientes(raiz / pendientes)
        ruta_alias = raiz / (alias or Path("datos") / "alias.csv")
        try:
            tabla = Alias.cargar(ruta_alias) if ruta_alias.is_file() else Alias({})
        except (OSError, ValueError, KeyError) as e:
            raise ValueError(str(e)) from None
        ruta_config = raiz / "config" / "pais.json"
        try:
            config = leer_config(ruta_config) if ruta_config.is_file() else {}
        except (OSError, ValueError) as e:
            raise ValueError(f"config/pais.json: {e}") from None
        if not isinstance(config, dict):
            raise ValueError("config/pais.json: debe ser un objeto")
        extra, avisos = nombres_extra(lista, config, cruces.vigentes_de(raiz))
    except ValueError as e:
        print(f"ACERA: {e}", file=err)
        return 1
    urls_unicas = leer_urls(texto_urls)
    resultados, omitidas = buscar_en_urls(urls_unicas, lista, tabla, sesion, err, extra,
                                          config.get("palabras_etapa", PALABRAS_ETAPA))
    print(json.dumps(resultados, ensure_ascii=False, indent=2), file=out)
    resumen = _resumen(len(urls_unicas), omitidas)
    if avisos:
        resumen += ". Nombres ambiguos: " + "; ".join(avisos)
    print(resumen, file=err)
    return 0
