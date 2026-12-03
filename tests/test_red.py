"""Acceso respetuoso a la web: robots.txt, bloqueos, redirecciones, límites y direcciones prohibidas.

Todo corre contra un servidor local (`servidor_local`) o contra respuestas simuladas; ninguna
prueba sale a internet ni espera de verdad (`pausa` se inyecta).
"""
import shutil
import socket
import subprocess

import pytest
from servidor_local import Servidor, html

from acera import red
from acera.red import (AGENTE, Descarga, Sesion, descargar, permitido, titular_de_html,
                       titular_de_markdown)

ROBOTS_ABIERTO = (404, {}, b"")


def sesion(**kw) -> Sesion:
    kw.setdefault("permitir_local", True)
    kw.setdefault("pausa", lambda s: None)
    return Sesion(**kw)


# --- permitido (función pura) ------------------------------------------------


def test_permitido_respeta_disallow_para_nuestro_agente():
    robots = "User-agent: *\nDisallow: /privado\n"
    assert permitido("https://x.cl/noticias/a", AGENTE, robots)
    assert not permitido("https://x.cl/privado/a", AGENTE, robots)


def test_permitido_regla_especifica_del_agente_y_robots_vacio():
    robots = "User-agent: ACERA-Dashboard\nDisallow: /\n\nUser-agent: *\nDisallow:\n"
    assert not permitido("https://x.cl/a", AGENTE, robots)
    assert permitido("https://x.cl/a", AGENTE, "")
    assert not permitido("https://x.cl/a", AGENTE, "User-agent: *\nDisallow: /\n")


# --- robots.txt ----------------------------------------------------------------


def test_robots_disallow_no_descarga():
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /nota", "text/plain"),
                   "/nota": html("<p>hola</p>")}) as srv:
        d = sesion().descargar(srv.url("/nota"))
    assert d.texto is None and d.detenido is False
    assert "robots" in d.motivo
    assert srv.rutas_pedidas == ["/robots.txt"]


@pytest.mark.parametrize("estado", [401, 403, 429, 500, 503])
def test_robots_con_error_no_descarga_nada_del_host(estado):
    with Servidor({"/robots.txt": (estado, {}, b"x"), "/nota": html("<p>hola</p>"),
                   "/otra": html("<p>otra</p>")}) as srv:
        s = sesion()
        d = s.descargar(srv.url("/nota"))
        d2 = s.descargar(srv.url("/otra"))
    assert d.texto is None and d.detenido is True and "robots" in d.motivo
    assert d2.texto is None and d2.detenido is True
    assert srv.rutas_pedidas == ["/robots.txt"]  # ni reintenta robots ni baja la página


def test_robots_404_permite():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": html("<p>hola mundo</p>")}) as srv:
        d = sesion().descargar(srv.url("/nota"))
    assert d.estado == 200 and d.texto == "hola mundo" and d.detenido is False
    assert srv.rutas_pedidas == ["/robots.txt", "/nota"]


def test_robots_error_de_red_no_descarga():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]  # al cerrar, nadie escucha ahí
    d = sesion().descargar(f"http://127.0.0.1:{puerto}/nota")
    assert d.texto is None and d.detenido is True and "robots" in d.motivo


def test_robots_se_lee_una_vez_por_host_y_con_el_mismo_agente():
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /no", "text/plain"),
                   "/a": html("<p>a</p>"), "/b": html("<p>b</p>"),
                   "/no": html("<p>no</p>")}) as srv:
        s = sesion()
        s.descargar(srv.url("/a"))
        s.descargar(srv.url("/b"))
        s.descargar(srv.url("/no"))
    assert srv.rutas_pedidas == ["/robots.txt", "/a", "/b"]
    assert srv.peticiones[0][1]["User-Agent"] == AGENTE


# --- bloqueos en la página ------------------------------------------------------


@pytest.mark.parametrize("estado", [401, 403, 429])
def test_bloqueo_detiene_sin_reintento_ni_mas_peticiones_al_host(estado):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": (estado, {}, b"no"),
                   "/otra": html("<p>otra</p>")}) as srv:
        s = sesion()
        d = s.descargar(srv.url("/nota"))
        d2 = s.descargar(srv.url("/otra"))
    assert d.estado == estado and d.texto is None and d.detenido is True
    assert srv.rutas_pedidas == ["/robots.txt", "/nota"]  # exactamente una petición a la página
    assert d2.detenido is True and d2.texto is None


