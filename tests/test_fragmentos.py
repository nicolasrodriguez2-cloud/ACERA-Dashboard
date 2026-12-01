"""Fragmentos: coincidencia normalizada, ventanas de ~300 caracteres y el subcomando `fragmentos`."""
import io
import json
from pathlib import Path

import pytest
from servidor_local import Servidor, html

from acera.cli import main
from acera.fragmentos import Documento, fragmentos, fragmentos_de_proyecto
from acera.normalizar import Alias
from acera.red import Sesion

RELLENO = "texto de relleno sin importancia para la prueba " * 12  # ~570 caracteres
ROBOTS_ABIERTO = (404, {}, b"")


def sesion_local() -> Sesion:
    return Sesion(permitir_local=True, pausa=lambda s: None)


# --- fragmentos(texto, nombres, ancho) -----------------------------------------------


def test_fragmentos_300_caracteres_y_coincidencia_normalizada():
    texto = f"{RELLENO} El proyecto ÑUBLE BESS, de Colbún S.A., usará baterías BYD. {RELLENO}"
    res = fragmentos(texto, ["Ñuble Bess"])
    assert len(res) == 1
    assert "ÑUBLE BESS" in res[0] and "BYD" in res[0]
    assert 250 <= len(res[0]) <= 300


def test_coincidencia_ignora_tildes_mayusculas_y_puntuacion():
    assert fragmentos("Wärtsilä suministrará el sistema", ["wartsila"]) == [
        "Wärtsilä suministrará el sistema"]
    assert fragmentos("la empresa Engie Energía Chile S.A. informó", ["ENGIE ENERGIA CHILE SA"])
    assert fragmentos("el parque 'Los Andes' (Atacama)", ["los andes"])


def test_sin_coincidencia_devuelve_vacio():
    assert fragmentos(RELLENO, ["Ñuble BESS"]) == []
    assert fragmentos("", ["Ñuble"]) == []
    assert fragmentos("hola", []) == []


def test_no_coincide_dentro_de_otra_palabra():
    assert fragmentos("El Alfabeto y la Alfarería", ["Alfa"]) == []
    assert fragmentos("sistema Alfa-1", ["Alfa"])  # un guion separa palabras


def test_nombres_demasiado_cortos_se_ignoran():
    assert fragmentos("el sol sale por el este", ["Sol"]) == []


def test_ventana_respeta_ancho_y_bordes_del_texto():
    texto = "Kimal BESS arranca. " + RELLENO
    inicio = fragmentos(texto, ["Kimal BESS"], ancho=100)[0]
    assert inicio.startswith("Kimal BESS") and len(inicio) <= 100
    final = fragmentos(RELLENO + " llegó Kimal BESS", ["Kimal BESS"], ancho=100)[0]
    assert final.endswith("Kimal BESS") and len(final) <= 100


def test_coincidencias_cercanas_comparten_ventana_y_las_lejanas_no():
    cerca = f"{RELLENO} Kimal BESS y de nuevo Kimal BESS {RELLENO}"
    lejos = f"{RELLENO} Kimal BESS {RELLENO}{RELLENO} Kimal BESS {RELLENO}"
    assert len(fragmentos(cerca, ["Kimal BESS"])) == 1
    assert len(fragmentos(lejos, ["Kimal BESS"])) == 2


def test_documento_indexa_una_vez_y_busca_varias_veces():
    doc = Documento("Hithium suministra 400 MWh al proyecto Cardones junto a LG Energy")
    assert doc.menciona("hithium") and doc.menciona("Cardones")
    assert not doc.menciona("BYD")
    assert not doc.menciona("LG")  # demasiado corto para un nombre de proyecto
    assert doc.menciona("LG", min_largo=2)


def test_documento_tras_busca_justo_despues_de_una_posicion():
    import re
    doc = Documento("Proyecto BESS Arica - Fase 2 avanza; BESS Arica 150 MW")
    fin = doc.buscar("BESS Arica")[0][1]
    m, fin_suf = doc.tras(fin, re.compile(r"(?:fase )?(?P<n>[2-6])(?![a-z0-9])"))
    assert m["n"] == "2" and doc.texto[:fin_suf].endswith("Fase 2")
    fin2 = doc.buscar("BESS Arica")[1][1]
    assert doc.tras(fin2, re.compile(r"(?P<n>[2-6])(?![a-z0-9])")) is None  # "150" no es "2..."
    assert doc.tras(len(doc.texto), re.compile(r"\w+")) is None


