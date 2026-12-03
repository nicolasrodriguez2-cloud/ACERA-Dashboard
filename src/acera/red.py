"""Descarga respetuosa de páginas web, con la biblioteca estándar.

Reglas: User-Agent honesto y ninguna otra cabecera inventada, sin cookies; solo http/https y
nunca hacia direcciones locales, privadas o reservadas; se lee `robots.txt` una vez por host
(si no se puede leer, no se baja nada de ese host); ante 401/403/429 se para sin reintentar y no
se vuelve a pedir nada a ese host; un intento por URL; al menos 1 s entre peticiones al mismo
host (o el `Crawl-delay` de su robots.txt si es mayor, con tope de 30 s); timeout de 15 s;
máximo 2 MB (10 MB para PDF, leído con pdftotext); solo texto. Nunca se evade un bloqueo. La pausa y la parada se llevan por
(host sin punto final, puerto efectivo), no por el texto de la URL.
"""
import codecs
import http.client
import ipaddress
import re
import socket
import subprocess
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

AGENTE = "ACERA-Dashboard/1.0 (investigación de mercado BESS)"
TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
MAX_BYTES_PDF = 10 * 1024 * 1024  # solo para application/pdf
MAX_REDIRECCIONES = 3
PAUSA_MIN = 1.0
PAUSA_MAX = 30.0  # tope del Crawl-delay de robots.txt: no bloquea la corrida
TIPO_PDF = "application/pdf"
TIPOS_ACEPTADOS = ("text/html", "text/plain", "application/xhtml+xml")
BLOQUEOS = (401, 403, 429)
REDIRECCIONES = (301, 302, 303, 307, 308)
ROBOTS_AUSENTE = (404, 410)
NAT64 = ipaddress.ip_network("64:ff9b::/96")
INLINE = frozenset({"a", "abbr", "b", "cite", "code", "em", "i", "mark", "small", "span",
                    "strong", "sub", "sup", "u"})


@dataclass
class Descarga:
    estado: int | None  # código HTTP de la última respuesta; None si no hubo petición
    texto: str | None  # texto de la página; None si no se bajó o no es texto
    detenido: bool  # True: bloqueo (401/403/429) o robots ilegible; no se insiste en ese host
    motivo: str  # por qué no hay texto, o "truncado a 2 MB"; "" si todo bien
    url_final: str  # la última URL pedida (o rechazada)
    # True solo si no hay texto porque robots.txt prohíbe la URL o no se pudo leer por un HTTP 4xx
    # del host. Es la única causa que habilita una copia archivada (`fuentes.py`): un 401/403/429
    # de la página, un error de red, un 404 o 5xx, o un tipo no soportado nunca la activan.
    por_robots: bool = False
    titular: str = ""  # <h1> (o <title>) de una página HTML; "" si no es HTML o no lo tiene


def permitido(url: str, agente: str, robots_txt: str) -> bool:
    """¿`robots_txt` deja a `agente` pedir `url`? Función pura."""
    rp = robotparser.RobotFileParser()
    rp.parse(robots_txt.lstrip("\ufeff").splitlines())
    return rp.can_fetch(agente, url)


