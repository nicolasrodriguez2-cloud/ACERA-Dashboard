import json
from datetime import date
from pathlib import Path

import pytest

from acera.capacidades import Correccion
from acera.datos import Dato, resolver
from acera.identidad import asignar_ids
from acera.lectura import Fila
from acera.normalizar import Alias
from acera.render import canonizar_datos, construir_datos, hash_entradas, leer_config

HOY = date(2026, 11, 30)
CONFIG = {"pais": "X", "estados": ["En Operación", "Aprobado"],
          "estados_por_defecto": ["En Operación"]}
MARCADOR = "MARCADOR-INTERNO-7f3a"


def fila(n=2, nombre="BESS Uno", titular="Titular Uno SpA", region="Atacama", mw=10.0,
         mw_alm=10.0, mwh=40.0, tecnologia="BESS", estado="En Operación") -> Fila:
    return Fila(fila=n, nombre=nombre, estado=estado, titular=titular, fecha_estado="",
                tecnologia=tecnologia, segmento="", sistema="SEN", region=region,
                clasificacion="", url_seia="", incluye_almacenamiento=True,
                mw=mw, mw_alm=mw_alm, mwh=mwh)


def dato(id_="P0001", campo="bateria", valor="CATL", url="https://x/a", tipo="prensa",
         estado="confirmado", interno=False, mwh_byd=None, cita="c") -> Dato:
    return Dato(id_proyecto=id_, campo=campo, valor=valor, fuente_url=url, tipo_fuente=tipo,
                fecha="2026-11-30", estado=estado, revisar_desde="", cita=cita,
                fecha_fuente="", interno=interno, mwh_byd=mwh_byd)


def armar(filas, datos=(), con_interno=False, matriz=None, alias=None, **kw):
    alias = alias or Alias({})
    regs, pares = asignar_ids(filas, [], alias)
    resueltos, disc = resolver(list(datos), con_interno)
    return construir_datos(filas, regs, pares, resueltos, matriz, HOY, con_interno,
                           config=CONFIG, alias=alias, **kw)


# --- construir_datos: forma ---

def test_forma_general_y_json_roundtrip():
    filas = [fila(2), fila(3, nombre="BESS Dos", region="Del Maule")]
    d = armar(filas, [dato("P0002"), dato("P0001", "epc", "Acme", tipo="oficial")],
              matriz={"periodo": "2026-08", "gwh_bess": 1.5, "pct_electricidad": 2.5})
    assert d["generado"] == "2026-11-30"
    assert d["con_interno"] is False
    assert d["estados"] == CONFIG["estados"]
    assert d["estados_por_defecto"] == CONFIG["estados_por_defecto"]
    assert d["matriz"] == {"periodo": "2026-08", "gwh": 1.5, "pct": 2.5, "potencia": None}
    assert [(p["nombre"], p["id"]) for p in d["proyectos"]] == [("BESS Uno", "P0002"),
                                                                ("BESS Dos", "P0001")]
    assert d["proyectos"][0]["bateria"]["valor"] == "CATL"
    assert d["proyectos"][1]["epc"]["valor"] == "Acme"
    assert set(d["proyectos"][0]) == {"id", "nombre", "estado", "tecnologia", "mw", "mw_alm",
                                      "mwh", "titular", "grupo", "region", "bateria", "epc", "bop",
                                      "mwh_mapa", "corregido", "fuente_url", "tipo_fuente"}
    assert "discrepancias" not in d and "sin_asociar" not in d
    assert json.loads(json.dumps(d, ensure_ascii=False)) == d


def test_matriz_none():
    assert armar([fila()])["matriz"] is None


def test_proyectos_sin_mwh_conservan_none():
    p = armar([fila(mwh=None, mw=None, mw_alm=None)])["proyectos"][0]
    assert p["mwh"] is None and p["mw"] is None and p["mw_alm"] is None


def test_region_normalizada():
    p = armar([fila(region="Del Maule")])["proyectos"][0]
    assert p["region"] == "Maule"


def test_tecnologia_tal_como_en_csv():
    assert armar([fila(tecnologia="Solar fotovoltaica")])["proyectos"][0]["tecnologia"] \
        == "Solar fotovoltaica"


