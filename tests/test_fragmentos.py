"""Fragmentos: coincidencia normalizada, la frase completa (entre ~300 y 500 caracteres) y el
subcomando `fragmentos`."""
import io
import json
from pathlib import Path

import pytest
from servidor_local import Servidor, html

from acera.cli import main
from acera.fragmentos import (ANCHO, ANCHO_MAX, Documento, apertura, fragmentos,
                              fragmentos_de_proyecto)
from acera.normalizar import Alias
from acera.red import Sesion

RELLENO = "texto de relleno sin importancia para la prueba " * 12  # ~570 caracteres
ROBOTS_ABIERTO = (404, {}, b"")


def sesion_local() -> Sesion:
    return Sesion(permitir_local=True, pausa=lambda s: None)


# --- fragmentos(texto, nombres, ancho) -----------------------------------------------


def test_fragmentos_hasta_500_caracteres_y_coincidencia_normalizada():
    texto = f"{RELLENO} El proyecto ÑUBLE BESS, de Colbún S.A., usará baterías BYD. {RELLENO}"
    res = fragmentos(texto, ["Ñuble Bess"])
    assert len(res) == 1
    assert "ÑUBLE BESS" in res[0] and "BYD" in res[0]
    assert 250 <= len(res[0]) <= 500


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
    inicio = fragmentos(texto, ["Kimal BESS"], ancho=100, ancho_max=100)[0]
    assert inicio.startswith("Kimal BESS") and len(inicio) <= 100
    final = fragmentos(RELLENO + " llegó Kimal BESS", ["Kimal BESS"], ancho=100,
                       ancho_max=100)[0]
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


# --- la frase completa: entre ~300 y 500 caracteres ---------------------------------------------

LIBRILLO = ("Sungrow y Sonnedix han firmado un acuerdo para el suministro de equipos, la ingeniería "
            "y la puesta en marcha de un sistema de almacenamiento energético en baterías de "
            "643,8 MWh destinado al proyecto Sonnedix Librillo BESS, en Chile, una de las mayores "
            "iniciativas standalone del país")


def test_constantes_de_la_ventana():
    assert ANCHO == 300 and ANCHO_MAX == 500


def test_la_frase_completa_incluye_al_proveedor_del_inicio_de_la_frase():
    assert LIBRILLO.index("Sonnedix Librillo BESS") - LIBRILLO.index("Sungrow") >= 180
    texto = f"{RELLENO}. {LIBRILLO}. Otra frase. {RELLENO}"
    res = fragmentos(texto, ["Sonnedix Librillo BESS"])
    assert len(res) == 1
    assert "Sungrow" in res[0] and "643,8 MWh" in res[0] and len(res[0]) <= 500
    assert res[0].index("Sungrow y Sonnedix") <= 2 and "Librillo BESS" in res[0]


def test_frase_de_300_a_500_caracteres_se_entrega_exacta():
    frase = ("Sungrow y Sonnedix han firmado un acuerdo " + "para el suministro de equipos " * 10
             + "destinado al proyecto Kimal BESS en Chile")
    assert ANCHO <= len(frase) <= ANCHO_MAX
    texto = f"{RELLENO}. {frase}. Otra frase. {RELLENO}"
    assert fragmentos(texto, ["Kimal BESS"]) == [" ".join(frase.split()) + "."]


def test_frase_corta_se_rellena_hasta_unos_300_caracteres_con_el_texto_vecino():
    texto = f"{RELLENO} Primero. Kimal BESS usará Tesla. Después. {RELLENO}"
    res = fragmentos(texto, ["Kimal BESS"])
    assert len(res) == 1 and "Kimal BESS usará Tesla." in res[0]
    assert 250 <= len(res[0]) <= ANCHO
    assert "Primero." in res[0] and "Después." in res[0]  # relleno simétrico a ambos lados


