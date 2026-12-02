"""Correcciones de capacidad (MWh): detección, validación, `datos/correcciones_mwh.csv` y aplicación."""
import csv
import json
import math
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from acera import capacidades, entradas
from acera.capacidades import Correccion
from acera.identidad import Registro, escribir_estado
from acera.lectura import Fila
from acera.normalizar import normalizar

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLA_REPORTE = ("https://energia.gob.cl/sites/default/files/documentos/"
                     "reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf")
CONFIG = {"tolerancia": 0.15, "plantilla_url_reporte": PLANTILLA_REPORTE}
URL = "https://prensa.example/elena-3010-mwh"
CITA = "El proyecto BESS Elena Fase I de Grenergy tendrá 3.010 MWh de almacenamiento"


def correccion(**kw) -> Correccion:
    base = dict(id_proyecto="P0098", mwh_mapa=3.01, mwh_corregido=3010.0, factor=1000.0,
                duracion_antes=0.007, duracion_despues=7.0, fuente_url=URL, tipo_fuente="prensa",
                cita=CITA, fecha="2026-12-02", fecha_fuente="2026-11-20")
    return Correccion(**{**base, **kw})


def fila(n, nombre, mw_alm, mwh, region="Antofagasta") -> Fila:
    return Fila(fila=n, nombre=nombre, estado="En Operación", titular="Titular SpA",
                fecha_estado="", tecnologia="BESS", segmento="", sistema="SEN", region=region,
                clasificacion="", url_seia="", incluye_almacenamiento=True, mw=None,
                mw_alm=mw_alm, mwh=mwh)


def proyecto(id_, nombre, mw_alm, mwh, retirado=False) -> Registro:
    return Registro(id=id_, clave_url="", nombre=nombre, titular="Titular SpA",
                    nombre_norm=normalizar(nombre), titular_norm="titular spa",
                    region="Antofagasta", tecnologia="BESS", estado="En Operación",
                    mw_alm=mw_alm, mwh=mwh, retirado=retirado)


# --- detección ---------------------------------------------------------------------------------

def test_duracion_elena_es_sospechosa():
    assert capacidades.duracion(430, 3.01) == pytest.approx(0.007, abs=1e-4)
    assert capacidades.factor_sospechado(430, 3.01, CONFIG) == 1000.0


def test_factor_un_milesimo_cuando_el_mapa_trae_kwh():
    assert capacidades.factor_sospechado(100, 400000, CONFIG) == 0.001


def test_cochrane_no_se_corrige():
    assert capacidades.factor_sospechado(20, 4, CONFIG) is None  # 0,2 h: sospechosa, pero ×1000 da 200 h


def test_duracion_normal_no_es_sospechosa():
    assert capacidades.factor_sospechado(100, 400, CONFIG) is None
    assert capacidades.factor_sospechado(None, 400, CONFIG) is None
    assert capacidades.factor_sospechado(100, None, CONFIG) is None
    assert capacidades.duracion(0, 5) is None and capacidades.duracion(10, 0) is None


def test_bandas_de_la_configuracion():
    # con una banda más ancha, 0,2 h ya no es sospechosa
    assert capacidades.factor_sospechado(
        20, 4, {**CONFIG, "duracion_sospecha_min": 0.1}) is None
    # y con una duración máxima mayor, el factor 1000 (200 h) sí cabe
    assert capacidades.factor_sospechado(
        20, 4, {**CONFIG, "duracion_max": 300}) == 1000.0


# --- validación --------------------------------------------------------------------------------

def test_correccion_valida_pasa():
    assert capacidades.validar_correccion(correccion(), 430, CONFIG) == []


def test_correccion_rechaza_factor_100():
    c = correccion(mwh_mapa=30.1, factor=100.0)
    fallos = capacidades.validar_correccion(c, 430, CONFIG)
    assert any("factor" in f and "1000" in f for f in fallos)


def test_correccion_rechaza_mwh_que_no_es_mapa_por_factor():
    fallos = capacidades.validar_correccion(correccion(mwh_corregido=2000.0, cita="Tendrá 2.000 MWh"),
                                            430, CONFIG)
    assert any("mwh_corregido" in f for f in fallos)


def test_correccion_rechaza_duracion_final_fuera_de_banda():
    fallos = capacidades.validar_correccion(correccion(), 1, CONFIG)  # 3010 MWh con 1 MW: 3010 h
    assert any("duración final" in f for f in fallos)
    assert any("sin MW" in f or "MW de almacenamiento" in f
               for f in capacidades.validar_correccion(correccion(), None, CONFIG))


def test_correccion_rechaza_cita_con_otra_cifra():
    fallos = capacidades.validar_correccion(
        correccion(cita="El proyecto BESS Elena Fase I tendrá 301 MWh de almacenamiento"),
        430, CONFIG)
    assert any("cita" in f for f in fallos)
    assert any("cita" in f for f in capacidades.validar_correccion(
        correccion(cita="El proyecto BESS Elena Fase I de Grenergy está en Antofagasta"),
        430, CONFIG))


def test_cifra_con_punto_de_miles_en_la_cita():
    c = correccion(cita="Grenergy construirá el BESS Elena Fase I de 3.010 MWh en Antofagasta")
    assert capacidades.validar_correccion(c, 430, CONFIG) == []
    c = correccion(mwh_mapa=1.3, mwh_corregido=1300.0, duracion_antes=0.003, duracion_despues=3.0,
                   cita="El BESS Parque Fotovoltaico Algarrobal tendrá 1.300 MWh de almacenamiento")
    assert capacidades.validar_correccion(c, 433, CONFIG) == []


def test_cifra_en_gwh_en_la_cita():
    c = correccion(cita="Grenergy construirá el BESS Elena Fase I de 3,01 GWh en Antofagasta")
    assert capacidades.validar_correccion(c, 430, CONFIG) == []