# --- Alias.equivalentes ----------------------------------------------------------------------


def test_alias_equivalentes_incluye_variantes_y_canonico():
    alias = Alias({("proyecto", "bess kimal"): "Kimal BESS",
                   ("proyecto", "kimal almacenamiento"): "Kimal BESS",
                   ("titular", "colbun"): "Colbún S.A."})
    assert set(alias.equivalentes("proyecto", "Kimal BESS")) == {
        "kimal bess", "bess kimal", "kimal almacenamiento"}
    assert set(alias.equivalentes("proyecto", "BESS Kimal")) == {
        "kimal bess", "bess kimal", "kimal almacenamiento"}
    assert alias.equivalentes("proyecto", "Otro") == ["otro"]


# --- fragmentos_de_proyecto ---------------------------------------------------------------------


PENDIENTE = {"id": "P0001", "nombre": "Kimal BESS", "titular": "Colbún S.A.", "mwh": 600,
             "region": "Antofagasta", "motivo": "nuevo"}
ALIAS = Alias({("proyecto", "bess kimal"): "Kimal BESS"})


def test_por_nombre_alias_y_titular_en_ese_orden_de_prioridad():
    texto = (f"{RELLENO} Colbún anunció su nuevo sistema. {RELLENO}{RELLENO} "
             f"El proyecto BESS Kimal tendrá 600 MWh. {RELLENO}{RELLENO} "
             f"Kimal BESS será entregado en 2027. {RELLENO}")
    res = fragmentos_de_proyecto(Documento(texto), PENDIENTE, ALIAS)
    assert [r["por"] for r in res] == ["nombre", "alias", "titular"]
    assert "Kimal BESS será" in res[0]["fragmento"]
    assert "BESS Kimal tendrá" in res[1]["fragmento"]
    assert "Colbún anunció" in res[2]["fragmento"]


def test_maximo_cinco_fragmentos_por_proyecto_y_documento():
    texto = "".join(f"{RELLENO} Kimal BESS recibe baterías. " for _ in range(8))
    res = fragmentos_de_proyecto(Documento(texto), PENDIENTE, ALIAS)
    assert len(res) == 5 and {r["por"] for r in res} == {"nombre"}


def test_un_fragmento_ya_cubierto_no_se_repite_con_otro_motivo():
    texto = f"{RELLENO} Colbún construye Kimal BESS en Antofagasta. {RELLENO}"
    res = fragmentos_de_proyecto(Documento(texto), PENDIENTE, ALIAS)
    assert [r["por"] for r in res] == ["nombre"]


def test_sin_titular_en_el_pendiente_no_falla():
    res = fragmentos_de_proyecto(Documento("hablan de Kimal BESS hoy"),
                                 {"id": "P1", "nombre": "Kimal BESS"}, ALIAS)
    assert [r["por"] for r in res] == ["nombre"]


# --- subcomando `fragmentos` -----------------------------------------------------------------------


@pytest.fixture
def raiz(tmp_path) -> Path:
    (tmp_path / "datos").mkdir()
    (tmp_path / "datos" / "alias.csv").write_text(
        "tipo,variante,canonico\nproyecto,BESS Kimal,Kimal BESS\n", encoding="utf-8")
    pendientes = [PENDIENTE, {"id": "P0002", "nombre": "Sol del Norte", "titular": "Enel",
                              "mwh": 300, "region": "Atacama", "motivo": "nuevo"}]
    (tmp_path / "pendientes.json").write_text(json.dumps(pendientes), encoding="utf-8")
    return tmp_path


def correr(capsys, raiz: Path, *args: str, sesion=None):
    capsys.readouterr()
    codigo = main(["fragmentos", "--raiz", str(raiz), *args], sesion=sesion or sesion_local())
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def test_cli_fragmentos_forma_de_la_salida(raiz, capsys):
    nota = f"<p>{RELLENO} Kimal BESS usará baterías Hithium. {RELLENO}</p>"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": html(nota)}) as srv:
        (raiz / "links.txt").write_text(f"# links de prueba\n\n{srv.url('/nota')}\n", encoding="utf-8")
        codigo, out, err = correr(capsys, raiz, "--urls", "links.txt", "--pendientes",
                                  "pendientes.json")
    assert codigo == 0, err
    datos = json.loads(out)  # stdout es solo JSON
    assert len(datos) == 1
    assert set(datos[0]) == {"url", "id", "por", "fragmento"}
    assert datos[0]["url"] == srv.url("/nota") and datos[0]["id"] == "P0001"
    assert datos[0]["por"] == "nombre" and "Hithium" in datos[0]["fragmento"]
    assert len(datos[0]["fragmento"]) <= 300
    assert srv.url("/nota") in err  # el avance va a stderr