def test_otros_errores_http_no_detienen():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO}) as srv:
        d = sesion().descargar(srv.url("/falta"))
    assert d.estado == 404 and d.texto is None and d.detenido is False


# --- redirecciones --------------------------------------------------------------


def test_redireccion_se_sigue_y_url_final_es_la_del_destino():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/viejo": (301, {"Location": "{base}/nuevo"}, b""),
                   "/nuevo": html("<p>destino</p>")}) as srv:
        d = sesion().descargar(srv.url("/viejo"))
    assert d.texto == "destino" and d.url_final == srv.url("/nuevo")


def test_redireccion_a_ruta_prohibida_por_robots_del_destino():
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /privado", "text/plain"),
                   "/viejo": (302, {"Location": "/privado"}, b""),
                   "/privado": html("<p>secreto</p>")}) as srv:
        d = sesion().descargar(srv.url("/viejo"))
    assert d.texto is None and "robots" in d.motivo
    assert "/privado" not in srv.rutas_pedidas


def test_bucle_de_redirecciones_termina_con_motivo_claro():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/a": (302, {"Location": "/b"}, b""),
                   "/b": (302, {"Location": "/a"}, b"")}) as srv:
        d = sesion().descargar(srv.url("/a"))
    assert d.texto is None and d.detenido is False and "bucle" in d.motivo
    assert srv.rutas_pedidas == ["/robots.txt", "/a", "/b"]


def test_demasiadas_redirecciones():
    rutas = {"/robots.txt": ROBOTS_ABIERTO}
    rutas.update({f"/{i}": (302, {"Location": f"/{i + 1}"}, b"") for i in range(10)})
    with Servidor(rutas) as srv:
        d = sesion().descargar(srv.url("/0"))
    assert d.texto is None and "demasiadas redirecciones" in d.motivo
    assert srv.rutas_pedidas == ["/robots.txt", "/0", "/1", "/2", "/3"]  # 3 saltos y se para


def test_redireccion_a_esquema_o_host_prohibido_se_rechaza():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/f": (302, {"Location": "file:///etc/passwd"}, b"")}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is None and "esquema" in d.motivo

    # destino privado desde un host "público": solo se pide la primera página
    llamadas = []

    def pedir(url):
        llamadas.append(url)
        if url.endswith("/robots.txt"):
            return 404, {}, b""
        return 302, {"location": "http://169.254.169.254/latest/meta-data/"}, b""

    s = Sesion(pausa=lambda s: None)
    s._resolver = lambda host, puerto: ["93.184.216.34"]
    s._pedir = pedir
    d = s.descargar("http://publico.example/x")
    assert d.texto is None and "no permitido" in d.motivo
    assert llamadas == ["http://publico.example/robots.txt", "http://publico.example/x"]


# --- límites y contenido -----------------------------------------------------------


@pytest.mark.parametrize("tipo", ["image/png", "application/octet-stream", "application/zip"])
def test_tipo_no_soportado_devuelve_texto_none(tipo):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/f": (200, {"Content-Type": tipo}, b"%PDF-")}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.estado == 200 and d.texto is None and d.detenido is False
    assert "tipo no soportado" in d.motivo


def test_sin_content_type_no_se_acepta():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/f": (200, {}, b"hola")}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is None and "tipo no soportado" in d.motivo


def test_text_plain_y_xhtml_se_aceptan():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/t": html("línea 1\n\nlínea   2", "text/plain; charset=utf-8"),
                   "/x": html("<html><body><p>xhtml</p></body></html>",
                              "application/xhtml+xml")}) as srv:
        s = sesion()
        assert s.descargar(srv.url("/t")).texto == "línea 1 línea 2"
        assert s.descargar(srv.url("/x")).texto == "xhtml"


def test_cuerpo_mayor_a_2_mb_se_trunca():
    grande = "a" * (3 * 1024 * 1024)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/g": html(grande, "text/plain")}) as srv:
        d = sesion().descargar(srv.url("/g"))
    assert d.estado == 200 and d.texto is not None
    assert len(d.texto) == 2 * 1024 * 1024
    assert "truncado" in d.motivo