def test_formato_de_cifras():
    assert capacidades.formato(3010.0) == "3.010"
    assert capacidades.formato(3.01) == "3,01"
    assert capacidades.formato(1234567.5) == "1.234.567,5"


# --- fuente_url y factor libre confirmado por la persona dueña --------------------------------

def mensaje_url(url: str) -> str:
    return f"fuente_url {url!r} inválida: debe ser http:// o https:// con un host"


URLS_MALAS = ["javascript:alert(1)", "data:text/html,x", "ftp://x", "", "https://", "https:///ruta",
              "http://:80/x", "//x.example/a", "https://user:pw@x.com/a", "https://x.com/a b",
              "https://x.com/a\nb", "https://x.com/\ta", "https://x.com:abc/a"]


@pytest.mark.parametrize("url", URLS_MALAS)
def test_correccion_con_fuente_url_no_http_se_rechaza(url):
    assert capacidades.validar_correccion(correccion(fuente_url=url), 430, CONFIG) == [mensaje_url(url)]


@pytest.mark.parametrize("url", URLS_MALAS)
def test_url_http_rechaza_lo_mismo_que_validar(url):
    assert capacidades._url_http(url) is False


@pytest.mark.parametrize("url", ["http://prensa.example/x", "https://prensa.example/x?a=1#b",
                                 "HTTPS://prensa.example/x", "Http://prensa.example:8080/x"])
def test_correccion_con_fuente_url_http_o_https_pasa(url):
    assert capacidades._url_http(url) is True
    assert capacidades.validar_correccion(correccion(fuente_url=url), 430, CONFIG) == []


def test_errores_rechaza_fuente_url_no_http_editada_a_mano(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    ruta = tmp_path / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(URL, "javascript:alert(1)"),
                    encoding="utf-8")
    assert capacidades.errores(tmp_path) == [
        "datos/correcciones_mwh.csv, línea 2 (P0098): " + mensaje_url("javascript:alert(1)")]


URL_REPORTE_OCT = ("https://energia.gob.cl/sites/default/files/documentos/"
                   "reporte_de_proyectos_-_octubre_2026.pdf")
CITA_COPIHUE = ("Sistema de Almacenamiento BESS Copihue Nuevo | Antuko Energy | Antofagasta | "
                "Sierra Gorda | 80 MWh")
CONFIRMA_COPIHUE = {"P0088": (20.0, 80.0)}
MENSAJE_FACTOR = ("factor distinto de 1000: falta confirmación de la persona dueña en "
                  "datos/capacidades_confirmadas.csv")
SOLO_REGISTRO = ("factor distinto de 1000: solo se acepta con la fuente oficial del reporte del "
                 "Ministerio")


def copihue(**kw) -> Correccion:
    """BESS Copihue Nuevo: el mapa dice 20 MW y 100 MWh; el registro (y la persona dueña), 80."""
    base = dict(id_proyecto="P0088", mwh_mapa=100.0, mwh_corregido=80.0, factor=0.8,
                duracion_antes=5.0, duracion_despues=4.0, fuente_url=URL_REPORTE_OCT,
                tipo_fuente="oficial", cita=CITA_COPIHUE, fecha="2026-12-02", fecha_fuente="")
    return Correccion(**{**base, **kw})


def test_factor_libre_solo_con_confirmacion_de_la_dueña_y_registro():
    assert capacidades.validar_correccion(copihue(), 20, CONFIG, CONFIRMA_COPIHUE) == []
    # el confirmado puede diferir hasta 1 %
    assert capacidades.validar_correccion(copihue(), 20, CONFIG, {"P0088": (None, 80.5)}) == []


def test_factor_08_sin_confirmacion_se_rechaza():
    for confirmadas in (None, {}, {"P0099": (20.0, 80.0)}):
        assert capacidades.validar_correccion(copihue(), 20, CONFIG, confirmadas) == [
            f"factor 0.8 inválido: {MENSAJE_FACTOR}"]
    # con la firma anterior (sin el argumento) pasa lo mismo
    assert capacidades.validar_correccion(copihue(), 20, CONFIG) == [
        f"factor 0.8 inválido: {MENSAJE_FACTOR}"]


def test_factor_libre_con_confirmacion_pero_fuente_prensa_se_rechaza():
    c = copihue(tipo_fuente="prensa", fuente_url=URL,
                cita="El BESS Copihue Nuevo tendrá 80 MWh de almacenamiento")
    assert capacidades.validar_correccion(c, 20, CONFIG, CONFIRMA_COPIHUE) == [
        f"factor 0.8 inválido: {SOLO_REGISTRO}"]


@pytest.mark.parametrize("url", ["https://example.com/x", URL,
                                 URL_REPORTE_OCT.replace("octubre", "octubre-x"),
                                 URL_REPORTE_OCT.replace("octubre", "enero2")])
def test_factor_libre_con_oficial_y_url_que_no_es_del_reporte_se_rechaza(url):
    """`oficial` es solo una etiqueta: la URL debe ser la del reporte del Ministerio de algún mes."""
    c = copihue(fuente_url=url)
    assert capacidades.validar_correccion(c, 20, CONFIG, CONFIRMA_COPIHUE) == [
        f"factor 0.8 inválido: {SOLO_REGISTRO}"]


def test_factor_libre_con_url_de_otro_mes_del_reporte_pasa():
    c = copihue(fuente_url=URL_REPORTE_OCT.replace("octubre", "septiembre"))
    assert capacidades.validar_correccion(c, 20, CONFIG, CONFIRMA_COPIHUE) == []


def test_factor_libre_sin_plantilla_de_reporte_en_la_config_se_rechaza():
    assert capacidades.validar_correccion(copihue(), 20, {"tolerancia": 0.15}, CONFIRMA_COPIHUE) == [
        f"factor 0.8 inválido: {SOLO_REGISTRO}"]