def test_proyectos_en_orden_del_csv_con_todas_las_filas():
    filas = [fila(2, nombre="Zeta"), fila(3, nombre="Alfa", tecnologia="Solar"),
             fila(4, nombre="Mu")]
    assert [p["nombre"] for p in armar(filas)["proyectos"]] == ["Zeta", "Alfa", "Mu"]


# --- titular ---

def test_titular_unificado_por_alias():
    alias = Alias({("titular", "titular uno"): "Titular Uno Chile"})
    filas = [fila(2, titular="Titular Uno SpA"), fila(3, nombre="Otro", titular="Titular Uno S.A.")]
    d = armar(filas, alias=alias)
    assert [p["titular"] for p in d["proyectos"]] == ["Titular Uno Chile"] * 2


def test_titular_sin_alias_es_texto_del_csv():
    regs, pares = asignar_ids([fila(titular="  Titular Raro  ")], [], Alias({}))
    d = construir_datos([fila(titular="  Titular Raro  ")], regs, pares, {}, None, HOY, False,
                        config=CONFIG)
    assert d["proyectos"][0]["titular"] == "Titular Raro"


# --- proveedores ---

def test_proveedor_confirmado_con_su_forma():
    p = armar([fila()], [dato(valor="CATL", url="https://x/a", tipo="empresa")])["proyectos"][0]
    assert p["bateria"] == {"valor": "CATL", "url": "https://x/a", "tipo": "empresa",
                            "interno": False, "estado": "confirmado", "mwh_byd": None}
    assert p["epc"] is None and p["bop"] is None


def test_sin_dato_no_filtra_valor_ni_url():
    sd = dato(valor="Stale", url="https://stale", estado="sin_dato", tipo="prensa")
    b = armar([fila()], [sd])["proyectos"][0]["bateria"]
    assert b["estado"] == "sin_dato" and b["valor"] == "" and b["url"] == ""


def test_epc_y_bop_usan_la_misma_forma():
    p = armar([fila()], [dato(campo="epc", valor="E"), dato(campo="bop", valor="B")])["proyectos"][0]
    assert p["epc"]["valor"] == "E" and p["bop"]["valor"] == "B"
    assert set(p["epc"]) == set(p["bop"]) == {"valor", "url", "tipo", "interno", "estado",
                                              "mwh_byd"}


def test_inferencia_conserva_su_tipo():
    b = armar([fila()], [dato(tipo="inferencia", url="https://a https://b")])["proyectos"][0]["bateria"]
    assert b["tipo"] == "inferencia" and b["url"] == "https://a https://b"


def test_interno_con_interno_true():
    i = dato(valor="BYD", url="", tipo="interno", interno=True, mwh_byd=120.0, cita=MARCADOR)
    b = armar([fila()], [i], con_interno=True)["proyectos"][0]["bateria"]
    assert b == {"valor": "BYD", "url": "", "tipo": "interno", "interno": True,
                 "estado": "confirmado", "mwh_byd": 120.0}


def test_interno_sin_dato_vacio():
    i = dato(valor="BYD", url="", tipo="interno", interno=True, estado="sin_dato")
    b = armar([fila()], [i], con_interno=True)["proyectos"][0]["bateria"]
    assert b["estado"] == "sin_dato" and b["valor"] == "" and b["interno"] is True


# --- no filtrar datos internos ---

def test_sin_interno_no_trae_datos_internos():
    i = dato(valor=MARCADOR, url="", tipo="interno", interno=True, mwh_byd=77.0, cita=MARCADOR)

    def con(flag):
        regs, pares = asignar_ids([fila()], [], Alias({}))
        # resueltos incluye al interno: aunque se cuele, no debe salir sin con_interno
        resueltos = {("P0001", "bateria"): i}
        return construir_datos([fila()], regs, pares, resueltos, None, HOY, flag, config=CONFIG)

    sin = con(False)
    texto = json.dumps(sin, ensure_ascii=False)
    assert MARCADOR not in texto
    assert '"tipo": "interno"' not in texto and '"interno": true' not in texto
    assert sin["proyectos"][0]["bateria"] is None
    assert sin["con_interno"] is False

    con_i = con(True)
    texto = json.dumps(con_i, ensure_ascii=False)
    assert MARCADOR in texto and '"tipo": "interno"' in texto
    assert con_i["con_interno"] is True