def _publica(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


def clave_host(url: str) -> tuple[str, int]:
    """(host en minúsculas y sin punto final, puerto efectivo): con esta clave `example.com`,
    `EXAMPLE.com.` y `example.com:443` (https) son el mismo host para parar y pausar."""
    partes = urlsplit(url)
    puerto = partes.port or (443 if partes.scheme == "https" else 80)
    return (partes.hostname or "").rstrip("."), puerto


def pausa_robots(robots_txt: str) -> float:
    """Segundos entre peticiones a un host: el `Crawl-delay` de robots.txt para nuestro agente,
    entre PAUSA_MIN y PAUSA_MAX (el valor que `urllib.robotparser` entiende es entero)."""
    rp = robotparser.RobotFileParser()
    rp.parse(robots_txt.lstrip("\ufeff").splitlines())
    try:
        demora = float(rp.crawl_delay(AGENTE) or 0)
    except (TypeError, ValueError):
        demora = 0.0
    return min(max(demora, PAUSA_MIN), PAUSA_MAX)


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    """Las redirecciones las sigue `Sesion`, que valida cada salto."""

    def redirect_request(self, *args, **kwargs):
        return None


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.trozos: list[str] = []
        self._ocultos = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._ocultos += 1
        elif tag not in INLINE:
            self.trozos.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._ocultos = max(0, self._ocultos - 1)
        elif tag not in INLINE:
            self.trozos.append(" ")

    def handle_data(self, data):
        if not self._ocultos:
            self.trozos.append(data)


def html_a_texto(html: str) -> str:
    """Texto visible: sin script, style, noscript ni comentarios, con espacios colapsados."""
    extractor = _Extractor()
    extractor.feed(html)
    extractor.close()
    return " ".join("".join(extractor.trozos).split())


class _Titulos(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h1: list[str] | None = None
        self.title: list[str] | None = None
        self._en: str | None = None
        self._ocultos = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._ocultos += 1
        elif tag in ("h1", "title") and self._en is None and getattr(self, tag) is None:
            self._en = tag
            setattr(self, tag, [])

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._ocultos = max(0, self._ocultos - 1)
        elif tag == self._en:
            self._en = None

    def handle_data(self, data):
        if self._en and not self._ocultos:
            getattr(self, self._en).append(data)


def _clave(texto: str) -> str:
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKD", texto.casefold())
                  .encode("ascii", "ignore").decode()).strip()


MIN_PALABRAS_H1 = 4
_SEPARADOR_TITULO = re.compile(r"\s+(?:\||-|–|—|::)\s+")


def titular_de_html(html: str) -> str:
    """Titular de una página HTML, con espacios colapsados; "" si no tiene.

    Candidatos: el `<h1>` y cada segmento de `<title>` (separado por " | ", " - ", " – ", " — ",
    " :: "). El `<h1>` vale si tiene al menos 4 palabras y coincide (uno contiene al otro) con el
    `<title>` o con un segmento, o si ningún segmento es más largo que él; si no coincide con nada
    y el `<title>` trae un segmento más largo y de al menos 4 palabras, el `<h1>` es el logo y
    gana el segmento más largo (los nombres de sitio son cortos). Un `<h1>` de menos de 4
    palabras cede al segmento más largo; sin `<h1>`, el `<title>` entero; sin `<title>`, el `<h1>`."""
    p = _Titulos()
    p.feed(html)
    p.close()
    h1, titulo = ((" ".join("".join(t or []).split())) for t in (p.h1, p.title))
    if not (h1 and titulo):
        return h1 or titulo
    segmentos = [x.strip() for x in _SEPARADOR_TITULO.split(titulo) if x.strip()] or [titulo]
    mayor = max(segmentos, key=lambda x: len(x.split()))
    if len(h1.split()) >= MIN_PALABRAS_H1:
        a = _clave(h1)
        coincide = any(b and a and (a in b or b in a) for b in map(_clave, [titulo, *segmentos]))
        if coincide or len(mayor.split()) < MIN_PALABRAS_H1 or len(mayor.split()) <= len(h1.split()):
            return h1
    return mayor


def titular_de_markdown(texto: str) -> str:
    """Primera línea que empieza con `# `, sin el prefijo; "" si no hay."""
    for linea in texto.splitlines():
        if linea.startswith("# "):
            return linea[2:].strip()
    return ""


def _decodificar(cuerpo: bytes, content_type: str) -> str:
    m = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", content_type, re.I)
    if m is None:
        m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", cuerpo[:4096], re.I)
    if m is not None:
        nombre = m.group(1).decode("ascii") if isinstance(m.group(1), bytes) else m.group(1)
        try:
            codecs.lookup(nombre)
        except LookupError:
            pass
        else:
            return cuerpo.decode(nombre, errors="replace")
    return cuerpo.decode("utf-8", errors="replace")


class Sesion:
    """Una corrida: recuerda robots.txt por host, los hosts detenidos y cuándo se pidió a cada uno.

    `permitir_local` desactiva solo la prohibición de hosts locales y privados (para las pruebas
    contra un servidor local); el esquema http/https y robots.txt se siguen exigiendo.
    `pausa` y `reloj` se inyectan para que las pruebas no esperen de verdad.
    """

    def __init__(self, permitir_local: bool = False,
                 pausa: Callable[[float], None] = time.sleep,
                 reloj: Callable[[], float] = time.monotonic):
        self.permitir_local = permitir_local
        self._pausa = pausa
        self._reloj = reloj
        self._robots: dict[tuple, str | None] = {}  # (esquema, host, puerto) -> robots.txt
        self._detenidos: dict[tuple[str, int], str] = {}  # clave_host -> motivo
        self._robots_vetados: set[tuple[str, int]] = set()  # detenidos por culpa de robots.txt
        self._ultimo: dict[tuple[str, int], float] = {}  # clave_host -> última petición
        self._demora: dict[tuple[str, int], float] = {}  # clave_host -> pausa (Crawl-delay)
        manejadores: list = [_SinRedireccion]
        if permitir_local:  # al servidor local se llega directo, nunca por un proxy
            manejadores.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*manejadores)  # sin manejador de cookies

    # --- validación de la URL ---------------------------------------------------------

    def _resolver(self, host: str, puerto: int) -> list[str]:
        infos = socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
        return [info[4][0] for info in infos]

    def _rechazo(self, url: str) -> str | None:
        """Motivo por el que no se puede pedir `url`, o None."""
        try:
            partes = urlsplit(url)
            host, puerto = partes.hostname, partes.port
        except ValueError:
            return "URL no válida"
        if partes.scheme not in ("http", "https"):
            return f"esquema no permitido: {partes.scheme or '(ninguno)'}"
        if not host:
            return "URL sin host"
        if partes.username is not None or partes.password is not None:
            return "URL con credenciales"
        if self.permitir_local:
            return None
        if host == "localhost" or host.endswith(".localhost"):
            return "host no permitido: localhost"
        try:
            ips = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                direcciones = self._resolver(host, puerto or (443 if partes.scheme == "https" else 80))
                ips = [ipaddress.ip_address(d.split("%")[0]) for d in direcciones]
            except (OSError, ValueError):
                ips = []
            if not ips:
                return f"host no permitido: {host} no resuelve"
        for ip in ips:
            if not _publica(ip):
                return f"host no permitido: {host} apunta a {ip}, una dirección no pública"
        return None

    def comprobar_url(self, url: str) -> str | None:
        """Motivo por el que `url` nunca se pediría (esquema, credenciales, host local o
        privado, DNS que no resuelve), o None. No se conecta a la URL; la usa `archivar-fuente`."""
        return self._rechazo(url)

    # --- peticiones ----------------------------------------------------------------------

    def _esperar(self, host) -> None:
        if host in self._ultimo:
            falta = self._demora.get(host, PAUSA_MIN) - (self._reloj() - self._ultimo[host])
            if falta > 0:
                self._pausa(falta)

    def _marcar(self, host) -> None:
        self._ultimo[host] = self._reloj()

    def _pedir(self, url: str) -> tuple[int, dict[str, str], bytes]:
        """Una petición GET. Devuelve (estado, cabeceras en minúsculas, cuerpo hasta 2 MB + 1)."""
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE}, method="GET")
        try:
            with self._opener.open(req, timeout=TIMEOUT) as r:
                cab = _minusculas(r.headers)
                limite = MAX_BYTES_PDF if _tipo(cab) == TIPO_PDF else MAX_BYTES
                return r.status, cab, r.read(limite + 1)
        except urllib.error.HTTPError as e:  # incluye 3xx, porque no se siguen solas
            try:
                return e.code, _minusculas(e.headers), b""
            finally:
                e.close()
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise OSError(str(e) or type(e).__name__) from None

    def _peticion(self, url: str) -> tuple[int, dict[str, str], bytes]:
        host = clave_host(url)
        self._esperar(host)
        try:
            return self._pedir(url)
        finally:
            self._marcar(host)

    # --- robots.txt --------------------------------------------------------------------------

    def _leer_robots(self, origen: str) -> str | None:
        """Texto de robots.txt ("" si no existe); None si no se pudo leer y el host queda detenido."""
        host = clave_host(origen)

        def falla(motivo: str, por_http_4xx: bool = False) -> None:
            self._detenidos[host] = (f"robots.txt no se pudo leer ({motivo}); "
                                     "no se descarga nada de este host")
            if por_http_4xx:
                self._robots_vetados.add(host)

        url, vistas = f"{origen}/robots.txt", []
        for _ in range(MAX_REDIRECCIONES + 1):
            if url in vistas:
                return falla("bucle de redirecciones")
            vistas.append(url)
            motivo = self._rechazo(url)
            if motivo:
                return falla(motivo)
            try:
                estado, cab, cuerpo = self._peticion(url)
            except OSError as e:
                return falla(f"error de red: {e}")
            if 200 <= estado < 300:
                return cuerpo[:MAX_BYTES].decode("utf-8-sig", errors="replace")
            if estado in ROBOTS_AUSENTE:
                return ""
            if estado in REDIRECCIONES and cab.get("location"):
                url = urljoin(url, cab["location"])
                continue
            return falla(f"HTTP {estado}", por_http_4xx=400 <= estado < 500)
        return falla("demasiadas redirecciones")

    def _bloqueo_previo(self, url: str) -> Descarga | None:
        """Descarga que explica por qué no se pide `url` (rechazo, host detenido o robots)."""
        motivo = self._rechazo(url)
        if motivo:
            return Descarga(None, None, False, motivo, url)
        partes = urlsplit(url)
        host = clave_host(url)
        origen = f"{partes.scheme}://{partes.netloc.lower()}"
        clave_robots = (partes.scheme, *host)
        if host not in self._detenidos and clave_robots not in self._robots:
            self._robots[clave_robots] = self._leer_robots(origen)
            if self._robots[clave_robots] is not None:
                self._demora[host] = pausa_robots(self._robots[clave_robots])
        if host in self._detenidos:
            return Descarga(None, None, True, self._detenidos[host], url,
                            por_robots=host in self._robots_vetados)
        if not permitido(url, AGENTE, self._robots[clave_robots] or ""):
            return Descarga(None, None, False, "robots.txt prohíbe esta URL", url,
                            por_robots=True)
        return None

    # --- descarga ---------------------------------------------------------------------------------

    def descargar(self, url: str) -> Descarga:
        vistas: list[str] = []
        for _ in range(MAX_REDIRECCIONES + 1):
            if url in vistas:
                return Descarga(None, None, False, "bucle de redirecciones", url)
            vistas.append(url)
            previo = self._bloqueo_previo(url)
            if previo is not None:
                return previo
            try:
                estado, cab, cuerpo = self._peticion(url)
            except OSError as e:
                return Descarga(None, None, False, f"error de red: {e}", url)
            if estado in BLOQUEOS:
                motivo = f"HTTP {estado}: se detiene y no se pide nada más a este host"
                self._detenidos[clave_host(url)] = motivo
                return Descarga(estado, None, True, motivo, url)
            if estado in REDIRECCIONES:
                if not cab.get("location"):
                    return Descarga(estado, None, False, "redirección sin destino", url)
                url = urljoin(url, cab["location"])
                continue
            if 200 <= estado < 300:
                return _contenido(estado, cab, cuerpo, url)
            return Descarga(estado, None, False, f"HTTP {estado}", url)
        return Descarga(None, None, False,
                        f"demasiadas redirecciones (máximo {MAX_REDIRECCIONES})", url)


