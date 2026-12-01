"""Copias archivadas de fuentes: `datos/fuentes/<sha256(url)[:16]>.txt`.

Hay hosts (prensa del sector) cuyo `robots.txt` o servidor bloquean al descargador respetuoso
(`red.py`), y `verificar-datos` no puede comprobar la cita de sus filas. Como única excepción,
Claude lee esa página con Firecrawl, en su sesión (nunca en el pipeline ni en la Action), y guarda
el texto tal cual con `archivar-fuente`. Cada copia es un texto plano con cabecera:

    url: <la URL tal cual la escribe la fila>
    via: firecrawl
    fecha_descarga: AAAA-MM-DD
    sha256_texto: <sha256 del cuerpo>
    <línea en blanco>
    <cuerpo: texto principal del artículo, UTF-8, sin editar>

`verificar-datos` solo usa una copia si la descarga en vivo falló porque robots.txt bloquea al
descargador (`Descarga.por_robots`) y la copia es válida: url https, via firecrawl, fecha ISO,
cuerpo no vacío de a lo más 200 KB y sha256_texto correcto. Como la copia la transcribe Claude, el
resumen del PR lista las filas que dependen de ella (y las que tienen una copia inválida) para que
la persona dueña las compare a mano con la página real, y `validar` falla ante una copia inválida
o ante más copias en un mes que `tope_copias_mes`.
"""
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TextIO
from urllib.parse import urlsplit

from acera.datos import Dato
from acera.entradas import ErrorDatos
from acera.red import Sesion
from acera.render import leer_config

CARPETA = Path("datos") / "fuentes"
VIA = "firecrawl"
ESQUEMAS = ("https",)  # esquemas válidos de la url de la cabecera (las pruebas con servidor local
#                       los amplían: `archivar-fuente` exige https siempre)
MAX_BYTES = 200 * 1024  # tope del cuerpo de una copia
CLAVES = ("url", "via", "fecha_descarga", "sha256_texto")
PREFIJO_TMP = ".tmp-"  # sin extensión .txt: nunca se confunde con una copia
_ESPACIOS = re.compile(r"[\s\x00-\x1f\x7f]")


class CopiaAlterada(Exception):
    """La copia existe pero no es válida (cabecera rota o cuerpo distinto de `sha256_texto`)."""


@dataclass
class Copia:
    url: str
    via: str
    fecha_descarga: str
    sha256_texto: str
    cuerpo: str


def _sha256(cuerpo: str) -> str:
    return hashlib.sha256(cuerpo.encode("utf-8")).hexdigest()