def test_charset_de_la_cabecera_de_la_meta_y_con_reemplazo():
    latin = "<p>año con ñ</p>".encode("latin-1")
    meta = '<html><head><meta charset="iso-8859-1"></head><body>año</body></html>'.encode("latin-1")
    roto = b"<p>a\xffb</p>"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/h": (200, {"Content-Type": "text/html; charset=ISO-8859-1"}, latin),
                   "/m": (200, {"Content-Type": "text/html"}, meta),
                   "/r": (200, {"Content-Type": "text/html"}, roto)}) as srv:
        s = sesion()
        assert s.descargar(srv.url("/h")).texto == "año con ñ"
        assert s.descargar(srv.url("/m")).texto == "año"
        assert s.descargar(srv.url("/r")).texto == "a�b"


def test_html_ignora_script_style_noscript_y_comentarios():
    pagina = ("<html><head><style>.x{color:red}</style><script>var secreto = 1;</script></head>"
              "<body><!-- comentario oculto --><h1>Título</h1><noscript>activa JS</noscript>"
              "<p>Primer\n   párrafo</p><p>Segundo</p></body></html>")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/p": html(pagina)}) as srv:
        d = sesion().descargar(srv.url("/p"))
    assert d.texto == "Título Primer párrafo Segundo"


def test_error_de_red_en_la_pagina_no_detiene():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/ya": html("<p>ya</p>")}) as srv:
        s = sesion()
        s.descargar(srv.url("/ya"))  # deja robots en caché
        url = srv.url("/otra")
    d = s.descargar(url)  # el servidor ya no escucha
    assert d.estado is None and d.texto is None and d.detenido is False
    assert "error de red" in d.motivo


# --- cabeceras, cookies y cortesía -----------------------------------------------------


def test_user_agent_honesto_y_sin_otras_cabeceras_personalizadas():
    assert AGENTE == "ACERA-Dashboard/1.0 (investigación de mercado BESS)"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html("<p>hola</p>")}) as srv:
        sesion().descargar(srv.url("/n"))
    assert len(srv.peticiones) == 2
    for _, cab in srv.peticiones:
        assert cab["User-Agent"] == AGENTE
        assert set(cab) <= {"Host", "User-Agent", "Accept-Encoding", "Connection"}
        assert "Cookie" not in cab and "Referer" not in cab


def test_no_guarda_cookies():
    with Servidor({"/robots.txt": (404, {"Set-Cookie": "a=1"}, b""),
                   "/n": (200, {"Content-Type": "text/plain", "Set-Cookie": "b=2"}, b"x"),
                   "/m": (200, {"Content-Type": "text/plain"}, b"y")}) as srv:
        s = sesion()
        s.descargar(srv.url("/n"))
        s.descargar(srv.url("/m"))
    assert all("Cookie" not in cab for _, cab in srv.peticiones)


def test_un_segundo_entre_peticiones_al_mismo_host_usa_la_pausa_inyectada():
    esperas = []
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/a": html("<p>a</p>"),
                   "/b": html("<p>b</p>")}) as srv:
        s = sesion(pausa=esperas.append, reloj=lambda: 100.0)
        s.descargar(srv.url("/a"))
        assert esperas == [1.0]  # robots, luego 1 s antes de la página
        s.descargar(srv.url("/b"))
    assert esperas == [1.0, 1.0]


def test_la_pausa_descuenta_el_tiempo_ya_transcurrido():
    esperas, ahora = [], [0.0]
    s = sesion(pausa=esperas.append, reloj=lambda: ahora[0])
    s._esperar("h:1")  # primera vez: no espera
    s._marcar("h:1")
    ahora[0] = 0.4
    s._esperar("h:1")
    ahora[0] = 5.0
    s._esperar("h:1")
    s._esperar("otro:1")
    assert esperas == [pytest.approx(0.6)]


# --- direcciones prohibidas ----------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/x", "gopher://example.com/", "javascript:alert(1)",
    "//example.com/x", "example.com/x", "",
])
def test_esquemas_no_http_se_rechazan(url):
    d = Sesion(pausa=lambda s: None).descargar(url)
    assert d.texto is None and d.estado is None and d.detenido is False
    assert "esquema" in d.motivo or "URL" in d.motivo