def _minusculas(cabeceras) -> dict[str, str]:
    return {k.lower(): v for k, v in cabeceras.items()}


def _tipo(cab: dict[str, str]) -> str:
    return cab.get("content-type", "").split(";")[0].strip().lower()


def _pdf_a_texto(cuerpo: bytes) -> tuple[str | None, str]:
    """(texto, motivo) de un PDF con `pdftotext -layout`, espacios colapsados."""
    try:
        r = subprocess.run(["pdftotext", "-layout", "-", "-"], input=cuerpo,
                           capture_output=True, timeout=60)
    except FileNotFoundError:
        return None, "pdftotext no disponible"
    except (OSError, subprocess.SubprocessError):
        return None, "PDF ilegible"
    if r.returncode != 0:
        return None, "PDF ilegible"
    return " ".join(r.stdout.decode("utf-8", errors="replace").split()), ""


def _contenido(estado: int, cab: dict[str, str], cuerpo: bytes, url: str) -> Descarga:
    content_type = cab.get("content-type", "")
    tipo = _tipo(cab)
    if tipo == TIPO_PDF:
        if len(cuerpo) > MAX_BYTES_PDF:
            return Descarga(estado, None, False, "PDF de más de 10 MB", url)
        texto, motivo = _pdf_a_texto(cuerpo)
        return Descarga(estado, texto, False, motivo, url, titular="")
    if tipo not in TIPOS_ACEPTADOS:
        return Descarga(estado, None, False,
                        f"tipo no soportado: {tipo or 'sin Content-Type'}", url)
    truncado = len(cuerpo) > MAX_BYTES
    texto = _decodificar(cuerpo[:MAX_BYTES], content_type)
    titular = "" if tipo == "text/plain" else titular_de_html(texto)
    texto = " ".join(texto.split()) if tipo == "text/plain" else html_a_texto(texto)
    return Descarga(estado, texto, False, "truncado a 2 MB" if truncado else "", url,
                    titular=titular)


def descargar(url: str, sesion: Sesion | None = None, *, permitir_local: bool = False,
              pausa: Callable[[float], None] = time.sleep,
              reloj: Callable[[], float] = time.monotonic) -> Descarga:
    """Descarga `url` con todas las reglas. Con una `sesion` compartida, robots.txt se lee una
    sola vez por host y un host detenido sigue detenido; sin ella, cada llamada es una corrida."""
    return (sesion or Sesion(permitir_local, pausa, reloj)).descargar(url)