def test_el_json_de_la_pagina_no_lleva_discrepancias_ni_filas_sin_asociar():
    """B3: la página no los usa y las filas sin asociar traen texto de la lista interna; ambos
    viven solo en el resumen del PR."""
    a = dato(valor="CATL", tipo="oficial", url="https://x/1")
    b = dato(valor="BYD", tipo="prensa", url="https://x/2")
    for con_interno in (False, True):
        d = armar([fila()], [a, b], con_interno=con_interno)
        assert "discrepancias" not in d and "sin_asociar" not in d
        assert set(d) == {"generado", "con_interno", "estados", "estados_por_defecto",
                          "categorias_boletin", "proyectos", "matriz"}
        assert json.loads(json.dumps(d, ensure_ascii=False)) == d


# --- canonizar_datos ---

def test_canonizar_datos_aplica_alias_de_proveedor():
    alias = Alias({("proveedor", "contemporary amperex"): "CATL", ("proveedor", "byd"): "BYD Co"})
    datos = [dato(valor="Contemporary Amperex"),
             dato(valor="BYD", url="", tipo="interno", interno=True),
             dato(valor="Stale Co", estado="sin_dato")]
    r = canonizar_datos(datos, alias)
    assert [d.valor for d in r] == ["CATL", "BYD Co", "Stale Co"]
    assert datos[0].valor == "Contemporary Amperex"  # copias, no muta
    assert r[0] is not datos[0]


def test_canonizar_datos_sin_alias_deja_byd():
    r = canonizar_datos([dato(valor="BYD", url="", tipo="interno", interno=True)], Alias({}))
    assert r[0].valor == "BYD"


def test_canonizar_unifica_proveedor_antes_de_resolver():
    alias = Alias({("proveedor", "catl co"): "CATL"})
    datos = canonizar_datos([dato(valor="CATL Co", tipo="oficial"),
                             dato(valor="CATL", tipo="prensa", url="https://x/2")], alias)
    _, disc = resolver(datos, False)
    assert disc == []


# --- leer_config ---

def test_leer_config(tmp_path):
    ruta = tmp_path / "pais.json"
    ruta.write_text(json.dumps({"pais": "Peru", "estados": ["A"]}, ensure_ascii=False),
                    encoding="utf-8")
    assert leer_config(ruta) == {"pais": "Peru", "estados": ["A"]}


def test_leer_config_del_repo():
    cfg = leer_config(Path(__file__).parent.parent / "config" / "pais.json")
    assert "estados" in cfg and "estados_por_defecto" in cfg


# --- hash_entradas ---

def arbol(raiz: Path) -> None:
    (raiz / "entrada" / "boletines").mkdir(parents=True)
    (raiz / "datos").mkdir()
    (raiz / "entrada" / "Mapa de Proyectos ACERA.csv").write_text("a", encoding="utf-8")
    (raiz / "entrada" / "boletines" / "b1.txt").write_text("b", encoding="utf-8")
    (raiz / "entrada" / "links.txt").write_text("l", encoding="utf-8")
    (raiz / "datos" / "proveedores.csv").write_text("p", encoding="utf-8")
    (raiz / "datos" / "matriz_energia.csv").write_text("m", encoding="utf-8")
    (raiz / "datos" / "matriz_potencia.csv").write_text("m", encoding="utf-8")


def test_hash_arbol_vacio_estable(tmp_path):
    h = hash_entradas(tmp_path)
    assert len(h) == 64 and h == hash_entradas(tmp_path)