def test_frase_larga_se_limita_a_500_e_incluye_la_coincidencia():
    larga = "palabra suelta " * 60  # ~900 caracteres sin punto
    texto = f"Inicio de la nota. {larga}Kimal BESS usará Tesla {larga}. Fin."
    res = fragmentos(texto, ["Kimal BESS"])
    assert len(res) == 1 and "Kimal BESS" in res[0] and len(res[0]) <= ANCHO_MAX
    assert not res[0].startswith("alabra") and not res[0].endswith("palabr")  # límites de palabra


def test_frase_larga_prefiere_incluir_el_inicio_si_la_coincidencia_esta_a_menos_de_500():
    relleno = "dato " * 70  # 350 caracteres
    texto = f"Anterior. Sungrow suministrará {relleno}al proyecto Kimal BESS {relleno}. Fin."
    res = fragmentos(texto, ["Kimal BESS"])
    assert len(res[0]) <= ANCHO_MAX and "Kimal BESS" in res[0]
    assert res[0].startswith("Sungrow suministrará") and "Anterior" not in res[0]


@pytest.mark.parametrize("frase", [
    "El sistema de 643,8 MWh usa Hithium",
    "El sistema de 1.234 MWh usa Hithium",
    "Colbún S.A. instalará 1.234 MWh de Hithium",
    "Engie Energía SpA. anunció 5.000 MWh de Hithium",
    "La empresa S.p.A. de Hithium",
])
def test_decimales_y_abreviaturas_no_son_limites_de_frase(frase):
    texto = f"{RELLENO} {frase} en el proyecto Kimal BESS. {RELLENO}"
    res = fragmentos(texto, ["Kimal BESS"])
    assert len(res) == 1 and "Hithium" in res[0]
    assert frase.split()[0] in res[0]


def test_punto_final_de_frase_si_es_limite_aunque_siga_a_un_numero():
    texto = f"{RELLENO} Se entregó en 2025. Kimal BESS usará Tesla. Siguiente frase. {RELLENO}"
    assert fragmentos(texto, ["Kimal BESS"], ancho=10) == ["Kimal BESS usará Tesla."]


def test_signos_de_cierre_y_saltos_de_linea_terminan_la_frase():
    texto = "Hithium firmó el contrato\nKimal BESS usará Tesla!\nOtra línea"
    assert fragmentos(texto, ["Kimal BESS"], ancho=10) == ["Kimal BESS usará Tesla!"]
    texto = "Uno. ¿Kimal BESS usará Tesla? Sí. Fin"
    assert fragmentos(texto, ["Kimal BESS"], ancho=10) == [
        "¿Kimal BESS usará Tesla?"]


def test_dos_coincidencias_en_la_misma_frase_dan_un_solo_fragmento():
    texto = f"{RELLENO} Kimal BESS, también llamado Kimal BESS fase uno, usará Tesla. {RELLENO}"
    assert len(fragmentos(texto, ["Kimal BESS"])) == 1
    assert len(fragmentos(texto, ["Kimal BESS"], ancho=10)) == 1


def test_coincidencia_en_la_primera_y_la_ultima_frase_del_texto():
    assert fragmentos("Kimal BESS usará Tesla. Otra frase", ["Kimal BESS"], ancho=10) == [
        "Kimal BESS usará Tesla."]
    assert fragmentos("Otra frase. Tesla equipa Kimal BESS", ["Kimal BESS"], ancho=10) == [
        "Tesla equipa Kimal BESS"]


def test_tope_y_sin_traslape_con_frases_cortas_y_largas():
    frases = "".join(f"{RELLENO} Kimal BESS recibe baterías {i}. " for i in range(8))
    res = fragmentos_de_proyecto(Documento(frases), PENDIENTE, ALIAS)
    assert len(res) == 5
    assert all(len(r["fragmento"]) <= ANCHO_MAX and "Kimal BESS" in r["fragmento"] for r in res)
    assert len({r["fragmento"] for r in res}) == 5  # ningún fragmento repetido
    largas = "".join(f"{RELLENO}{RELLENO} Kimal BESS usa Tesla {i} {RELLENO}{RELLENO}"
                     for i in range(8))
    res = fragmentos_de_proyecto(Documento(largas), PENDIENTE, ALIAS)
    assert len(res) == 5 and all(len(r["fragmento"]) <= ANCHO_MAX for r in res)