@pytest.mark.parametrize("url", [
    "http://localhost/x", "http://LOCALHOST:8080/x", "http://foo.localhost/x",
    "http://127.0.0.1/x", "http://127.1.2.3/x", "http://0.0.0.0/x",
    "http://10.0.0.1/x", "http://172.16.5.4/x", "http://192.168.1.1/x",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/x",
    "http://224.0.0.1/x", "http://240.0.0.1/x", "http://2130706433/x",
    "http://[::1]/x", "http://[fe80::1]/x", "http://[fc00::1]/x", "http://[ff02::1]/x",
    "http://[::ffff:127.0.0.1]/x", "http://[::ffff:10.0.0.1]/x", "http://[::]/x",
    "https://127.0.0.1/x",
])
def test_hosts_locales_privados_y_reservados_se_rechazan_sin_conectar(url, monkeypatch):
    def prohibido(*a, **k):
        raise AssertionError("no debe conectarse")

    monkeypatch.setattr(red.urllib.request.OpenerDirector, "open", prohibido)
    d = Sesion(pausa=lambda s: None).descargar(url)
    assert d.texto is None and d.estado is None and d.detenido is False
    assert "no permitido" in d.motivo


def test_dns_que_resuelve_a_privada_o_mixta_o_falla_se_rechaza(monkeypatch):
    respuestas = {
        "interno.example": ["10.0.0.5"],
        "mixto.example": ["93.184.216.34", "127.0.0.1"],
        "metadatos.example": ["169.254.169.254"],
        "v6.example": ["fd00::1"],
    }

    def getaddrinfo(host, puerto, *a, **k):
        if host not in respuestas:
            raise socket.gaierror("no resuelve")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, puerto)) for ip in respuestas[host]]

    monkeypatch.setattr(red.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(red.urllib.request.OpenerDirector, "open",
                        lambda *a, **k: pytest.fail("no debe conectarse"))
    s = Sesion(pausa=lambda s: None)
    for host in [*respuestas, "inexistente.example"]:
        d = s.descargar(f"http://{host}/x")
        assert d.texto is None and "no permitido" in d.motivo, host


def test_permitir_local_solo_afloja_el_host_no_el_esquema():
    d = sesion().descargar("file:///etc/passwd")
    assert d.texto is None and "esquema" in d.motivo


# --- función de conveniencia ------------------------------------------------------------------


def test_descargar_funcion_y_tipo_de_resultado():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html("<p>hola</p>")}) as srv:
        d = descargar(srv.url("/n"), permitir_local=True, pausa=lambda s: None)
    assert isinstance(d, Descarga)
    assert (d.estado, d.texto, d.detenido, d.url_final) == (200, "hola", False, srv.url("/n"))
    assert isinstance(d.motivo, str)


def test_redireccion_a_otro_host_revalida_su_robots():
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /dest", "text/plain"),
                   "/dest": html("<p>secreto</p>")}) as destino, \
            Servidor({"/robots.txt": ROBOTS_ABIERTO}) as origen:
        origen._srv.rutas["/r"] = (302, {"Location": destino.url("/dest")}, b"")
        d = sesion().descargar(origen.url("/r"))
        assert d.texto is None and "robots" in d.motivo and d.detenido is False
        assert destino.rutas_pedidas == ["/robots.txt"]
    with Servidor({"/robots.txt": (403, {}, b""), "/dest": html("<p>x</p>")}) as destino, \
            Servidor({"/robots.txt": ROBOTS_ABIERTO}) as origen:
        origen._srv.rutas["/r"] = (302, {"Location": destino.url("/dest")}, b"")
        d = sesion().descargar(origen.url("/r"))
        assert d.texto is None and d.detenido is True
        assert destino.rutas_pedidas == ["/robots.txt"]