def test_hash_cambia_solo_si_cambia_una_entrada(tmp_path):
    arbol(tmp_path)
    base = hash_entradas(tmp_path)
    assert base == hash_entradas(tmp_path)
    # no es entrada: matriz derivada, otros archivos, salida
    (tmp_path / "datos" / "matriz_energia.csv").write_text("cambiada", encoding="utf-8")
    (tmp_path / "datos" / "matriz_potencia.csv").write_text("cambiada", encoding="utf-8")
    (tmp_path / "datos" / "nota.md").write_text("x", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.html").write_text("x", encoding="utf-8")
    assert hash_entradas(tmp_path) == base
    for rel in ("entrada/Mapa de Proyectos ACERA.csv", "entrada/boletines/b1.txt",
                "entrada/links.txt", "datos/proveedores.csv"):
        ruta = tmp_path / rel
        original = ruta.read_text(encoding="utf-8")
        ruta.write_text(original + "!", encoding="utf-8")
        assert hash_entradas(tmp_path) != base, rel
        ruta.write_text(original, encoding="utf-8")
        assert hash_entradas(tmp_path) == base


def test_hash_cambia_si_se_agrega_o_renombra_un_archivo(tmp_path):
    arbol(tmp_path)
    base = hash_entradas(tmp_path)
    (tmp_path / "datos" / "byd_interno.csv").write_text("n", encoding="utf-8")
    con_nuevo = hash_entradas(tmp_path)
    assert con_nuevo != base
    (tmp_path / "datos" / "byd_interno.csv").rename(tmp_path / "datos" / "otro.csv")
    assert hash_entradas(tmp_path) not in (base, con_nuevo)


def test_hash_ausentes_ignorados(tmp_path):
    (tmp_path / "entrada").mkdir()
    (tmp_path / "entrada" / "links.txt").write_text("l", encoding="utf-8")
    h = hash_entradas(tmp_path)
    assert h != hash_entradas(tmp_path / "vacio")


# --- R44: grafías de un mismo titular ---

def _titulares(filas, alias=None):
    return [p["titular"] for p in armar(filas, alias=alias)["proyectos"]]


def test_titulares_que_solo_difieren_en_mayusculas_o_puntuacion_se_unen():
    filas = [fila(2, "A", "Engie Energía Chile S.A."), fila(3, "B", "Engie Energía Chile S.A."),
             fila(4, "C", "ENGIE Energía Chile S.A."), fila(5, "D", "Otra Generadora SpA")]
    assert _titulares(filas) == ["Engie Energía Chile S.A."] * 3 + ["Otra Generadora SpA"]


def test_grafia_representativa_empate_va_al_menor_en_orden_lexicografico():
    filas = [fila(2, "A", "ENGIE Energía Chile S.A."), fila(3, "B", "Engie Energía Chile S.A."),
             fila(4, "C", "Engie Energía Chile SA")]
    # una fila por grafía: gana la menor ("ENGIE…" va antes que "Engie…" en orden de código)
    assert set(_titulares(filas)) == {"ENGIE Energía Chile S.A."}
    # el resultado no depende del orden de las filas
    assert set(_titulares(list(reversed(filas)))) == {"ENGIE Energía Chile S.A."}


def test_la_grafia_mas_frecuente_gana_aunque_sea_la_mayor():
    filas = [fila(2, "A", "Enel Green Power del Sur SpA"), fila(3, "B", "Enel Green Power del Sur SPA"),
             fila(4, "C", "Enel Green Power del Sur SPA")]
    assert set(_titulares(filas)) == {"Enel Green Power del Sur SPA"}


def test_alias_de_titular_tiene_prioridad_y_agrupa_con_las_grafias_del_csv():
    alias = Alias({("titular", "engie chile"): "Engie Energía Chile S.A."})
    filas = [fila(2, "A", "Engie Chile"), fila(3, "B", "ENGIE Energía Chile S.A.")]
    assert set(_titulares(filas, alias)) == {"ENGIE Energía Chile S.A."}


def test_titular_vacio_se_conserva_vacio():
    assert _titulares([fila(2, "A", ""), fila(3, "B", "Algo SpA")]) == ["", "Algo SpA"]


def test_con_el_csv_real_engie_suma_1381_mw_por_titular_canonico():
    from collections import defaultdict
    from acera.lectura import leer_csv
    from acera.normalizar import normalizar
    raiz = Path(__file__).resolve().parent.parent
    filas = leer_csv(raiz / "entrada" / "Mapa de Proyectos ACERA.csv")
    config = leer_config(raiz / "config" / "pais.json")
    regs, pares = asignar_ids(filas, [], Alias({}))
    d = construir_datos(filas, regs, pares, {}, None, HOY, False, config=config, alias=Alias({}))
    suma = defaultdict(float)
    for p in d["proyectos"]:
        if p["estado"] in d["estados_por_defecto"] and (p["mw"] or 0) > 0:
            suma[p["titular"]] += p["mw"]
    engie = {t: v for t, v in suma.items() if normalizar(t) == "engie energia chile"}
    assert len(engie) == 1, engie  # un solo titular, no uno por grafía
    assert abs(sum(engie.values()) - 1381.42) <= 1
    # ningún par de titulares mostrados comparte la clave normalizada
    claves = [normalizar(t) for t in suma]
    assert len(claves) == len(set(claves))


def test_hash_incluye_la_config_y_los_archivos_de_la_plantilla(tmp_path):
    """B4: tras cambiar la config o la plantilla, `render` y `--solo-si-cambio` reconstruyen."""
    arbol(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "plantilla" / "tests").mkdir(parents=True)
    escritos = {"config/pais.json": "{}", "plantilla/app.js": "a", "plantilla/mapa.js": "m",
                "plantilla/metricas.js": "x", "plantilla/dashboard.html": "h",
                "plantilla/dashboard.css": "c", "plantilla/regiones.json": "[]"}
    for rel, texto in escritos.items():
        (tmp_path / rel).write_text(texto, encoding="utf-8")
    base = hash_entradas(tmp_path)
    for rel in escritos:
        ruta = tmp_path / rel
        ruta.write_text(escritos[rel] + "!", encoding="utf-8")
        assert hash_entradas(tmp_path) != base, rel
        ruta.write_text(escritos[rel], encoding="utf-8")
        assert hash_entradas(tmp_path) == base
    # las pruebas de la plantilla y otros archivos no son entradas
    (tmp_path / "plantilla" / "tests" / "humo.test.mjs").write_text("t", encoding="utf-8")
    (tmp_path / "plantilla" / "LEEME.md").write_text("t", encoding="utf-8")
    assert hash_entradas(tmp_path) == base


def test_hash_incluye_las_copias_archivadas_pero_no_sus_temporales(tmp_path):
    arbol(tmp_path)
    base = hash_entradas(tmp_path)
    carpeta = tmp_path / "datos" / "fuentes"
    carpeta.mkdir()
    (carpeta / ".tmp-abc").write_text("temporal", encoding="utf-8")
    (carpeta / "README.md").write_text("nota", encoding="utf-8")
    assert hash_entradas(tmp_path) == base
    copia = carpeta / "0123456789abcdef.txt"
    copia.write_text("url: x\n\ncuerpo", encoding="utf-8")
    con_copia = hash_entradas(tmp_path)
    assert con_copia != base
    copia.write_text("url: x\n\ncuerpo!", encoding="utf-8")
    assert hash_entradas(tmp_path) != con_copia


# --- marca de capacidad corregida ---

def correccion(id_="P0002", mwh_mapa=3.01, mwh_corregido=3010.0, url="https://oficial.example/r.pdf",
               tipo="oficial"):
    return Correccion(
        id_proyecto=id_, mwh_mapa=mwh_mapa, mwh_corregido=mwh_corregido,
        factor=mwh_corregido / mwh_mapa, duracion_antes=0.01, duracion_despues=7.0,
        fuente_url=url, tipo_fuente=tipo, cita="BESS Elena Fase I | 3.010", fecha="2026-11-30",
        fecha_fuente="2026-10-31")


def test_datos_del_dashboard_marcan_el_proyecto_corregido():
    # `filas` ya trae el MWh corregido (pipeline._corregir): el JSON suma lo que dijo el mapa
    filas = [fila(2, nombre="BESS Elena Fase I", mwh=3010.0), fila(3, nombre="BESS Dos", mwh=40.0)]
    d = armar(filas, correcciones=[correccion("P0002")])
    elena, otro = d["proyectos"]
    assert (elena["corregido"], elena["mwh_mapa"], elena["mwh"]) == (True, 3.01, 3010.0)
    assert (elena["fuente_url"], elena["tipo_fuente"]) == ("https://oficial.example/r.pdf", "oficial")
    assert (otro["corregido"], otro["mwh_mapa"], otro["mwh"]) == (False, None, 40.0)
    assert (otro["fuente_url"], otro["tipo_fuente"]) == (None, None)
    assert json.loads(json.dumps(d, ensure_ascii=False)) == d


def test_sin_correcciones_nadie_sale_corregido():
    d = armar([fila(2), fila(3, nombre="BESS Dos")])
    assert [p["corregido"] for p in d["proyectos"]] == [False, False]
    assert [p["mwh_mapa"] for p in d["proyectos"]] == [None, None]


def test_la_marca_no_asume_el_factor():
    # 100 -> 80 MWh (factor 0,8): solo importan mwh_mapa y el mwh corregido
    d = armar([fila(2, mwh=80.0)], correcciones=[correccion("P0001", 100.0, 80.0)])
    assert (d["proyectos"][0]["mwh_mapa"], d["proyectos"][0]["mwh"]) == (100.0, 80.0)


def test_la_marca_va_igual_con_y_sin_interno_y_sin_campos_internos():
    filas = [fila(2, mwh=3010.0)]
    interno = armar(filas, [dato("P0001", valor="BYD", url="", tipo="interno", interno=True, mwh_byd=1.0, cita=MARCADOR)],
                    con_interno=True, correcciones=[correccion("P0001")])
    publico = armar(filas, [dato("P0001", valor="BYD", url="", tipo="interno", interno=True, mwh_byd=1.0, cita=MARCADOR)],
                    con_interno=False, correcciones=[correccion("P0001")])
    for campo in ("corregido", "mwh_mapa", "fuente_url", "tipo_fuente", "mwh"):
        assert interno["proyectos"][0][campo] == publico["proyectos"][0][campo]
    assert MARCADOR not in json.dumps(publico)


# --- Task 9: potencia instalada en la matriz ---

POTENCIA = {"periodo": "2026-10",
            "mw": {"termica": 11993.0, "ernc": 20941.0, "hidraulica": 6857.0, "ernc_h2": 3.0,
                   "almacenamiento": 758.0},
            "mw_total": 40552.0, "mwh_almacenamiento": 3438.0}


def test_matriz_potencia_no_entra_al_hash_de_entradas(tmp_path):
    arbol(tmp_path)
    base = hash_entradas(tmp_path)
    (tmp_path / "datos" / "matriz_potencia.csv").write_text("otra cosa", encoding="utf-8")
    assert hash_entradas(tmp_path) == base
    (tmp_path / "datos" / "otro.csv").write_text("x", encoding="utf-8")  # control: otros CSV sí entran
    assert hash_entradas(tmp_path) != base


def test_render_datos_trae_potencia_con_porcentajes_que_suman_uno():
    d = armar([fila()], matriz={"periodo": "2026-08", "gwh_bess": 562.0, "pct_electricidad": 7.2,
                                "potencia": POTENCIA})
    pot = d["matriz"]["potencia"]
    assert pot["periodo"] == "2026-10" and pot["total_mw"] == 40552.0
    assert pot["almacenamiento_mwh"] == 3438.0
    assert [(t["clave"], t["nombre"], t["mw"]) for t in pot["por_tecnologia"]] == [
        ("termica", "Térmica", 11993.0), ("ernc", "ERNC", 20941.0), ("hidraulica", "Hidráulica", 6857.0),
        ("ernc_h2", "ERNC + H2", 3.0), ("almacenamiento", "Almacenamiento", 758.0)]
    assert sum(t["pct"] for t in pot["por_tecnologia"]) == pytest.approx(1.0)
    assert pot["por_tecnologia"][1]["pct"] == pytest.approx(20941 / 40552)
    assert d["matriz"]["gwh"] == 562.0 and d["matriz"]["pct"] == 7.2
    assert json.loads(json.dumps(d)) == d


def test_render_datos_potencia_sin_generacion_bess_y_sin_potencia():
    d = armar([fila()], matriz={"potencia": POTENCIA})
    assert d["matriz"]["gwh"] is None and d["matriz"]["pct"] is None and d["matriz"]["periodo"] is None
    assert d["matriz"]["potencia"]["total_mw"] == 40552.0
    assert armar([fila()], matriz={"periodo": "2026-08", "gwh_bess": 1.0, "pct_electricidad": 2.0}
                 )["matriz"]["potencia"] is None


# --- grupos de generadoras ---------------------------------------------------------------------

def test_las_sociedades_de_una_misma_marca_comparten_grupo():
    from acera.generadoras import cargar_reglas
    reglas = [("Enel", "prefijo", "enel green power")]
    filas = [fila(2, titular="Enel Green Power del Sur SpA"), fila(3, titular="Enel Green Power Chile S.A."),
             fila(4, titular="Otra Empresa SpA")]
    d = armar(filas, reglas_grupo=reglas)
    assert [p["grupo"] for p in d["proyectos"]] == ["Enel", "Enel", "Otra Empresa SpA"]
    # la sociedad conserva su razón social
    assert d["proyectos"][0]["titular"] == "Enel Green Power del Sur SpA"
    assert callable(cargar_reglas)


def test_grupo_de_prefijo_y_contiene(tmp_path):
    from acera.generadoras import cargar_reglas, grupo_de
    ruta = tmp_path / "g.csv"
    ruta.write_text("grupo,modo,patron\nGrenergy,prefijo,gr\nVerano Energy,contiene,verano\n", encoding="utf-8")
    r = cargar_reglas(ruta)
    assert grupo_de("GR Huingan SpA", r) == "Grenergy"
    assert grupo_de("Grupo Rural SpA", r) is None  # "gr" es palabra completa, no prefijo de letras
    assert grupo_de("Callaqui de Verano SpA", r) == "Verano Energy"
    assert grupo_de("Inversiones Veranito SpA", r) is None
    ruta.write_text("grupo,modo,patron\nX,empieza,x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        cargar_reglas(ruta)


def test_el_csv_del_repo_agrupa_las_tres_sociedades_de_enel():
    from acera.generadoras import cargar_reglas, grupo_de
    r = cargar_reglas(Path(__file__).resolve().parent.parent / "datos" / "grupos_titular.csv")
    for t in ("Enel Green Power Chile S.A.", "Enel Green Power del Sur SpA", "Enel Green Power SpA"):
        assert grupo_de(t, r) == "Enel"


def test_potencia_json_incluye_almacenamiento_asociado():
    from acera.render import _potencia_json
    p = dict(POTENCIA, almacenamiento_asociado={"solar": [2782.0, 13370.0], "total": [3672.0, 17202.0]})
    j = _potencia_json(p)
    assert j["almacenamiento_asociado"] == {"solar": {"mw": 2782.0, "mwh": 13370.0},
                                            "total": {"mw": 3672.0, "mwh": 17202.0}}
    assert "almacenamiento_asociado" not in _potencia_json(POTENCIA)


def test_capacidad_json_cinco_categorias_con_bess_como_nota_y_standalone_aparte():
    from acera.boletin import leer_potencia
    from acera.render import _potencia_json
    from pathlib import Path
    txt = (Path(__file__).parent / "fixtures" / "boletin_tabla_potencia_2026-10.txt").read_text(encoding="utf-8")
    pot = _potencia_json(leer_potencia(txt))
    cap = pot["capacidad"]
    assert [c["clave"] for c in cap["categorias"]] == ["solar", "termica", "hidraulica", "eolica", "otras_ernc"]
    por = {c["clave"]: c for c in cap["categorias"]}
    assert por["solar"]["bess"] == {"mw": 2782.0, "mwh": 13370.0} and por["termica"]["bess"] is None
    assert por["otras_ernc"]["mw"] == 20941.0 - 12981.0 - 6424.0 + 3.0  # ERNC - solar - eólica + ERNC+H2
    assert [d["nombre"] for d in por["hidraulica"]["detalle"]] == ["Embalse", "Pasada"]
    assert cap["standalone"]["mw"] == 758.0 and "bess" not in {c["clave"] for c in cap["categorias"]}


def test_capacidad_json_sin_subfilas_no_inventa_desglose():
    from acera.render import _potencia_json
    assert "capacidad" not in _potencia_json(dict(POTENCIA))