def test_proveedor_al_inicio_de_la_frase_con_tildes_y_mayusculas():
    texto = ("WÄRTSILÄ y Colbún han firmado el suministro del sistema de almacenamiento "
             f"{'de largo alcance ' * 14}para el proyecto ÑUBLE BESS en Chile. {RELLENO}")
    res = fragmentos(texto, ["ñuble bess"])
    assert len(res) == 1 and "WÄRTSILÄ" in res[0] and len(res[0]) <= ANCHO_MAX


def _tiempo_de_fragmentar(bytes_: int) -> tuple[float, int]:
    """Mejor de 2 corridas (menos ruido) y número de fragmentos de un texto de `bytes_`."""
    import time
    bloque = "Una frase de relleno número 1.234 de S.A. con 643,8 MWh. Kimal BESS usará Tesla. "
    texto = bloque * (bytes_ // len(bloque))
    pendiente = {"id": "P1", "nombre": "Kimal BESS", "titular": "x"}
    mejor, n = float("inf"), 0
    for _ in range(2):
        inicio = time.perf_counter()
        n = len(fragmentos(texto, ["Kimal BESS"]))
        assert len(fragmentos_de_proyecto(Documento(texto), pendiente, Alias({}))) == 5
        mejor = min(mejor, time.perf_counter() - inicio)
    return mejor, n


def test_rendimiento_lineal_en_un_texto_de_2_mb_con_miles_de_coincidencias():
    """Duplicar el texto (y las coincidencias) no debe cuadruplicar el tiempo: la comprobación
    de "ya cubierta" cuadrática tardaba ~15 s con 2 MB (4x al duplicar); la lineal, ~1 s (2x)."""
    t1, n1 = _tiempo_de_fragmentar(1_000_000)
    t2, n2 = _tiempo_de_fragmentar(2_000_000)
    assert n1 > 5000 and n2 > 1.9 * n1
    assert t2 < 3.2 * t1 + 0.3, (t1, t2)  # lineal ~2x; cuadrático ~4x
    assert t2 < 8, t2  # cota absoluta holgada para un CI lento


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
    assert len(datos[0]["fragmento"]) <= 500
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


# --- búsqueda por nombre núcleo y por nombre comercial guardado ---------------------------------


def _cruce(id_: str, comercial: str):
    from acera.cruces import Cruce
    return Cruce(id_proyecto=id_, nombre_comercial=comercial, nombre_registro="BESS X",
                 anclas=("nombre", "region"), fuerza="fuerte", estado_distinto=False,
                 mes_registro="2026-10", fuente_url="https://ejemplo.cl/r.pdf",
                 cita="BESS X | G | Tarapacá | Pozo Almonte | 935", fecha="2026-12-02")


def _cruzar(tmp_path: Path, id_: str, comercial: str, nombre_mapa: str = "BESS Estela") -> None:
    """Deja en `tmp_path` el proyecto `id_` (estado/), su fila del registro y el cruce que
    `cruzar-nombres` guardaría hoy para `comercial`. R13: `fragmentos` solo cuenta los cruces que
    hoy re-evalúan al mismo proyecto, así que uno escrito a mano sin respaldo no sirve."""
    from datetime import date
    from acera import cruces as mod_cruces, registro as mod_registro
    from acera.identidad import Registro, escribir_estado, leer_estado
    from acera.normalizar import normalizar
    estado = tmp_path / "estado"
    proyectos = leer_estado(estado) if (estado / "proyectos.csv").is_file() else []
    proyectos.append(Registro(
        id=id_, clave_url="", nombre=nombre_mapa, titular="Titular Ajeno SpA",
        nombre_norm=normalizar(nombre_mapa), titular_norm=normalizar("Titular Ajeno SpA"),
        region="Tarapacá", tecnologia="Almacenamiento", estado="En Operación", mw_alm=None,
        mwh=935.0, retirado=False))
    escribir_estado(estado, proyectos)
    fila = mod_registro.FilaRegistro(
        mes="2026-10", nombre=nombre_mapa, nombre_anterior=f"BESS PFV {comercial} Solar",
        grupo="Zelestra Energy", region="Tarapacá", comuna="Pozo Almonte", mw=None, mwh=935.0,
        estado="operacion", fecha_prevista="")
    (tmp_path / "datos").mkdir(exist_ok=True)
    previas = (mod_registro.cargar(tmp_path)
               if (tmp_path / "datos" / "registro_ministerio.csv").is_file() else [])
    mod_registro._guardar(tmp_path, [*previas, fila])
    c = mod_cruces.evaluar(comercial, [fila], proyectos, {}, {}, date(2026, 12, 2))
    assert not isinstance(c, str), c
    mod_cruces.guardar(tmp_path, c)


def _correr_texto(capsys, tmp_path: Path, pendientes: list[dict], texto: str,
                  cruces: list | None = None, config: dict | None = None):
    """Corre `fragmentos` sobre un artículo local; devuelve (código, fragmentos, stderr)."""
    from acera import cruces as mod_cruces
    (tmp_path / "datos").mkdir(exist_ok=True)
    (tmp_path / "pendientes.json").write_text(json.dumps(pendientes), encoding="utf-8")
    if config is not None:
        (tmp_path / "config").mkdir(exist_ok=True)
        (tmp_path / "config" / "pais.json").write_text(json.dumps(config), encoding="utf-8")
    for c in cruces or []:
        mod_cruces.guardar(tmp_path, c)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": html(f"<p>{texto}</p>")}) as srv:
        (tmp_path / "links.txt").write_text(srv.url("/nota"), encoding="utf-8")
        codigo, out, err = correr(capsys, tmp_path, "--urls", "links.txt")
    return codigo, json.loads(out), err


def _p(id_: str, nombre: str, titular: str = "Titular Ajeno SpA") -> dict:
    return {"id": id_, "nombre": nombre, "titular": titular, "mwh": 900, "region": "Ñuble",
            "motivo": "nuevo"}


ESS_NEWS = (f"{RELLENO} Grenergy ordered 2.6 GWh of BYD MC Cube-T batteries for Chile, where Gran "
            f"Teno has 939 MWh of storage, Planchón 402 MWh, Tamango 168 MWh, and Monte Águila 1.1 GWh. "
            f"{RELLENO}")


def test_encuentra_gran_teno_por_nombre_nucleo(capsys, tmp_path):
    codigo, datos, err = _correr_texto(capsys, tmp_path, [_p("P0102", "BESS Gran Teno")], ESS_NEWS)
    assert codigo == 0, err
    assert [(d["id"], d["por"]) for d in datos] == [("P0102", "nucleo")]
    assert "BYD MC Cube-T" in datos[0]["fragmento"] and "Teno has 939 MWh" in datos[0]["fragmento"]


def test_encuentra_monte_aguila_sin_prefijo_de_tipo(capsys, tmp_path):
    pendientes = [_p("P0836", "Parque Fotovoltaico Monte Águila"),
                  _p("P0858", "Parque Fotovoltaico Planchón"), _p("P0129", "BESS Tamango")]
    codigo, datos, err = _correr_texto(capsys, tmp_path, pendientes, ESS_NEWS)
    assert codigo == 0, err
    assert {d["id"]: d["por"] for d in datos} == {"P0836": "nucleo", "P0858": "nucleo",
                                                  "P0129": "nucleo"}


def test_nombre_generico_no_genera_fragmentos(capsys, tmp_path):
    texto = f"{RELLENO} El proyecto Solar Norte en Atacama usará baterías de BYD. {RELLENO}"
    # "solar norte" completo sí es el nombre de hoy; con un prefijo de tipo, el núcleo es solo
    # genérico y no sirve para buscar.
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Solar Norte")], texto)
    assert codigo == 0 and datos == []
    texto = f"{RELLENO} Se habla del norte y del sol, también del Norte Grande. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "Solar Norte")], texto)
    assert codigo == 0 and datos == []


def test_nucleo_corto_no_se_usa(capsys, tmp_path):
    texto = f"{RELLENO} La central Sol usa baterías de BYD en el norte. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Sol")], texto)
    assert codigo == 0 and datos == []


