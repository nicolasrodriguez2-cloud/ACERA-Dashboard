"""Fragmentos de ~300 caracteres de un texto donde aparece un proyecto, sin gastar tokens.

El script baja el artículo (`red`), busca ahí los nombres de los proyectos pendientes con
`normalizar` (sin tildes, mayúsculas ni puntuación) y entrega solo la ventana alrededor de cada
coincidencia. Eso es lo único que Claude lee de un artículo.
"""
import json
import re
import sys
import unicodedata
from bisect import bisect_left
from pathlib import Path
from typing import TextIO
from urllib.parse import urlsplit

from acera.normalizar import Alias, normalizar
from acera.red import Sesion

ANCHO = 300
TOPE_POR_PROYECTO = 5
MIN_LARGO = 4  # un nombre más corto coincidiría con cualquier cosa


def _indexar(texto: str) -> tuple[str, list[int]]:
    """Texto normalizado (como `normalizar`, sin quitar sufijos) y, por cada carácter suyo,
    la posición del carácter original del que viene."""
    norm: list[str] = []
    mapa: list[int] = []
    for i, c in enumerate(texto):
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

    def menciona(self, nombre: str, min_largo: int = MIN_LARGO) -> bool:
        return bool(self.buscar(nombre, min_largo))

    def ventana(self, ini: int, fin: int, ancho: int = ANCHO) -> tuple[int, int]:
        """Ventana de `ancho` caracteres centrada en [ini, fin), recortada a límites de palabra."""
        texto, n = self.texto, len(self.texto)
        a = max(0, (ini + fin) // 2 - ancho // 2)
        b = min(n, a + ancho)
        a = max(0, b - ancho)
        if a > 0 and not texto[a - 1].isspace():
            k = texto.find(" ", a, ini)
            a = k + 1 if k != -1 else a
        if b < n and not texto[b].isspace():
            k = texto.rfind(" ", fin, b)
            b = k if k != -1 else b
        return a, b

    def recorte(self, ventana: tuple[int, int]) -> str:
        return " ".join(self.texto[ventana[0]:ventana[1]].split())


def _ventanas(doc: Documento, nombres: list[str], ancho: int,
              ocupadas: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Ventanas, en orden de aparición, de las coincidencias que ninguna de `ocupadas` cubre."""
    spans = sorted(s for nombre in nombres for s in doc.buscar(nombre))
    nuevas: list[tuple[int, int]] = []
    for ini, fin in spans:
        if any(a <= ini and fin <= b for a, b in (*ocupadas, *nuevas)):
            continue
        nuevas.append(doc.ventana(ini, fin, ancho))
    return nuevas


def fragmentos(texto: str, nombres: list[str], ancho: int = ANCHO) -> list[str]:
    """Ventanas de ~`ancho` caracteres alrededor de cada coincidencia de algún nombre."""
    doc = Documento(texto)
    return [doc.recorte(v) for v in _ventanas(doc, nombres, ancho, [])]


def fragmentos_de_proyecto(doc: Documento, pendiente: dict, alias: Alias, ancho: int = ANCHO,
                           tope: int = TOPE_POR_PROYECTO) -> list[dict]:
    """[{por, fragmento}] de un proyecto pendiente, hasta `tope`.

    `por` es nombre (el del proyecto), alias (otras formas de `alias.csv`) o titular (señal más
    débil). Se llena en ese orden; una coincidencia ya cubierta por una ventana anterior no se repite.
    """
    nombre = pendiente["nombre"]
    titular = pendiente.get("titular") or ""
    propios = normalizar(nombre)
    grupos = [("nombre", [nombre]),
              ("alias", [a for a in alias.equivalentes("proyecto", nombre) if a != propios]),
              ("titular", alias.equivalentes("titular", titular) if titular else [])]
    salida: list[dict] = []
    ocupadas: list[tuple[int, int]] = []
    for por, nombres in grupos:
        for ventana in _ventanas(doc, nombres, ancho, ocupadas):
            if len(salida) == tope:
                return salida
            ocupadas.append(ventana)
            salida.append({"por": por, "fragmento": doc.recorte(ventana)})
    return salida


def leer_urls(texto: str) -> list[str]:
    """Una URL por línea; se ignoran líneas vacías, comentarios (#) y repetidas."""
    vistas: dict[str, None] = {}
    for linea in texto.splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#"):
            vistas.setdefault(linea)
    return list(vistas)


def buscar_en_urls(urls: list[str], pendientes: list[dict], alias: Alias, sesion: Sesion,
                   err: TextIO = sys.stderr) -> tuple[list[dict], list[tuple[str, str]]]:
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
            for f in fragmentos_de_proyecto(doc, p, alias):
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


def ejecutar(raiz: Path, urls: str, pendientes: Path, alias: Path | None, sesion: Sesion,
             entrada: TextIO, out: TextIO, err: TextIO) -> int:
    """`fragmentos`: imprime en `out` el JSON [{url, id, por, fragmento}]; avance en `err`.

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
        lista = _leer_pendientes(raiz / pendientes)
        ruta_alias = raiz / (alias or Path("datos") / "alias.csv")
        try:
            tabla = Alias.cargar(ruta_alias) if ruta_alias.is_file() else Alias({})
        except (OSError, ValueError, KeyError) as e:
            raise ValueError(str(e)) from None
    except ValueError as e:
        print(f"ACERA: {e}", file=err)
        return 1
    urls_unicas = leer_urls(texto_urls)
    resultados, omitidas = buscar_en_urls(urls_unicas, lista, tabla, sesion, err)
    print(json.dumps(resultados, ensure_ascii=False, indent=2), file=out)
    motivos: dict[str, list[str]] = {}
    for url, motivo in omitidas:
        motivos.setdefault(urlsplit(url).netloc or url, []).append(motivo)
    resumen = (f"Resumen: {len(urls_unicas) - len(omitidas)} URL leída(s), "
               f"{len(omitidas)} omitida(s)")
    if motivos:
        detalle = "; ".join(f"{host} ({', '.join(dict.fromkeys(ms))})"
                            for host, ms in motivos.items())
        resumen += f". Hosts con URL omitidas: {detalle}"
    print(resumen, file=err)
    return 0