def test_factor_libre_rechaza_si_el_registro_no_coincide_con_lo_confirmado():
    # la persona dueña confirmó 90: el 80 del registro no es lo confirmado
    assert capacidades.validar_correccion(copihue(), 20, CONFIG, {"P0088": (20.0, 90.0)}) == [
        "factor 0.8 inválido: la confirmación de la persona dueña en "
        "datos/capacidades_confirmadas.csv (90 MWh) no coincide con el MWh propuesto (80 MWh)"]
    # lo confirmado y lo corregido coinciden, pero la línea del registro dice otra cifra
    fallos = capacidades.validar_correccion(
        copihue(cita=CITA_COPIHUE.replace("80 MWh", "60 MWh")), 20, CONFIG, CONFIRMA_COPIHUE)
    assert fallos == ["ninguna cifra de MWh de la cita coincide con 80 MWh (±15%)"]


def test_factor_libre_rechaza_duracion_fuera_de_banda():
    assert capacidades.validar_correccion(copihue(), 5, CONFIG, CONFIRMA_COPIHUE) == [
        "la duración final (16 h) queda fuera de 0.5 a 12 h"]
    assert capacidades.validar_correccion(copihue(), 400, CONFIG, CONFIRMA_COPIHUE) == [
        "la duración final (0.2 h) queda fuera de 0.5 a 12 h"]
    assert capacidades.validar_correccion(copihue(), None, CONFIG, CONFIRMA_COPIHUE) == [
        "no se puede comprobar la duración final: el proyecto no tiene MW de almacenamiento"]


@pytest.mark.parametrize("mw,fuera", [(10, None), (9.99, "12.01"), (240, None), (241, "0.4979")])
def test_bordes_exactos_de_la_duracion_con_factor_libre(mw, fuera):
    """120 MWh con 10 MW son 12 h y con 240 MW son 0,5 h: dentro; un poco fuera, no."""
    c = copihue(mwh_mapa=150.0, mwh_corregido=120.0, cita=CITA_COPIHUE.replace("80 MWh", "120 MWh"))
    fallos = capacidades.validar_correccion(c, mw, CONFIG, {"P0088": (None, 120.0)})
    assert fallos == ([] if fuera is None else
                      [f"la duración final ({fuera} h) queda fuera de 0.5 a 12 h"])


def test_factor_libre_exige_que_mwh_corregido_sea_mapa_por_factor():
    assert capacidades.validar_correccion(copihue(factor=0.5), 20, CONFIG, CONFIRMA_COPIHUE) == [
        "mwh_corregido 80 no es mwh_mapa 100 por el factor 0.5 (±1 %)"]


@pytest.mark.parametrize("factor", [1.0, 1.005, 0.995])
def test_factor_libre_rechaza_el_que_no_cambia_nada(factor):
    c = copihue(mwh_mapa=80.0, mwh_corregido=80.0, factor=factor)
    assert capacidades.validar_correccion(c, 20, CONFIG, CONFIRMA_COPIHUE) == [
        f"factor {factor:g} inválido: no cambia el MWh del mapa (el factor libre es una corrección, "
        "no una confirmación)"]


@pytest.mark.parametrize("factor", [math.inf, -math.inf, math.nan, 0.0, -0.8])
def test_factor_no_finito_cero_o_negativo_se_rechaza(factor):
    mensaje = (f"factor {factor:g} inválido: factor, mwh_mapa y mwh_corregido deben ser números "
               "finitos mayores que 0")
    for confirmadas in (None, CONFIRMA_COPIHUE):
        fallos = capacidades.validar_correccion(copihue(factor=factor), 20, CONFIG, confirmadas)
        assert fallos == [mensaje]


@pytest.mark.parametrize("campo,valor", [("mwh_mapa", 0.0), ("mwh_mapa", -5.0),
                                         ("mwh_mapa", math.inf), ("mwh_corregido", math.nan)])
def test_cifras_no_positivas_o_no_finitas_se_rechazan(campo, valor):
    fallos = capacidades.validar_correccion(copihue(**{campo: valor}), 20, CONFIG, CONFIRMA_COPIHUE)
    assert fallos and fallos[0].startswith("factor 0.8 inválido: factor, mwh_mapa y mwh_corregido")


def test_factor_1000_no_necesita_confirmacion_de_la_dueña():
    assert capacidades.validar_correccion(correccion(), 430, CONFIG, {}) == []


def copihue_en_disco(tmp_path, mes="2026-10", cruce_fuerza="fuerte"):
    """Config, estado (P0088: 20 MW y 100 MWh), registro del `mes` con la fila de Copihue (80 MWh) y
    su cruce; la corrección de `copihue()` pasa a citar la línea de esa fila.

    `cruce_fuerza="debil"` arma un mapa en el que el cruce evalúa débil HOY (R13: la fuerza
    guardada a mano no cuenta, la de hoy sí): el proyecto no se llama igual que la fila del
    registro y solo coinciden región, MWh con error de unidad y una palabra del grupo."""
    from acera import cruces, registro as reg_mod
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / "pais.json").write_text(
        json.dumps({"tolerancia": 0.15, "plantilla_url_reporte": PLANTILLA_REPORTE}), encoding="utf-8")
    p = proyecto("P0088", "BESS Copihue Nuevo", 20, 100.0)
    if cruce_fuerza == "debil":
        p = replace(proyecto("P0088", "Parque Solar Sierra Gorda", 20, 0.08),
                    titular="ANTUKO SOLAR SPA", titular_norm="antuko solar spa")
    estado(tmp_path, p)
    f = reg_mod.FilaRegistro(mes=mes, nombre="BESS Copihue Nuevo", nombre_anterior="",
                             grupo="Antuko Energy", region="Antofagasta", comuna="Sierra Gorda",
                             mw=20.0, mwh=80.0, estado="operacion", fecha_prevista="")
    reg_mod._guardar(tmp_path, [f])
    url = cruces._url_fuente(CONFIG, mes)
    c = cruces.evaluar("Copihue Nuevo", [f], [p], {}, CONFIG, date(2026, 12, 2))
    assert not isinstance(c, str), c
    assert c.fuerza == cruce_fuerza, c  # el cruce guardado es el que `cruzar-nombres` guardaría hoy
    cruces.guardar(tmp_path, c)
    return f, url