def test_nucleo_ambiguo_entre_dos_pendientes_no_se_usa_y_se_avisa(capsys, tmp_path):
    texto = f"{RELLENO} Algarrobal tendrá 1.300 MWh con baterías de BYD. {RELLENO}"
    pendientes = [_p("P0001", "BESS Algarrobal"), _p("P0002", "Parque Fotovoltaico Algarrobal")]
    codigo, datos, err = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert codigo == 0 and datos == []
    resumen = err.splitlines()[-1]
    assert "algarrobal" in resumen and "P0001" in resumen and "P0002" in resumen
    assert "no se usa" in resumen


def test_ordinal_no_se_mezcla_en_fragmentos(capsys, tmp_path):
    texto = f"{RELLENO} Arica II tendrá 300 MWh con baterías de BYD. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Arica")], texto)
    assert codigo == 0 and datos == []  # "Arica" no es "Arica II"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P2", "BESS Arica II")], texto)
    assert [(d["id"], d["por"]) for d in datos] == [("P2", "nucleo")]
    # con las dos etapas pendientes, cada fragmento es de la suya
    pendientes = [_p("P1", "BESS Arica"), _p("P2", "BESS Arica II")]
    codigo, datos, _ = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert [d["id"] for d in datos] == ["P2"]
    texto = f"{RELLENO} Arica fase 2 tendrá 300 MWh. {RELLENO}"  # "fase 2" es otra etapa
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Arica")], texto)
    assert datos == []
    texto = f"{RELLENO} Arica usará baterías de BYD. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Arica")], texto)
    assert [(d["id"], d["por"]) for d in datos] == [("P1", "nucleo")]
    for sigue in ("402 MWh de BYD", "1.1 GWh de BYD", "2027 con BYD"):  # cifras, no etapas
        texto = f"{RELLENO} Arica {sigue} en Tarapacá. {RELLENO}"
        codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Arica")], texto)
        assert [(d["id"], d["por"]) for d in datos] == [("P1", "nucleo")], sigue