def test_cli_fragmentos_urls_desde_stdin_alias_y_duplicadas(raiz, capsys, monkeypatch):
    nota = f"<p>{RELLENO} El proyecto BESS Kimal firmó con Sungrow. {RELLENO}</p>"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": html(nota)}) as srv:
        monkeypatch.setattr("sys.stdin", io.StringIO(f"{srv.url('/nota')}\n{srv.url('/nota')}\n"))
        codigo, out, err = correr(capsys, raiz, "--urls", "-", "--pendientes", "pendientes.json")
    assert codigo == 0, err
    datos = json.loads(out)
    assert [(d["id"], d["por"]) for d in datos] == [("P0001", "alias")]
    assert srv.rutas_pedidas == ["/robots.txt", "/nota"]  # la URL repetida se baja una vez


def test_cli_fragmentos_sin_urls_o_sin_coincidencias_imprime_lista_vacia(raiz, capsys):
    (raiz / "links.txt").write_text("", encoding="utf-8")
    codigo, out, _ = correr(capsys, raiz, "--urls", "links.txt")
    assert codigo == 0 and json.loads(out) == []
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html("<p>nada que ver</p>")}) as srv:
        (raiz / "links.txt").write_text(srv.url("/n"), encoding="utf-8")
        codigo, out, _ = correr(capsys, raiz, "--urls", "links.txt")
    assert codigo == 0 and json.loads(out) == []


def test_cli_fragmentos_hosts_omitidos_no_cambian_el_codigo_y_se_resumen(raiz, capsys):
    nota = f"<p>{RELLENO} Kimal BESS con Tesla. {RELLENO}</p>"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/ok": html(nota),
                   "/bloqueada": (403, {}, b"no"),
                   "/pdf": (200, {"Content-Type": "application/pdf"}, b"%PDF")}) as srv, \
            Servidor({"/robots.txt": (403, {}, b"")}) as otro:
        (raiz / "links.txt").write_text(
            "\n".join([srv.url("/ok"), srv.url("/bloqueada"), srv.url("/pdf"),
                       otro.url("/x")]), encoding="utf-8")
        codigo, out, err = correr(capsys, raiz, "--urls", "links.txt")
    assert codigo == 0
    assert [d["url"] for d in json.loads(out)] == [srv.url("/ok")]
    assert "403" in err
    assert srv.rutas_pedidas == ["/robots.txt", "/ok", "/bloqueada"]  # el pdf no se pidió: host detenido
    assert otro.rutas_pedidas == ["/robots.txt"]
    resumen = err.strip().splitlines()[-1]
    assert "omitid" in resumen and otro.base.removeprefix("http://") in resumen
    assert srv.base.removeprefix("http://") in resumen


def test_cli_fragmentos_entradas_incorrectas_dan_codigo_1(raiz, capsys):
    codigo, out, err = correr(capsys, raiz, "--urls", "no_existe.txt")
    assert codigo == 1 and out == "" and "no_existe.txt" in err and "Traceback" not in err
    (raiz / "links.txt").write_text("", encoding="utf-8")
    (raiz / "pendientes.json").write_text('{"no": "una lista"}', encoding="utf-8")
    codigo, out, err = correr(capsys, raiz, "--urls", "links.txt")
    assert codigo == 1 and "pendientes.json" in err and "Traceback" not in err
    (raiz / "pendientes.json").unlink()
    codigo, out, err = correr(capsys, raiz, "--urls", "links.txt")
    assert codigo == 1 and "pendientes.json" in err


def test_cli_fragmentos_url_con_esquema_prohibido_se_omite(raiz, capsys):
    (raiz / "links.txt").write_text("file:///etc/passwd\nhttp://localhost/x\n", encoding="utf-8")
    codigo, out, err = main_publico(capsys, raiz)
    assert codigo == 0 and json.loads(out) == []
    assert "esquema no permitido" in err and "host no permitido" in err


def main_publico(capsys, raiz):
    """Igual que `correr` pero con la sesión real (sin permitir_local)."""
    capsys.readouterr()
    codigo = main(["fragmentos", "--raiz", str(raiz), "--urls", "links.txt"],
                  sesion=Sesion(pausa=lambda s: None))
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err