def test_errores_acepta_el_factor_libre_confirmado_y_rechaza_sin_confirmar(tmp_path):
    f, url = copihue_en_disco(tmp_path)
    from acera import cruces
    capacidades.guardar(tmp_path, copihue(fuente_url=url, cita=cruces._cita(f)))
    assert capacidades.errores(tmp_path) == [
        f"datos/correcciones_mwh.csv, línea 2 (P0088): factor 0.8 inválido: {MENSAJE_FACTOR}"]
    (tmp_path / "datos" / "capacidades_confirmadas.csv").write_text(
        "id_proyecto,mw,mwh,confirmado_por,fecha,nota\n"
        "P0088,20,80,la persona dueña,2026-12-02,confirmado en el chat\n", encoding="utf-8")
    assert capacidades.errores(tmp_path) == []


def _confirmar_copihue(tmp_path):
    (tmp_path / "datos" / "capacidades_confirmadas.csv").write_text(
        "id_proyecto,mw,mwh,confirmado_por,fecha,nota\n"
        "P0088,20,80,la persona dueña,2026-12-02,confirmado en el chat\n", encoding="utf-8")


def test_errores_oficial_de_un_mes_que_no_esta_en_el_registro_se_rechaza(tmp_path):
    """Hallazgo: factor libre + `oficial` + URL de septiembre + cita inventada pasaba `validar`."""
    f, _ = copihue_en_disco(tmp_path)  # el registro local solo tiene octubre
    url_sep = URL_REPORTE_OCT.replace("octubre", "septiembre")
    capacidades.guardar(tmp_path, copihue(
        fuente_url=url_sep, cita="BESS Copihue Nuevo 20 MW / 80 MWh"))
    _confirmar_copihue(tmp_path)
    problemas = capacidades.errores(tmp_path)
    assert any("P0088" in p and "2026-09" in p and "registro_ministerio.csv" in p
               for p in problemas), problemas


def test_errores_oficial_con_cita_que_no_es_la_linea_del_registro_se_rechaza(tmp_path):
    f, url = copihue_en_disco(tmp_path)
    capacidades.guardar(tmp_path, copihue(fuente_url=url, cita="BESS Copihue Nuevo 20 MW / 80 MWh"))
    _confirmar_copihue(tmp_path)
    assert any("línea del reporte de 2026-10" in p for p in capacidades.errores(tmp_path))


def test_errores_oficial_sin_cruce_fuerte_se_rechaza(tmp_path):
    from acera import cruces
    f, url = copihue_en_disco(tmp_path, cruce_fuerza="debil")
    capacidades.guardar(tmp_path, copihue(fuente_url=url, cita=cruces._cita(f)))
    _confirmar_copihue(tmp_path)
    assert any("no hay un cruce fuerte" in p and "P0088" in p for p in capacidades.errores(tmp_path))


def test_errores_url_del_ministerio_con_otro_tipo_de_fuente_se_rechaza(tmp_path):
    """R13: la URL del reporte del Ministerio exige tipo_fuente oficial; con "prensa" o "empresa"
    la corrección ya no se salta la comprobación contra el registro."""
    from acera import cruces
    f, url = copihue_en_disco(tmp_path)
    capacidades.guardar(tmp_path, copihue(fuente_url=url, cita=cruces._cita(f),
                                          tipo_fuente="prensa"))
    _confirmar_copihue(tmp_path)
    assert any("tipo_fuente debe ser oficial" in p and "prensa" in p
               for p in capacidades.errores(tmp_path)), capacidades.errores(tmp_path)


def test_errores_oficial_ya_registrada_no_se_detiene_por_deriva_del_registro(tmp_path):
    """R13: llega un registro de otro mes sin la fila de Copihue (o con otro nombre): el cruce ya no
    re-evalúa hoy, pero una corrección válida ya registrada no frena `validar` (lo cobra el PR y
    `verificar-datos`)."""
    from dataclasses import replace
    from acera import cruces, registro as reg_mod
    f, url = copihue_en_disco(tmp_path)
    capacidades.guardar(tmp_path, copihue(fuente_url=url, cita=cruces._cita(f)))
    _confirmar_copihue(tmp_path)
    assert capacidades.errores(tmp_path) == []
    reg_mod._guardar(tmp_path, [f, replace(f, mes="2026-11", nombre="BESS Otra Cosa")])
    assert capacidades.errores(tmp_path) == []
    assert cruces.vigentes_de(tmp_path) == []  # y el consumidor estricto sí lo ve


def test_errores_oficial_de_factor_1000_editado_a_mano_tambien_se_comprueba(tmp_path):
    from acera import cruces
    f, url = copihue_en_disco(tmp_path)
    estado(tmp_path, proyecto("P0088", "BESS Copihue Nuevo", 20, 0.08))
    capacidades.guardar(tmp_path, copihue(mwh_mapa=0.08, factor=1000.0, fuente_url=url,
                                          cita="Copihue Nuevo tendrá 80 MWh de almacenamiento"))
    assert any("línea del reporte" in p for p in capacidades.errores(tmp_path))
    ruta = tmp_path / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(
        "Copihue Nuevo tendrá 80 MWh de almacenamiento", cruces._cita(f)), encoding="utf-8")
    assert capacidades.errores(tmp_path) == []  # el caso legítimo (x1000, línea y cruce) pasa