def test_encuentra_por_nombre_comercial_guardado(capsys, tmp_path):
    texto = f"{RELLENO} Aurora tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    pendientes = [_p("P0099", "BESS Estela")]
    codigo, datos, _ = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert datos == []  # sin cruce guardado no hay forma de saberlo
    _cruzar(tmp_path, "P0099", "Aurora")
    _cruzar(tmp_path, "P0500", "Otro", nombre_mapa="BESS Otro")
    codigo, datos, err = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert codigo == 0, err
    assert [(d["id"], d["por"]) for d in datos] == [("P0099", "comercial")]


def test_un_cruce_escrito_a_mano_sin_registro_ni_mapa_no_cuenta(capsys, tmp_path):
    """R13: el cruce guardado "fuerte" no basta; tiene que re-evaluar hoy al mismo proyecto."""
    texto = f"{RELLENO} Aurora tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    codigo, datos, err = _correr_texto(capsys, tmp_path, [_p("P0099", "BESS Estela")], texto,
                                       cruces=[_cruce("P0099", "Aurora")])
    assert codigo == 0, err
    assert datos == []


def test_comercial_de_un_proyecto_no_pendiente_o_con_ordinal_distinto_no_aplica(capsys, tmp_path):
    texto = f"{RELLENO} Aurora II tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    _cruzar(tmp_path, "P0099", "Aurora")
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P0099", "BESS Estela")], texto)
    assert datos == []
    # control: sin el ordinal sí lo encuentra, o la prueba no probaría nada
    sin_ordinal = f"{RELLENO} Aurora tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P0099", "BESS Estela")], sin_ordinal)
    assert [(d["id"], d["por"]) for d in datos] == [("P0099", "comercial")]