def test_timeout_de_15_segundos_y_limites(monkeypatch):
    assert (red.TIMEOUT, red.MAX_BYTES, red.MAX_REDIRECCIONES, red.PAUSA_MIN) == (
        15, 2 * 1024 * 1024, 3, 1.0)
    vistos = []

    class Falso:
        status = 200
        headers = {"Content-Type": "text/plain"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b""

    def abrir(self, req, timeout=None, **kw):
        vistos.append(timeout)
        return Falso()

    monkeypatch.setattr(red.urllib.request.OpenerDirector, "open", abrir)
    sesion().descargar("http://127.0.0.1:9/x")
    assert vistos == [15, 15]  # robots y página


def test_permitido_ignora_la_marca_bom_al_inicio_de_robots():
    assert not permitido("https://x.cl/a", AGENTE, "﻿User-agent: *\nDisallow: /\n")
    assert not permitido("https://x.cl/a", AGENTE, "﻿User-agent: *\nDisallow: /a\n")


def test_robots_con_bom_utf8_se_obedece_y_no_se_baja_la_pagina():
    robots = b"\xef\xbb\xbfUser-agent: *\nDisallow: /\n"
    with Servidor({"/robots.txt": (200, {"Content-Type": "text/plain"}, robots),
                   "/nota": html("<p>hola</p>")}) as srv:
        d = sesion().descargar(srv.url("/nota"))
    assert d.texto is None and "robots" in d.motivo
    assert srv.rutas_pedidas == ["/robots.txt"]


# --- B4: Crawl-delay y clave de host normalizada ------------------------------------------------


def robots(delay: str) -> tuple:
    return 200, {"Content-Type": "text/plain"}, f"User-agent: *\nCrawl-delay: {delay}\n"


@pytest.mark.parametrize("delay,esperado", [("5", 5.0), ("0", 1.0), ("1", 1.0), ("100", 30.0),
                                            ("30", 30.0), ("abc", 1.0)])
def test_la_pausa_respeta_el_crawl_delay_con_minimo_1_y_tope_30(delay, esperado):
    esperas = []
    with Servidor({"/robots.txt": robots(delay), "/a": html("<p>a</p>"),
                   "/b": html("<p>b</p>")}) as srv:
        s = sesion(pausa=esperas.append, reloj=lambda: 100.0)
        s.descargar(srv.url("/a"))
        s.descargar(srv.url("/b"))
    assert esperas == [esperado, esperado]


def test_el_crawl_delay_de_nuestro_agente_manda_sobre_el_general():
    texto = (f"User-agent: otro\nCrawl-delay: 20\n\nUser-agent: {AGENTE.split('/')[0]}\n"
             "Crawl-delay: 3\n")
    assert red.pausa_robots(texto) == 3.0
    assert red.pausa_robots("") == 1.0 and red.pausa_robots("User-agent: *\nDisallow: /x\n") == 1.0


def test_sin_crawl_delay_la_pausa_sigue_siendo_1_s():
    esperas = []
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/a": html("<p>a</p>")}) as srv:
        sesion(pausa=esperas.append, reloj=lambda: 100.0).descargar(srv.url("/a"))
    assert esperas == [1.0]


def test_la_clave_de_host_ignora_mayusculas_punto_final_y_puerto_por_defecto():
    base = red.clave_host("https://example.com/x")
    assert base == ("example.com", 443)
    for url in ("https://EXAMPLE.com./y", "https://example.com:443/z", "https://Example.COM.:443/"):
        assert red.clave_host(url) == base, url
    assert red.clave_host("http://example.com/") == ("example.com", 80)
    assert red.clave_host("http://example.com:8080/") != red.clave_host("http://example.com/")
    assert red.clave_host("https://example.com/") != red.clave_host("http://example.com/")


def test_un_bloqueo_se_recuerda_aunque_el_host_se_escriba_distinto():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/a": (403, {}, b"no")}) as srv:
        puerto = srv.base.rsplit(":", 1)[1]
        s = sesion()
        assert s.descargar(f"http://localhost:{puerto}/a").detenido is True
        otra = s.descargar(f"http://LOCALHOST.:{puerto}/b")
        assert otra.detenido is True and otra.texto is None
    assert [r for r in srv.rutas_pedidas if r != "/robots.txt"] == ["/a"]


def test_la_pausa_se_cuenta_por_host_normalizado():
    esperas, ahora = [], [100.0]
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/a": html("<p>a</p>"),
                   "/b": html("<p>b</p>")}) as srv:
        puerto = srv.base.rsplit(":", 1)[1]
        s = sesion(pausa=esperas.append, reloj=lambda: ahora[0])
        s.descargar(f"http://localhost:{puerto}/a")
        n = len(esperas)
        s.descargar(f"http://LOCALHOST.:{puerto}/b")
    assert len(esperas) > n  # la segunda petición esperó: es el mismo host