def test_errores_correccion_de_prensa_no_pide_registro(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    assert capacidades.errores(tmp_path) == []


def test_errores_con_confirmadas_danado_no_revienta(tmp_path):
    estado(tmp_path, proyecto("P0088", "BESS Copihue Nuevo", 20, 100.0))
    capacidades.guardar(tmp_path, copihue())
    (tmp_path / "datos" / "capacidades_confirmadas.csv").write_text("id,mwh\nP0088,80\n",
                                                                   encoding="utf-8")
    problemas = capacidades.errores(tmp_path)
    assert any("capacidades_confirmadas.csv" in p and "columnas" in p for p in problemas)


# --- correcciones_mwh.csv ----------------------------------------------------------------------

def test_guardar_y_cargar_ida_y_vuelta(tmp_path):
    c = correccion()
    capacidades.guardar(tmp_path, c)
    assert capacidades.cargar(tmp_path) == [c]
    assert not list((tmp_path / "datos").glob(".tmp-*"))
    capacidades.guardar(tmp_path, c)  # idéntica: no hace nada
    assert capacidades.cargar(tmp_path) == [c]


def test_un_id_solo_una_vez(tmp_path):
    capacidades.guardar(tmp_path, correccion())
    with pytest.raises(ValueError, match="P0098 ya tiene una corrección"):
        capacidades.guardar(tmp_path, correccion(mwh_corregido=3011.0))
    capacidades.guardar(tmp_path, correccion(id_proyecto="P0099"))
    assert [c.id_proyecto for c in capacidades.cargar(tmp_path)] == ["P0098", "P0099"]


def test_cargar_sin_archivo_es_vacio(tmp_path):
    assert capacidades.cargar(tmp_path) == []
    assert capacidades.errores(tmp_path) == []


def estado(tmp_path, *proyectos):
    escribir_estado(tmp_path / "estado", list(proyectos))


def test_errores_de_un_archivo_valido(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    assert capacidades.errores(tmp_path) == []


def test_errores_correcciones_factor_invalido(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    ruta = tmp_path / "datos" / "correcciones_mwh.csv"
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto.replace(",1000,", ",100,"), encoding="utf-8")
    problemas = capacidades.errores(tmp_path)
    assert any("P0098" in p and "factor" in p and "1000" in p for p in problemas)


def test_errores_id_inexistente_tipo_y_columnas(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    ruta = tmp_path / "datos" / "correcciones_mwh.csv"
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto.replace("P0098", "P9999"), encoding="utf-8")
    assert any("P9999" in p and "no existe" in p for p in capacidades.errores(tmp_path))
    ruta.write_text(texto.replace(",prensa,", ",rumor,"), encoding="utf-8")
    assert any("tipo_fuente" in p for p in capacidades.errores(tmp_path))
    ruta.write_text("id_proyecto,mwh\nP0098,3010\n", encoding="utf-8")
    assert any("columnas" in p for p in capacidades.errores(tmp_path))
    ruta.write_text(texto.replace("3010", "mucho"), encoding="utf-8")
    assert any("números" in p for p in capacidades.errores(tmp_path))


def test_errores_id_repetido_a_mano(tmp_path):
    estado(tmp_path, proyecto("P0098", "BESS Elena Fase I", 430, 3.01))
    capacidades.guardar(tmp_path, correccion())
    ruta = tmp_path / "datos" / "correcciones_mwh.csv"
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    ruta.write_text("\n".join(lineas + [lineas[1]]) + "\n", encoding="utf-8")
    assert any("más de una vez" in p for p in capacidades.errores(tmp_path))


# --- aplicación --------------------------------------------------------------------------------

FILAS = [fila(2, "Alfa", 100, 400.0), fila(3, "BESS Elena Fase I", 430, 3.01),
         fila(4, "Gamma", 20, 80.0)]
PARES = {2: "P0001", 3: "P0098", 4: "P0003"}


def test_aplicar_corrige_solo_si_el_mapa_no_cambio():
    c = correccion()
    filas, aplicadas, obsoletas = capacidades.aplicar(FILAS, [c], PARES)
    assert [f.mwh for f in filas] == [400.0, 3010.0, 80.0]
    assert aplicadas == [c] and obsoletas == []
    assert FILAS[1].mwh == 3.01  # la lista original no se toca
    assert filas[1].mw_alm == 430 and filas[1].nombre == "BESS Elena Fase I"
    # el mapa cambió (ACERA lo arregló a otro valor): la corrección no se aplica
    cambiado = [FILAS[0], replace(FILAS[1], mwh=3.5), FILAS[2]]
    filas, aplicadas, obsoletas = capacidades.aplicar(cambiado, [c], PARES)
    assert filas[1].mwh == 3.5 and aplicadas == [] and obsoletas == [c]


def test_aplicar_usa_el_numero_de_fila_del_csv_no_la_posicion():
    # `pares` es fila -> id con el número de línea del CSV (empieza en 2), no el índice de la lista
    filas, aplicadas, _ = capacidades.aplicar(FILAS, [correccion(id_proyecto="P0003", mwh_mapa=80.0,
                                                                  mwh_corregido=80000.0)], PARES)
    assert [f.mwh for f in filas] == [400.0, 3.01, 80000.0] and len(aplicadas) == 1


def test_aplicar_no_corrige_dos_veces():
    ya_corregido = [FILAS[0], replace(FILAS[1], mwh=3010.0), FILAS[2]]  # ACERA arregló el mapa
    c = correccion()
    filas, aplicadas, obsoletas = capacidades.aplicar(ya_corregido, [c], PARES)
    assert filas[1].mwh == 3010.0 and aplicadas == [] and obsoletas == [c]
    # y aplicar el resultado de aplicar otra vez no lo multiplica de nuevo
    una_vez, _, _ = capacidades.aplicar(FILAS, [c], PARES)
    dos_veces, aplicadas, obsoletas = capacidades.aplicar(una_vez, [c], PARES)
    assert dos_veces[1].mwh == 3010.0 and obsoletas == [c] and aplicadas == []


def test_correccion_de_id_retirado_avisa():
    c = correccion()
    filas, aplicadas, obsoletas = capacidades.aplicar(FILAS[:1], [c], {2: "P0001"})
    assert aplicadas == [] and obsoletas == [c]  # el id ya no está entre los vigentes
    regs = [proyecto("P0001", "Alfa", 100, 400.0),
            proyecto("P0098", "BESS Elena Fase I", 430, 3.01, retirado=True)]
    avisos = capacidades.avisos(obsoletas, regs)
    assert len(avisos) == 1 and "P0098" in avisos[0] and "retirado" in avisos[0]
    assert "no existe" in capacidades.avisos([c], regs[:1])[0]
    assert capacidades.avisos([c], [proyecto("P0098", "Elena", 430, 3010.0)]) == []  # obsoleta normal


def test_aplicar_a_registros():
    regs = [proyecto("P0001", "Alfa", 100, 400.0), proyecto("P0098", "Elena", 430, 3.01),
            proyecto("P0098", "Elena", 430, 3.01, retirado=True)]
    nuevos = capacidades.aplicar_a_registros(regs, [correccion()])
    assert [r.mwh for r in nuevos] == [400.0, 3010.0, 3.01]  # el retirado no se corrige
    assert regs[1].mwh == 3.01  # copias


# --- sospechas ---------------------------------------------------------------------------------

def test_sospechas_ordenadas_y_sin_las_corregidas():
    filas = [fila(2, "Alfa", 100, 400.0),
             fila(3, "Elena", 430, 3.01),
             fila(4, "Cochrane", 20, 4.0),
             fila(5, "Pequeña", 10, 0.02),
             fila(6, "Sin MWh", 30, None)]
    ids = {2: "P0001", 3: "P0098", 4: "P0004", 5: "P0005", 6: "P0006"}
    s = capacidades.sospechas(filas, ids, [], CONFIG)
    assert [x[0] for x in s] == ["P0098", "P0005", "P0004"]  # los corregibles primero, por tamaño
    assert s[0][1:3] == ("Elena", 3.01) and s[0][3] == pytest.approx(0.007, abs=1e-4)
    con = capacidades.sospechas(filas, ids, [correccion()], CONFIG)
    assert [x[0] for x in con] == ["P0005", "P0004"]


# --- configuración -----------------------------------------------------------------------------

@pytest.mark.parametrize("clave, valor", [("duracion_min", 0), ("duracion_max", "doce"),
                                           ("duracion_sospecha_min", -1),
                                           ("duracion_sospecha_max", None)])
def test_config_de_duraciones_se_valida(clave, valor):
    config = {**entradas.leer_config(RAIZ / "config" / "pais.json"), clave: valor}
    assert any(clave in p for p in entradas._validar_config(config))


def test_config_de_duraciones_es_opcional_y_el_repo_las_trae():
    config = entradas.leer_config(RAIZ / "config" / "pais.json")
    for clave, valor in capacidades.DURACIONES.items():
        assert config[clave] == valor
    sin = {k: v for k, v in config.items() if not k.startswith("duracion_")}
    assert entradas._validar_config(sin) == []
    orden = {**config, "duracion_min": 20}
    assert any("duracion_min" in p for p in entradas._validar_config(orden))


# --- capacidades_confirmadas.csv ---------------------------------------------------------------

CONFIRMADAS = "id_proyecto,mw,mwh,confirmado_por,fecha,nota"


def escribir_confirmadas(tmp_path, *lineas, cabecera=CONFIRMADAS):
    ruta = tmp_path / "datos" / "capacidades_confirmadas.csv"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join([cabecera, *lineas]) + "\n", encoding="utf-8")


def test_cargar_confirmadas_sin_archivo_es_vacio(tmp_path):
    assert capacidades.cargar_confirmadas(tmp_path) == {}
    assert capacidades.errores_confirmadas(tmp_path) == []


def test_cargar_confirmadas_lee_mw_y_mwh_y_acepta_mw_vacio(tmp_path):
    estado(tmp_path, proyecto("P0001", "BESS Las Salinas", 200, 800),
           proyecto("P0002", "BESS Copihue Nuevo", 20, 100))
    escribir_confirmadas(
        tmp_path,
        "P0001,200,800,la persona dueña,2026-12-02,el mapa es correcto; el registro está mal",
        "P0002,,80,la persona dueña,2026-12-02,")
    assert capacidades.cargar_confirmadas(tmp_path) == {"P0001": (200.0, 800.0),
                                                        "P0002": (None, 80.0)}
    assert capacidades.errores_confirmadas(tmp_path) == []


def test_cargar_confirmadas_rechaza_id_inexistente(tmp_path):
    estado(tmp_path, proyecto("P0001", "BESS Las Salinas", 200, 800))
    escribir_confirmadas(tmp_path, "P9999,200,800,la persona dueña,2026-12-02,")
    with pytest.raises(ValueError, match=r"línea 2.*P9999.*no existe"):
        capacidades.cargar_confirmadas(tmp_path)
    assert any("P9999" in p and "no existe" in p for p in capacidades.errores_confirmadas(tmp_path))


@pytest.mark.parametrize("linea, esperado", [
    ("P0001,200,mucho,la persona dueña,2026-12-02,", "números"),
    ("P0001,rápido,800,la persona dueña,2026-12-02,", "números"),
    ("P0001,200,-5,la persona dueña,2026-12-02,", "positivo"),
    ("P0001,200,nan,la persona dueña,2026-12-02,", "positivo"),
    ("P0001,200,,la persona dueña,2026-12-02,", "mwh"),
    ("P0001,200,800,,2026-12-02,", "confirmado_por"),
    ("P0001,200,800,la persona dueña,ayer,", "fecha"),
    ("P0001,200,800,la persona dueña,2026-12-02", "columnas"),
])
def test_cargar_confirmadas_errores_por_linea(tmp_path, linea, esperado):
    estado(tmp_path, proyecto("P0001", "BESS Las Salinas", 200, 800))
    escribir_confirmadas(tmp_path, linea)
    problemas = capacidades.errores_confirmadas(tmp_path)
    assert len(problemas) == 1 and "línea 2" in problemas[0] and esperado in problemas[0]
    with pytest.raises(ValueError, match="línea 2"):
        capacidades.cargar_confirmadas(tmp_path)


def test_cargar_confirmadas_id_duplicado_y_columnas(tmp_path):
    estado(tmp_path, proyecto("P0001", "BESS Las Salinas", 200, 800))
    escribir_confirmadas(tmp_path, "P0001,200,800,la persona dueña,2026-12-02,",
                         "P0001,200,810,la persona dueña,2026-12-03,")
    assert any("línea 3" in p and "más de una vez" in p
               for p in capacidades.errores_confirmadas(tmp_path))
    escribir_confirmadas(tmp_path, "P0001,200,800", cabecera="id_proyecto,mw,mwh")
    assert any("columnas" in p for p in capacidades.errores_confirmadas(tmp_path))


def test_los_errores_de_confirmadas_entran_a_errores_y_a_validar_entrada(tmp_path):
    estado(tmp_path, proyecto("P0001", "BESS Las Salinas", 200, 800))
    escribir_confirmadas(tmp_path, "P9999,200,800,la persona dueña,2026-12-02,")
    assert any("P9999" in p for p in capacidades.errores(tmp_path))
    assert any("P9999" in p for p in entradas.validar_entrada(tmp_path))


# --- distintas: mapa frente a registro ---------------------------------------------------------

URL_REPORTE = ("https://energia.gob.cl/sites/default/files/documentos/"
               "reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf")
CONFIG_C = {"tolerancia": 0.15, "plantilla_url_reporte": URL_REPORTE}
HOY = date(2026, 12, 2)


def fila_reg(nombre, mw, mwh, region="Antofagasta", mes="2026-10", grupo="Grupo Uno"):
    from acera.registro import FilaRegistro
    return FilaRegistro(mes=mes, nombre=nombre, nombre_anterior="", grupo=grupo, region=region,
                        comuna="Comuna", mw=mw, mwh=float(mwh), estado="operacion",
                        fecha_prevista="")


def proy(id_, nombre, mw_alm, mwh, region="Antofagasta", retirado=False):
    return replace(proyecto(id_, nombre, mw_alm, mwh, retirado), region=region)


SALINAS_REG = fila_reg("BESS Las Salinas", 170, 200)
COPIHUE_REG = fila_reg("BESS Copihue Nuevo", 20, 80, region="O'Higgins")
P_SALINAS = proy("P0001", "BESS Las Salinas", 200, 800)
P_COPIHUE = proy("P0002", "BESS Copihue Nuevo", 20, 100, region="O'Higgins")


def distintas(registro, proyectos, config=CONFIG_C):
    return capacidades.distintas(registro, proyectos, {}, config, HOY)


def test_distintas_lista_las_salinas_y_copihue():
    r = distintas([SALINAS_REG, COPIHUE_REG], [P_SALINAS, P_COPIHUE])
    assert [x[:4] for x in r] == [("P0001", "BESS Las Salinas", 800.0, 200.0),
                                  ("P0002", "BESS Copihue Nuevo", 100.0, 80.0)]
    assert r[0][4] == pytest.approx(4.0) and r[1][4] == pytest.approx(1.25)


def test_distintas_no_lista_lo_que_coincide_dentro_de_la_tolerancia():
    cerca = proy("P0002", "BESS Copihue Nuevo", 20, 90, region="O'Higgins")  # 90 frente a 80: 12,5 %
    assert distintas([COPIHUE_REG], [cerca]) == []
    assert distintas([COPIHUE_REG], [cerca], {**CONFIG_C, "tolerancia_cifras": 0.05})[0][:2] == (
        "P0002", "BESS Copihue Nuevo")


def test_distintas_no_usa_la_tolerancia_de_totales():
    lejos = proy("P0002", "BESS Copihue Nuevo", 20, 100, region="O'Higgins")  # 25 % sobre 80
    assert distintas([COPIHUE_REG], [lejos], {**CONFIG_C, "tolerancia": 0.5})[0][:2] == (
        "P0002", "BESS Copihue Nuevo")
    assert distintas([COPIHUE_REG], [lejos], {**CONFIG_C, "tolerancia_cifras": 0.3}) == []


def test_la_cita_de_una_correccion_usa_tolerancia_cifras():
    cita = "El proyecto BESS Elena Fase I de Grenergy tendrá 3.700 MWh de almacenamiento"  # 23 %
    c = correccion(cita=cita)
    assert capacidades.validar_correccion(c, 430, CONFIG) != []
    assert capacidades.validar_correccion(c, 430, {**CONFIG, "tolerancia": 0.5}) != []
    assert capacidades.validar_correccion(c, 430, {**CONFIG, "tolerancia_cifras": 0.3}) == []


def test_distintas_ignora_error_de_unidad():
    elena = fila_reg("BESS Elena Fase I", 430, 3010)
    assert distintas([elena], [proy("P0098", "BESS Elena Fase I", 430, 3.01)]) == []
    assert distintas([fila_reg("BESS Cochrane", 20, 4)],
                     [proy("P0099", "BESS Cochrane", 20, 4000)]) == []  # al revés: mapa en kWh


def test_distintas_ignora_los_que_no_cruzan():
    sin_registro = proy("P0003", "BESS Otro Nombre Muy Distinto", 50, 1000)
    otra_region = proy("P0004", "BESS Las Salinas", 200, 800, region="Atacama")
    retirado = proy("P0005", "BESS Copihue Nuevo", 20, 100, region="O'Higgins", retirado=True)
    assert distintas([SALINAS_REG, COPIHUE_REG], [sin_registro, otra_region, retirado]) == []
    # sin cifra de MWh en el mapa no hay con qué comparar
    assert distintas([SALINAS_REG], [proy("P0001", "BESS Las Salinas", 200, None)]) == []
    # un nombre repetido en el registro es ambiguo: no cruza
    assert distintas([SALINAS_REG, SALINAS_REG], [P_SALINAS]) == []


def test_distintas_usa_el_mes_mas_reciente():
    septiembre = fila_reg("BESS Las Salinas", 170, 800, mes="2026-09")  # septiembre coincidía
    octubre = SALINAS_REG
    assert [x[0] for x in distintas([septiembre, octubre], [P_SALINAS])] == ["P0001"]
    assert distintas([septiembre], [P_SALINAS]) == []  # solo septiembre: coincide
    nuevo = fila_reg("BESS Las Salinas", 170, 800, mes="2026-11")
    assert distintas([octubre, nuevo], [P_SALINAS]) == []  # el último mes ya coincide


def test_distintas_un_cruce_fuerte_por_nombre_basta_aunque_el_mwh_no_coincida():
    r = distintas([SALINAS_REG], [P_SALINAS])
    assert len(r) == 1  # nombre + región cruzan con 800 frente a 200


def test_distintas_usa_el_nombre_anterior_del_registro():
    from acera.registro import FilaRegistro
    estela = FilaRegistro(mes="2026-10", nombre="BESS Estela", nombre_anterior="BESS PFV Aurora Solar",
                          grupo="Zelestra Energy", region="Tarapacá", comuna="Pozo Almonte",
                          mw=None, mwh=935.0, estado="operacion", fecha_prevista="")
    p = proy("P0099", "BESS Estela", 300, 1400, region="Tarapacá")
    assert [x[:2] for x in distintas([estela], [p])] == [("P0099", "BESS Estela")]


# --- confirmadas frente a distintas ------------------------------------------------------------

def test_confirmada_con_el_mapa_correcto_no_se_lista_como_distinta():
    d = distintas([SALINAS_REG, COPIHUE_REG], [P_SALINAS, P_COPIHUE])
    por_revisar, correctas, por_corregir = capacidades.separar_confirmadas(
        d, {"P0001": (200.0, 800.0)}, CONFIG_C)
    assert [x[0] for x in por_revisar] == ["P0002"]
    assert correctas == [("P0001", "BESS Las Salinas", 200.0, 800.0)]  # registro, confirmado
    assert por_corregir == []


def test_confirmada_distinta_del_mapa_sale_como_falta_corregir():
    d = distintas([SALINAS_REG, COPIHUE_REG], [P_SALINAS, P_COPIHUE])
    por_revisar, correctas, por_corregir = capacidades.separar_confirmadas(
        d, {"P0002": (20.0, 80.0)}, CONFIG_C)
    assert [x[0] for x in por_revisar] == ["P0001"]
    assert correctas == []
    assert por_corregir == [("P0002", "BESS Copihue Nuevo", 100.0, 80.0, 80.0)]  # mapa, registro, confirmado


def test_confirmada_que_no_es_distinta_no_aparece_en_ningun_grupo():
    d = distintas([SALINAS_REG], [P_SALINAS])
    assert capacidades.separar_confirmadas(d, {"P0777": (None, 5.0)}, CONFIG_C) == (d, [], [])
    assert capacidades.separar_confirmadas([], {"P0001": (200.0, 800.0)}, CONFIG_C) == ([], [], [])
    assert capacidades.separar_confirmadas(d, {}, CONFIG_C) == (d, [], [])


def test_confirmada_coincide_con_el_mapa_dentro_de_la_tolerancia():
    d = distintas([SALINAS_REG], [P_SALINAS])
    _, correctas, por_corregir = capacidades.separar_confirmadas(
        d, {"P0001": (None, 760.0)}, CONFIG_C)  # 760 frente a 800: 5 %
    assert len(correctas) == 1 and por_corregir == []


@pytest.mark.parametrize("mwh_registro", [0.0, -5.0, float("nan"), float("inf")])
def test_distintas_ignora_un_mwh_de_registro_invalido(mwh_registro):
    mala = fila_reg("BESS Las Salinas", 170, mwh_registro)
    assert distintas([mala], [P_SALINAS]) == []
    assert capacidades.dos_filas([mala], [P_SALINAS], {}, CONFIG_C, HOY) == []


def test_distintas_con_el_mwh_ya_corregido_solo_lista_lo_que_aun_difiere():
    corregido_ok = proy("P0002", "BESS Copihue Nuevo", 20, 80, region="O'Higgins")
    assert distintas([COPIHUE_REG], [corregido_ok]) == []  # corregido a 80 frente a 80: coincide
    corregido_mal = proy("P0002", "BESS Copihue Nuevo", 20, 200, region="O'Higgins")
    assert [x[:4] for x in distintas([COPIHUE_REG], [corregido_mal])] == [
        ("P0002", "BESS Copihue Nuevo", 200.0, 80.0)]
    sin_corregir = proy("P0002", "BESS Copihue Nuevo", 20, 0.08, region="O'Higgins")
    assert distintas([COPIHUE_REG], [sin_corregir]) == []  # error de unidad aún sin corregir


def test_dos_filas_del_registro_para_un_proyecto_se_listan_sin_comparar():
    a = fila_reg("BESS Las Salinas", 100, 100)  # cruza por nombre
    b = fila_reg("BESS Otro Parque Distinto", 100, 810)  # cruza por región, cifra y grupo
    p = proy("P0001", "BESS Las Salinas", 200, 800)
    grupos = {"Grupo Uno": ("titular",)}
    assert capacidades.distintas([a, b], [p], grupos, CONFIG_C, HOY) == []  # sin cifra única
    assert capacidades.dos_filas([a, b], [p], grupos, CONFIG_C, HOY) == [
        ("P0001", "BESS Las Salinas", 800.0,
         (("BESS Las Salinas", 100.0), ("BESS Otro Parque Distinto", 810.0)))]


def test_dos_filas_no_lista_los_proyectos_de_una_sola_fila():
    assert capacidades.dos_filas([SALINAS_REG, COPIHUE_REG], [P_SALINAS, P_COPIHUE], {},
                                 CONFIG_C, HOY) == []