def test_el_comportamiento_por_nombre_completo_no_cambia(capsys, tmp_path):
    texto = f"{RELLENO} El proyecto BESS Gran Teno recibirá baterías BYD. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P0102", "BESS Gran Teno")], texto)
    # nombre completo gana y la coincidencia por núcleo no repite la ventana
    assert [(d["id"], d["por"]) for d in datos] == [("P0102", "nombre")]


def test_usa_las_palabras_de_tipo_de_config_pais_json(capsys, tmp_path):
    texto = f"{RELLENO} Cerro Alto tendrá baterías de BYD. {RELLENO}"
    config = {"palabras_tipo": ["bess", "parque", "ex"], "palabras_genericas": ["solar"]}
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "Parque Cerro Alto")], texto,
                                     config=config)
    assert [(d["id"], d["por"]) for d in datos] == [("P1", "nucleo")]


def test_cruces_dañado_da_codigo_1(capsys, tmp_path):
    (tmp_path / "datos").mkdir()
    (tmp_path / "datos" / "cruces.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (tmp_path / "pendientes.json").write_text(json.dumps([_p("P1", "BESS Gran Teno")]),
                                              encoding="utf-8")
    (tmp_path / "links.txt").write_text("", encoding="utf-8")
    codigo, _, err = correr(capsys, tmp_path, "--urls", "links.txt")
    assert codigo == 1 and "cruces.csv" in err


# --- medidas con coma decimal, etapas en inglés, ambigüedad y filtros de los comerciales ----------

@pytest.mark.parametrize("sigue", ["1,2 GWh de BYD", "0,5 MWh de BYD", "5,5 GWh de BYD",
                                   "643,8 MWh de BYD", "1.2 GWh de BYD", "12 MWh de BYD",
                                   "1,2 MW de BYD", "5 % de BYD", "5,5 % de BYD",
                                   "5 por ciento de BYD"])
def test_las_medidas_con_unidad_no_son_ordinales(capsys, tmp_path, sigue):
    texto = f"{RELLENO} Gran Teno {sigue} en Ñuble. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Gran Teno")], texto)
    assert [(d["id"], d["por"]) for d in datos] == [("P1", "nucleo")], sigue


@pytest.mark.parametrize("sigue", ["Phase 2", "phase II", "Stage 3", "stage IV", "Fase 2",
                                   "Etapa II", "1 usa BYD", "2", "II"])
def test_una_etapa_en_ingles_o_espanol_no_se_atribuye_a_la_base(capsys, tmp_path, sigue):
    texto = f"{RELLENO} Gran Teno {sigue} usa baterías BYD. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Gran Teno")], texto)
    assert datos == [], sigue


def test_las_palabras_de_etapa_se_pueden_poner_en_config(capsys, tmp_path):
    texto = f"{RELLENO} Gran Teno Tranche 2 usa baterías BYD. {RELLENO}"
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Gran Teno")], texto)
    assert [d["id"] for d in datos] == ["P1"]  # "tranche" no es una palabra de etapa de fábrica
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Gran Teno")], texto,
                                     config={"palabras_etapa": ["fase", "tranche"]})
    assert datos == []


