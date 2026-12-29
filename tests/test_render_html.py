import json
import re
import shutil
from pathlib import Path

import pytest

from acera.render import render_html
from render_fixture import NOMBRE_XSS, datos_fixture

PLANTILLA = Path(__file__).resolve().parents[1] / "plantilla"
BANNER = "Versión con datos internos de BYD"


def bloque_json(html: str, id_: str) -> str:
    m = re.search(rf'<script type="application/json" id="{id_}">(.*?)</script>', html, re.S)
    assert m, f"falta el bloque {id_}"
    return m.group(1)


def copia_plantilla(tmp_path: Path) -> Path:
    destino = tmp_path / "plantilla"
    shutil.copytree(PLANTILLA, destino, ignore=shutil.ignore_patterns("tests"))
    return destino


def test_html_autocontenido():
    html = render_html(datos_fixture(), PLANTILLA)
    # ningún recurso externo: src/href/@import/url() a http(s), ni CDN
    assert not re.search(r"""(src|href)\s*=\s*["']?\s*(https?:)?//""", html, re.I)
    assert not re.search(r"""url\(\s*["']?\s*(https?:)?//""", html, re.I)
    assert "@import" not in html
    assert "cdn" not in html.lower()
    assert "<!--DATOS-->" not in html and "<!--SCRIPTS-->" not in html
    assert "<!--ESTILOS-->" not in html


def test_nombre_con_script_no_rompe():
    html = render_html(datos_fixture(), PLANTILLA)
    assert "</script><script>alert" not in html
    datos = json.loads(bloque_json(html, "datos"))
    assert datos["proyectos"][1]["nombre"] == NOMBRE_XSS
    assert datos == datos_fixture()


def test_separadores_de_linea_escapados():
    d = datos_fixture()
    d["proyectos"][0]["nombre"] = "a b c"
    html = render_html(d, PLANTILLA)
    assert " " not in html and " " not in html
    assert json.loads(bloque_json(html, "datos"))["proyectos"][0]["nombre"] == "a b c"


@pytest.mark.parametrize("malo", [float("nan"), float("inf"), float("-inf")])
def test_nan_o_infinito_levanta(malo):
    d = datos_fixture()
    d["proyectos"][0]["mwh"] = malo
    with pytest.raises(ValueError):
        render_html(d, PLANTILLA)


def test_banner_interno_solo_con_interno():
    assert BANNER in render_html(datos_fixture(con_interno=True), PLANTILLA)
    assert BANNER not in render_html(datos_fixture(con_interno=False), PLANTILLA)


def test_regiones_solo_si_existe(tmp_path):
    dir_ = copia_plantilla(tmp_path)
    (dir_ / "regiones.json").unlink(missing_ok=True)
    assert 'id="regiones"' not in render_html(datos_fixture(), dir_)
    (dir_ / "regiones.json").write_text('{"tipo": "<x>"}', encoding="utf-8")
    html = render_html(datos_fixture(), dir_)
    assert json.loads(bloque_json(html, "regiones")) == {"tipo": "<x>"}


def test_orden_de_scripts_y_omision(tmp_path):
    dir_ = copia_plantilla(tmp_path)
    (dir_ / "mapa.js").write_text("/*MARCA-MAPA*/", encoding="utf-8")
    html = render_html(datos_fixture(), dir_)
    i_datos = html.index('id="datos"')
    i_met = html.index("Funciones puras, sin DOM")  # cabecera de metricas.js
    i_mapa = html.index("/*MARCA-MAPA*/")
    i_app = html.index("function render(")
    assert i_datos < i_met < i_mapa < i_app
    (dir_ / "mapa.js").unlink()
    assert "/*MARCA-MAPA*/" not in render_html(datos_fixture(), dir_)


def test_css_inline():
    html = render_html(datos_fixture(), PLANTILLA)
    css = (PLANTILLA / "dashboard.css").read_text(encoding="utf-8")
    assert "<style>" in html and css.strip() in html
    assert '<link' not in html


def test_script_con_cierre_en_fuente_levanta(tmp_path):
    dir_ = copia_plantilla(tmp_path)
    (dir_ / "mapa.js").write_text('const x = "</script>";', encoding="utf-8")
    with pytest.raises(ValueError):
        render_html(datos_fixture(), dir_)


def test_app_js_sin_innerhtml():
    fuente = (PLANTILLA / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in fuente and "outerHTML" not in fuente
    assert "insertAdjacentHTML" not in fuente and "document.write" not in fuente


# --- marca de capacidad corregida ---

def test_pie_de_tabla_explica_el_simbolo():
    html = render_html(datos_fixture(), PLANTILLA)
    assert ("† Capacidad corregida respecto al mapa de ACERA; pasa el cursor para ver el valor "
            "original y la fuente.") in html
    # el pie está después de la tabla y antes del pie de la página
    assert html.index('id="tabla"') < html.index("† Capacidad corregida") < html.index('class="pie"')


def test_la_marca_de_correccion_llega_al_json_del_html():
    d = datos_fixture()
    p = d["proyectos"][2]
    p.update(corregido=True, mwh_mapa=0.08, mwh=80.0, fuente_url="https://oficial.example/r.pdf",
             tipo_fuente="oficial")
    datos = json.loads(bloque_json(render_html(d, PLANTILLA), "datos"))
    assert datos["proyectos"][2]["corregido"] is True and datos["proyectos"][2]["mwh_mapa"] == 0.08


def test_la_plantilla_dibuja_la_marca_sin_innerhtml():
    app = (PLANTILLA / "app.js").read_text(encoding="utf-8")
    assert "notaCorreccion" in app and "†" in app
    assert "innerHTML" not in app


# --- Task 9: matriz instalada ---

def test_html_sin_interno_muestra_la_capacidad_instalada():
    html = render_html(datos_fixture(con_interno=False), PLANTILLA)
    assert "Capacidad instalada por tecnología" in html and "Matriz eléctrica instalada" not in html
    assert html.index('id="t-capacidad"') < html.index('id="t-filtros"')  # por encima del selector de estados
    pot = json.loads(bloque_json(html, "datos"))["matriz"]["potencia"]
    assert pot["total_mw"] == 40552.0 and len(pot["por_tecnologia"]) == 5
    assert pot["almacenamiento_mwh"] == 3438.0


def test_la_capacidad_dibuja_sin_innerhtml_y_trae_su_css():
    app = (PLANTILLA / "app.js").read_text(encoding="utf-8")
    assert "dibujarCapacidad" in app and "innerHTML" not in app
    assert "cap-fila" in (PLANTILLA / "dashboard.css").read_text(encoding="utf-8")