def test_comprobar_url_es_la_misma_validacion_que_usa_descargar(monkeypatch):
    """`comprobar_url` (la usa `archivar-fuente`) da el motivo sin conectar; None si es válida."""
    monkeypatch.setattr(red.socket, "getaddrinfo", lambda host, puerto, *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", puerto))])
    s = Sesion(pausa=lambda s: None)
    assert s.comprobar_url("https://x.cl/a") is None
    assert "no pública" in s.comprobar_url("https://10.0.0.1/a")
    assert "no permitido" in s.comprobar_url("https://localhost/a")
    assert "credenciales" in s.comprobar_url("https://u:p@x.cl/a")
    assert "esquema" in s.comprobar_url("ftp://x.cl/a")


# --- Descarga.por_robots: la única causa que habilita una copia archivada ---------------------------


def por_robots(rutas: dict, ruta: str = "/n", **kw):
    with Servidor(rutas) as srv:
        s = sesion(**kw)
        d = s.descargar(srv.url(ruta))
        return d, s, srv


def test_robots_que_prohibe_la_url_es_por_robots():
    d, _, srv = por_robots({"/robots.txt": html("User-agent: *\nDisallow: /n", "text/plain"),
                            "/n": html("<p>x</p>")})
    assert d.por_robots is True and d.texto is None and "robots.txt prohíbe" in d.motivo
    assert srv.rutas_pedidas == ["/robots.txt"]


@pytest.mark.parametrize("estado", [401, 403, 429, 400, 451])
def test_robots_ilegible_por_http_4xx_es_por_robots_tambien_para_el_resto_del_host(estado):
    with Servidor({"/robots.txt": (estado, {}, b"no"), "/n": html("<p>x</p>"),
                   "/m": html("<p>y</p>")}) as srv:
        s = sesion()
        d1, d2 = s.descargar(srv.url("/n")), s.descargar(srv.url("/m"))
    assert d1.por_robots is True and d1.detenido is True
    assert d2.por_robots is True and d2.detenido is True  # host detenido: misma causa
    assert srv.rutas_pedidas == ["/robots.txt"]


@pytest.mark.parametrize("rutas", [
    {"/robots.txt": (500, {}, b"x"), "/n": html("<p>x</p>")},  # 5xx del robots
    {"/robots.txt": (503, {}, b"x"), "/n": html("<p>x</p>")},
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (403, {}, b"no")},  # 403 de la PÁGINA
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (401, {}, b"no")},
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (429, {}, b"no")},
    {"/robots.txt": ROBOTS_ABIERTO},  # 404 de la página
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (500, {}, b"x")},
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (200, {"Content-Type": "image/png"}, b"x")},
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (302, {"Location": "{base}/n"}, b"")},  # bucle
    {"/robots.txt": ROBOTS_ABIERTO, "/n": (302, {}, b"")},  # redirección sin destino
])
def test_ninguna_otra_causa_es_por_robots(rutas):
    d, _, _ = por_robots(rutas)
    assert d.texto is None and d.por_robots is False


def test_un_403_de_la_pagina_no_convierte_en_por_robots_al_resto_del_host():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": (403, {}, b"no"),
                   "/m": html("<p>y</p>")}) as srv:
        s = sesion()
        d1, d2 = s.descargar(srv.url("/n")), s.descargar(srv.url("/m"))
    assert d1.detenido and d2.detenido  # se para en ese host...
    assert d1.por_robots is False and d2.por_robots is False  # ...pero no por robots


def test_error_de_red_y_robots_inalcanzable_no_son_por_robots():
    with Servidor({}) as srv:
        url = srv.url("/n")
    d = sesion().descargar(url)  # el servidor ya no existe
    assert d.texto is None and d.por_robots is False and d.detenido is True


def test_dns_que_no_resuelve_no_es_por_robots(monkeypatch):
    def getaddrinfo(*a, **k):
        raise socket.gaierror("no resuelve")
    monkeypatch.setattr(red.socket, "getaddrinfo", getaddrinfo)
    d = Sesion(pausa=lambda s: None).descargar("https://noticias.example/n")
    assert d.texto is None and d.por_robots is False and "no resuelve" in d.motivo


def test_redireccion_a_una_url_que_robots_prohibe_es_por_robots():
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /privado", "text/plain"),
                   "/n": (302, {"Location": "{base}/privado"}, b""),
                   "/privado": html("<p>x</p>")}) as srv:
        d = sesion().descargar(srv.url("/n"))
    assert d.por_robots is True and "/privado" in d.url_final


def test_descarga_buena_no_es_por_robots():
    d, _, _ = por_robots({"/robots.txt": ROBOTS_ABIERTO, "/n": html("<p>hola</p>")})
    assert d.texto == "hola" and d.por_robots is False