def test_validar_config_palabras_etapa():
    from acera import entradas
    base = json.loads((Path(__file__).resolve().parent / "fixtures" / "proyecto" / "config"
                       / "pais.json").read_text(encoding="utf-8"))
    assert entradas._validar_config({**base, "palabras_etapa": ["fase", "phase"]}) == []
    for malo in ("fase", [], [1], [""]):
        assert any("palabras_etapa" in p
                   for p in entradas._validar_config({**base, "palabras_etapa": malo}))


def test_nombre_comercial_y_nucleo_de_otro_pendiente_se_cuentan_juntos(capsys, tmp_path):
    """P1 tiene el comercial "Aurora" y P2 se llama "BESS Aurora" (núcleo "aurora"): ninguno de los
    dos recibe el fragmento y se avisa."""
    texto = f"{RELLENO} Aurora tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    pendientes = [_p("P1", "BESS Estela"), _p("P2", "BESS Aurora")]
    _cruzar(tmp_path, "P1", "Aurora")
    codigo, datos, err = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert codigo == 0, err
    assert all(d["por"] not in ("nucleo", "comercial") for d in datos)
    assert [d for d in datos if d["por"] == "nucleo"] == []
    resumen = err.splitlines()[-1]
    assert "aurora" in resumen and "P1" in resumen and "P2" in resumen and "no se usa" in resumen


def test_comercial_compartido_por_dos_pendientes_avisa_de_punta_a_punta(capsys, tmp_path):
    texto = f"{RELLENO} Aurora tendrá 935 MWh con baterías de Sungrow. {RELLENO}"
    pendientes = [_p("P1", "BESS Estela"), _p("P2", "BESS Lucero")]
    _cruzar(tmp_path, "P1", "Aurora")
    _cruzar(tmp_path, "P2", "Aurora", nombre_mapa="BESS Lucero")
    codigo, datos, err = _correr_texto(capsys, tmp_path, pendientes, texto)
    assert codigo == 0 and datos == []
    resumen = err.splitlines()[-1]
    assert "Nombres ambiguos" in resumen and "nombre comercial" in resumen
    assert "P1" in resumen and "P2" in resumen and "no se usa" in resumen


def test_los_comerciales_usan_el_mismo_filtro_de_distintividad_que_el_nucleo():
    """Se prueba `nombres_extra` directo: un comercial corto, genérico o solo de tipo ni siquiera
    llega a ser un cruce vigente de verdad, pero el filtro debe protegerlo igual."""
    from acera.fragmentos import nombres_extra
    config = {"palabras_tipo": ["bess"], "palabras_genericas": ["solar", "norte"]}
    pendientes = [_p("P1", "BESS Estela")]
    malos = [_cruce("P1", "Sol"), _cruce("P1", "Solar Norte"), _cruce("P1", "BESS"),
             _cruce("P1", "Sur")]
    extra, _ = nombres_extra(pendientes, config, malos)
    assert extra["P1"]["comercial"] == []  # cortos, genéricos o solo de tipo: no se buscan
    extra, _ = nombres_extra(pendientes, config, [_cruce("P1", "Aurora Boreal")])
    assert extra["P1"]["comercial"] == ["aurora boreal"]


def test_un_comercial_distintivo_de_varias_palabras_se_encuentra_de_punta_a_punta(capsys, tmp_path):
    texto = f"{RELLENO} Sol, Solar Norte y norte; Sur, BESS y Aurora Boreal. {RELLENO}"
    _cruzar(tmp_path, "P1", "Aurora Boreal")
    codigo, datos, _ = _correr_texto(capsys, tmp_path, [_p("P1", "BESS Estela")], texto)
    assert codigo == 0
    assert [(d["id"], d["por"]) for d in datos] == [("P1", "comercial")]