def nombre_copia(url: str) -> str:
    """`<sha256(url)[:16]>.txt`; la URL se usa tal cual la escribe la fila de proveedores.csv
    (`verificar-datos` tampoco la normaliza)."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16] + ".txt"


def ruta_copia(raiz: Path, url: str) -> Path:
    return Path(raiz) / CARPETA / nombre_copia(url)


def _texto_copia(url: str, cuerpo: str, hoy: date) -> str:
    return (f"url: {url}\nvia: {VIA}\nfecha_descarga: {hoy.isoformat()}\n"
            f"sha256_texto: {_sha256(cuerpo)}\n\n{cuerpo}")


def _parsear(contenido: bytes, nombre: str) -> Copia:
    try:
        texto = contenido.decode("utf-8")
    except UnicodeDecodeError:
        raise CopiaAlterada(f"{nombre}: no es UTF-8") from None
    cabecera, separador, cuerpo = texto.partition("\n\n")
    campos: dict[str, str] = {}
    for linea in cabecera.split("\n"):
        clave, dos_puntos, valor = linea.partition(": ")
        if dos_puntos and clave in CLAVES and clave not in campos:
            campos[clave] = valor
    if not separador or set(campos) != set(CLAVES) or len(cabecera.split("\n")) != len(CLAVES):
        raise CopiaAlterada(f"{nombre}: la cabecera no tiene {', '.join(CLAVES)} y una línea "
                            "en blanco antes del texto")
    if campos["via"] != VIA:
        raise CopiaAlterada(f"{nombre}: via debe ser {VIA} (dice {campos['via']!r})")
    try:
        https = urlsplit(campos["url"]).scheme in ESQUEMAS
    except ValueError:
        https = False
    if not https or _ESPACIOS.search(campos["url"]):
        raise CopiaAlterada(f"{nombre}: la url de la cabecera debe ser https y sin espacios "
                            f"(dice {campos['url']!r})")
    try:
        fecha_ok = date.fromisoformat(campos["fecha_descarga"]).isoformat() == campos[
            "fecha_descarga"]
    except ValueError:
        fecha_ok = False
    if not fecha_ok:
        raise CopiaAlterada(f"{nombre}: fecha_descarga debe ser AAAA-MM-DD "
                            f"(dice {campos['fecha_descarga']!r})")
    if not cuerpo.strip():
        raise CopiaAlterada(f"{nombre}: copia vacía (no hay texto después de la cabecera)")
    if len(cuerpo.encode("utf-8")) > MAX_BYTES:
        raise CopiaAlterada(f"{nombre}: el texto pasa de {MAX_BYTES // 1024} KB")
    if _sha256(cuerpo) != campos["sha256_texto"]:
        raise CopiaAlterada(f"{nombre}: el texto no coincide con sha256_texto de la cabecera "
                            "(la copia se editó a mano o se dañó)")
    return Copia(cuerpo=cuerpo, **campos)


def _leer(ruta: Path) -> Copia:
    """La copia del archivo `ruta`, que debe llamarse como el sha256 de la url de su cabecera."""
    try:
        copia = _parsear(ruta.read_bytes(), ruta.name)
    except OSError as e:
        raise CopiaAlterada(f"{ruta.name}: no se pudo leer ({e.strerror or e})") from None
    if nombre_copia(copia.url) != ruta.name:
        raise CopiaAlterada(f"{ruta.name}: el nombre no corresponde a la url de la cabecera "
                            f"({copia.url})")
    return copia


def leer_copia(raiz: Path, url: str) -> Copia | None:
    """La copia válida de `url`; None si no hay; `CopiaAlterada` si hay una que no es válida."""
    ruta = ruta_copia(raiz, url)
    if not ruta.is_file():
        return None
    copia = _leer(ruta)
    if copia.url != url:
        raise CopiaAlterada(f"{ruta.name}: la cabecera dice otra url ({copia.url})")
    return copia


def copias_validas(raiz: Path) -> dict[str, Copia]:
    """url -> copia de todas las copias válidas de `datos/fuentes/` (lo alterado se ignora)."""
    carpeta = Path(raiz) / CARPETA
    if not carpeta.is_dir():
        return {}
    validas: dict[str, Copia] = {}
    for ruta in sorted(carpeta.glob("*.txt")):
        try:
            copia = _leer(ruta)
        except CopiaAlterada:
            continue
        validas[copia.url] = copia
    return validas


def errores_copias(raiz: Path) -> list[str]:
    """Problemas de `datos/fuentes/` para `validar`: cada copia inválida (cabecera, https, via,
    fecha, texto vacío o grande, sha256 o nombre que no corresponde) y cada mes con más copias
    válidas que `tope_copias_mes` (si la config lo define y se puede leer)."""
    carpeta = Path(raiz) / CARPETA
    if not carpeta.is_dir():
        return []
    errores: list[str] = []
    por_mes: dict[str, int] = {}
    for ruta in sorted(carpeta.glob("*.txt")):
        try:
            copia = _leer(ruta)
        except CopiaAlterada as e:
            errores.append(f"datos/fuentes/{e}")
            continue
        por_mes[copia.fecha_descarga[:7]] = por_mes.get(copia.fecha_descarga[:7], 0) + 1
    try:
        tope = leer_config(Path(raiz) / "config" / "pais.json").get("tope_copias_mes")
    except (OSError, ValueError, AttributeError):
        tope = None
    if isinstance(tope, int) and not isinstance(tope, bool) and tope >= 1:
        for mes, n in sorted(por_mes.items()):
            if n > tope:
                errores.append(f"datos/fuentes/: {n} copias con fecha_descarga de {mes}, más que "
                               f"tope_copias_mes ({tope}) de config/pais.json")
    return errores


def guardar(raiz: Path, url: str, cuerpo: str, hoy: date) -> Path:
    """Escribe la copia de forma atómica (temporal en la misma carpeta y `os.replace`), sin
    ninguna comprobación: `archivar` las hace antes. Si algo falla no queda nada a medias."""
    destino = ruta_copia(raiz, url)
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=PREFIJO_TMP, dir=destino.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(_texto_copia(url, cuerpo, hoy).encode("utf-8"))
        os.replace(tmp, destino)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return destino


def _tope_mensual(raiz: Path) -> int:
    ruta = Path(raiz) / "config" / "pais.json"
    try:
        tope = leer_config(ruta).get("tope_copias_mes")
    except (OSError, ValueError, AttributeError) as e:
        raise ErrorDatos([f"config/pais.json: no se pudo leer ({e})"]) from None
    if not (isinstance(tope, int) and not isinstance(tope, bool) and tope >= 1):
        raise ErrorDatos(["config/pais.json: falta tope_copias_mes (un entero de al menos 1): "
                          "es el máximo de copias archivadas por mes"])
    return tope


def _comprobar_url(url: str, sesion: Sesion) -> None:
    """Errores de la URL: https obligatorio y las mismas comprobaciones SSRF/host privado de
    `red.py`; la URL no se descarga."""
    if _ESPACIOS.search(url):
        raise ErrorDatos(["la URL no puede tener espacios ni saltos de línea"])
    try:
        esquema = urlsplit(url).scheme
    except ValueError:
        raise ErrorDatos([f"URL no válida: {url!r}"]) from None
    if esquema != "https":
        raise ErrorDatos([f"la URL debe ser https:// (se leyó {url!r})"])
    motivo = sesion.comprobar_url(url)
    if motivo:
        raise ErrorDatos([f"URL rechazada: {motivo}"])


def archivar(raiz: Path, url: str, cuerpo: str, hoy: date, sesion: Sesion) -> str:
    """Guarda la copia de `url` y devuelve el mensaje; `ErrorDatos` si no se debe guardar."""
    raiz = Path(raiz)
    _comprobar_url(url, sesion)
    if not cuerpo.strip():
        raise ErrorDatos(["el texto está vacío: no hay nada que archivar"])
    if len(cuerpo.encode("utf-8")) > MAX_BYTES:
        raise ErrorDatos([f"el texto pasa de {MAX_BYTES // 1024} KB: archiva solo el texto "
                          "principal del artículo"])
    destino = ruta_copia(raiz, url)
    if destino.is_file():
        try:
            previa = leer_copia(raiz, url)
        except CopiaAlterada as e:
            raise ErrorDatos([f"ya hay una copia inválida ({e}); no se sobrescribe: avisa a la "
                              "persona dueña, que es la única que la revisa o la borra"]) from None
        if previa.cuerpo == cuerpo:
            return f"ya existe una copia idéntica ({destino.name}); no se cambió nada"
        raise ErrorDatos([f"ya hay una copia de esa URL con otro texto ({destino.name}); no se "
                          "sobrescribe ni la borras tú: dilo en el informe, solo la persona dueña "
                          "puede borrarla"])
    tope = _tope_mensual(raiz)
    mes = f"{hoy:%Y-%m}"
    este_mes = sum(1 for c in copias_validas(raiz).values() if c.fecha_descarga[:7] == mes)
    if este_mes >= tope:
        raise ErrorDatos([f"se llegó al tope de {tope} copias de {mes} (tope_copias_mes en "
                          "config/pais.json): solo la persona dueña lo sube; la fila queda "
                          "sin_dato"])
    try:
        guardar(raiz, url, cuerpo, hoy)
    except OSError as e:
        raise ErrorDatos([f"no se pudo escribir la copia: {e.strerror or e}"]) from None
    return f"copia archivada: datos/fuentes/{destino.name} ({este_mes + 1} de {tope} en {mes})"


def _leer_texto(raiz: Path, origen: str, entrada: TextIO) -> str:
    """El texto, leído como bytes (de stdin con `.buffer`) y decodificado en UTF-8 estricto."""
    try:
        if origen == "-":
            crudo = getattr(entrada, "buffer", None)
            datos = crudo.read() if crudo is not None else entrada.read().encode("utf-8")
        else:
            datos = (raiz / origen).read_bytes()
        return datos.decode("utf-8")
    except UnicodeDecodeError:
        raise ErrorDatos([f"{'stdin' if origen == '-' else origen}: el texto debe estar en "
                          "UTF-8"]) from None
    except OSError as e:
        raise ErrorDatos([f"no se pudo leer {origen}: {e.strerror or e}"]) from None


def ejecutar(raiz: Path, url: str, texto: str, hoy: date, sesion: Sesion,
             entrada: TextIO, out: TextIO, err: TextIO) -> int:
    """`archivar-fuente`: mensaje en `out`; errores en `err` y código 1."""
    try:
        mensaje = archivar(raiz, url, _leer_texto(Path(raiz), texto, entrada), hoy, sesion)
    except ErrorDatos as e:
        for error in e.errores:
            print(f"ACERA: {error}", file=err)
        return 1
    print(mensaje, file=out)
    return 0


def filas_con_copia(raiz: Path, publicos: list[Dato]) -> tuple[
        dict[str, list[Dato]], dict[str, tuple[list[Dato], str]]]:
    """(con_copia, alteradas) de las filas públicas confirmadas cuya fuente tiene un archivo de
    copia en `datos/fuentes/`: url -> filas si la copia es válida; url -> (filas, motivo) si no.

    Es lo que el resumen del PR da a revisar a mano. Se calcula sin red: solo dice que la fila
    tiene copia archivada, no que se haya verificado contra ella.
    """
    por_url: dict[str, list[Dato]] = {}
    for d in publicos:
        if d.estado == "confirmado" and not d.interno and d.tipo_fuente != "inferencia":
            por_url.setdefault(d.fuente_url, []).append(d)
    con_copia: dict[str, list[Dato]] = {}
    alteradas: dict[str, tuple[list[Dato], str]] = {}
    for url, filas in por_url.items():
        try:
            if leer_copia(raiz, url) is not None:
                con_copia[url] = filas
        except CopiaAlterada as e:
            alteradas[url] = (filas, str(e))
    return con_copia, alteradas