# --- titular de la página ----------------------------------------------------------


def test_titular_de_html_prefiere_h1_y_cae_en_title():
    con_h1 = ("<html><head><title>Transelec y Clou firman acuerdo | Sitio</title></head><body>"
              "<h1>Transelec  y <em>Clou</em>\n firman acuerdo</h1></body></html>")
    assert titular_de_html(con_h1) == "Transelec y Clou firman acuerdo"
    assert titular_de_html("<title>Sitio |\n Nota</title><p>x</p>") == "Sitio | Nota"
    assert titular_de_html("<p>sin titular</p>") == ""


def test_titular_de_html_ignora_h1_de_logo():
    html = ("<html><head><title>Clou suministrará baterías a Colbún | Diario Energía</title></head>"
            "<body><header><h1>Diario Energía</h1></header>"
            "<h2>Clou suministrará baterías a Colbún</h2></body></html>")
    assert titular_de_html(html) == "Clou suministrará baterías a Colbún"
    otro = ("<title>Clou suministrará baterías a Colbún - Diario</title>"
            "<h1>Clou suministrará baterías a Colbún</h1>")
    assert titular_de_html(otro) == "Clou suministrará baterías a Colbún"


def test_titular_de_html_h1_largo_gana_a_title_de_sitio():
    assert titular_de_html("<title>Diario Energía</title>"
                           "<h1>Clou suministrará baterías a Colbún</h1>"
                           ) == "Clou suministrará baterías a Colbún"
    nota = "Sungrow suministrará baterías a Kimal BESS"
    assert titular_de_html(f"<title>Reporte Minero | {nota}</title><h1>{nota}</h1>") == nota


def test_titular_de_html_h1_de_logo_largo_cede_al_segmento_mas_largo_del_title():
    html = ("<title>Titular largo de la nota aquí | Sitio</title>"
            "<h1>Reporte Minero y Energético Noticias</h1>")
    assert titular_de_html(html) == "Titular largo de la nota aquí"


def test_descarga_trae_titular():
    pagina = ("<html><head><title>Transelec y Clou firman acuerdo | Sitio</title></head><body>"
              "<h1>Transelec y Clou firman acuerdo</h1><p>texto</p></body></html>")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/p": html(pagina),
                   "/t": html("# Titular\ncuerpo", "text/plain")}) as srv:
        s = sesion()
        assert s.descargar(srv.url("/p")).titular == "Transelec y Clou firman acuerdo"
        assert s.descargar(srv.url("/t")).titular == ""


def test_titular_de_markdown():
    assert titular_de_markdown("intro\n# Titular\ncuerpo") == "Titular"
    assert titular_de_markdown("intro\n## Sub\n#sin espacio") == ""


# --- PDF con pdftotext --------------------------------------------------------------

requiere_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None,
                                        reason="pdftotext no instalado")


def pdf_minimo(texto: str) -> bytes:
    """PDF de una página con `texto`, hecho a mano (xref con desplazamientos reales)."""
    flujo = f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return out


@requiere_pdftotext
def test_pdf_se_descarga_como_texto():
    pdf = pdf_minimo("Tabla de equipos BESS Sungrow PowerTitan")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/f": (200, {"Content-Type": "application/pdf"}, pdf)}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is not None and "Sungrow PowerTitan" in d.texto
    assert d.titular == ""


@requiere_pdftotext
def test_pdf_ilegible_da_motivo():
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/f": (200, {"Content-Type": "application/pdf"}, b"no es un pdf")}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is None and "PDF ilegible" in d.motivo


def test_pdf_sin_pdftotext_da_motivo(monkeypatch):
    def sin_binario(*a, **k):
        raise FileNotFoundError("pdftotext")
    monkeypatch.setattr(subprocess, "run", sin_binario)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/f": (200, {"Content-Type": "application/pdf"}, b"%PDF-1.4")}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is None and "pdftotext no disponible" in d.motivo


def test_html_sigue_con_tope_de_2_mb():
    cuerpo = b"<p>" + b"a" * (red.MAX_BYTES + 100) + b"</p>"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/f": html(cuerpo.decode())}) as srv:
        d = sesion().descargar(srv.url("/f"))
    assert d.texto is not None and "truncado a 2 MB" in d.motivo
    assert len(d.texto) <= red.MAX_BYTES