def test_nombres_extra_con_nombres_vacios_hostiles_o_con_metacaracteres():
    from acera.fragmentos import nombres_extra
    config = {"palabras_tipo": ["bess"], "palabras_genericas": ["solar"]}
    pendientes = [{"id": "P1", "nombre": ""}, {"id": "P2", "nombre": "   "},
                  {"id": "P3", "nombre": "BESS"}, {"id": "P4", "nombre": "BESS (Gran) [Teno]*+?"},
                  {"id": "P5", "nombre": "BESS \\d+ .* ^$ Cerro|Alto"},
                  {"id": "P6", "nombre": "BESS Planchón\n## Título\x00"}]
    extra, avisos = nombres_extra(pendientes, config, [])
    assert extra["P1"] == extra["P2"] == extra["P3"] == {"nucleo": [], "comercial": []}
    assert extra["P4"]["nucleo"] == ["gran teno"]
    assert extra["P5"]["nucleo"] == ["d cerro alto"]
    assert extra["P6"]["nucleo"] == ["planchon titulo"]
    assert avisos == []
    doc = Documento("Gran Teno (1 MWh) y [Cerro] | Alto .* BYD")
    for nombres in extra.values():
        for n in nombres["nucleo"]:
            doc.buscar(n)  # no revienta con ningún nombre


def test_config_malformado_sale_con_codigo_1_antes_de_descargar(raiz, capsys):
    class NoDebeDescargar:
        def descargar(self, url):
            raise AssertionError(f"no debía descargar {url}")

    (raiz / "links.txt").write_text("https://ejemplo.cl/nota\n", encoding="utf-8")
    (raiz / "config").mkdir()
    for contenido in ("{no es json", "[1, 2]", ""):
        (raiz / "config" / "pais.json").write_text(contenido, encoding="utf-8")
        codigo, out, err = correr(capsys, raiz, "--urls", "links.txt", sesion=NoDebeDescargar())
        assert codigo == 1 and "config/pais.json" in err and out == "", contenido


def test_documento_indexa_igual_que_normalizar_con_posesivos():
    doc = Documento("The deal covers batteries of BYD’s MC Cube T and Sungrow's PowerTitan, "
                    "in O'Higgins.")
    assert doc.buscar("BYD", min_largo=2) and doc.buscar("Sungrow") and doc.buscar("ohiggins")
    assert doc.buscar("BYD MC Cube T")
    assert doc.buscar("BYD’s MC Cube T")  # la cita con el apóstrofo se normaliza igual
    assert not doc.buscar("BYDs", min_largo=2)


# --- apertura de la nota (`--apertura`) --------------------------------------------------------------


def test_apertura_incluye_titular_y_corta_en_largo():
    titular = "Colbún ampliará su BESS en Atacama"
    res = apertura("menú " + titular + " " + "x" * 2000, titular)
    assert res.startswith(titular) and len(res) <= 900


def test_apertura_sin_titular_en_el_texto_es_vacia():
    assert apertura("una nota sin el titular buscado", "Otro titular distinto") == ""
    assert apertura("texto cualquiera", "") == ""


def test_cli_fragmentos_apertura_imprime_json(tmp_path, capsys):
    nota = ("<html><head><title>Colbún ampliará su BESS en Atacama | Sitio</title></head><body><nav>menú</nav>"
            "<h1>Colbún ampliará su BESS en Atacama</h1>"
            "<p>La empresa usará baterías Hithium en el proyecto.</p></body></html>")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/nota": html(nota),
                   "/mala": (403, {}, b"no")}) as srv:
        (tmp_path / "links.txt").write_text(f"{srv.url('/nota')}\n{srv.url('/mala')}\n",
                                            encoding="utf-8")
        codigo, out, err = correr(capsys, tmp_path, "--urls", "links.txt", "--apertura")
    assert codigo == 0, err  # no hay pendientes.json
    datos = json.loads(out)
    assert len(datos) == 1 and set(datos[0]) == {"url", "titular", "apertura"}
    assert datos[0]["url"] == srv.url("/nota")
    assert datos[0]["titular"] == "Colbún ampliará su BESS en Atacama"
    assert datos[0]["apertura"].startswith(datos[0]["titular"]) and "Hithium" in datos[0]["apertura"]
    assert srv.url("/mala") in err
