"""Polígonos de regiones para el mapa: formato de plantilla/regiones.json y su generador."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from acera.lectura import leer_csv
from acera.normalizar import REGIONES, normalizar_region
from acera.render import render_html
from render_fixture import datos_fixture

RAIZ = Path(__file__).resolve().parents[1]
PLANTILLA = RAIZ / "plantilla"
REGIONES_JSON = PLANTILLA / "regiones.json"
HERRAMIENTA = RAIZ / "tools" / "simplificar_regiones.py"
CSV = RAIZ / "entrada" / "Mapa de Proyectos ACERA.csv"

sys.path.insert(0, str(RAIZ / "tools"))
import simplificar_regiones as sr  # noqa: E402


def dentro(x, y, anillos):
    """Punto en polígono, regla par-impar (independiente de la implementación bajo prueba)."""
    en = False
    for anillo in anillos:
        for i in range(len(anillo)):
            x1, y1 = anillo[i]
            x2, y2 = anillo[(i + 1) % len(anillo)]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                en = not en
    return en


# --- el archivo real -----------------------------------------------------------------------

@pytest.fixture(scope="module")
def regiones():
    return json.loads(REGIONES_JSON.read_text(encoding="utf-8"))


def test_las_16_claves_son_las_regiones_cortas_del_csv(regiones):
    del_csv = {normalizar_region(f.region) for f in leer_csv(CSV)}
    assert len(del_csv) == 16
    assert set(regiones) == del_csv == set(REGIONES.values())


def test_cada_region_tiene_d_bbox_anillos_y_centro(regiones):
    for nombre, r in regiones.items():
        assert set(r) == {"d", "bbox", "anillos", "centro"}, nombre
        assert r["d"].startswith("M") and r["d"].endswith("Z"), nombre
        x0, y0, x1, y1 = r["bbox"]
        assert x0 < x1 and y0 < y1, nombre
        assert r["anillos"], nombre
        for anillo in r["anillos"]:
            assert len(anillo) >= 3, nombre
            assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in anillo), nombre
        cx, cy = r["centro"]
        assert x0 <= cx <= x1 and y0 <= cy <= y1, nombre
        assert dentro(cx, cy, r["anillos"]), f"{nombre}: el centro cae fuera del polígono"


def test_el_path_d_tiene_un_subtrazado_por_anillo(regiones):
    for nombre, r in regiones.items():
        assert r["d"].count("M") == len(r["anillos"]), nombre
        assert r["d"].count("Z") == len(r["anillos"]), nombre


def test_tamano_maximo(regiones):
    assert REGIONES_JSON.stat().st_size <= 150 * 1024


def test_render_html_incrusta_regiones(regiones):
    html = render_html(datos_fixture(), PLANTILLA)
    m = re.search(r'<script type="application/json" id="regiones">(.*?)</script>', html, re.S)
    assert m
    assert json.loads(m.group(1)) == regiones


# --- el generador --------------------------------------------------------------------------

def anillo(x0, y0, x1, y1):
    """Rectángulo cerrado en lon/lat (sentido antihorario, como GeoJSON)."""
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def feature(iso, poligonos):
    return {"type": "Feature", "properties": {"iso_3166_2": iso, "name": iso},
            "geometry": {"type": "MultiPolygon", "coordinates": poligonos}}


def geojson_sintetico():
    return {"type": "FeatureCollection", "features": [
        # una parte grande con un hueco, una isla minúscula y una isla oceánica al oeste
        feature("CL-AP", [
            [anillo(-71, -20, -69, -17), anillo(-70.4, -18.8, -69.6, -18.2)],
            [anillo(-70.5, -16.6, -70.495, -16.595)],
            [anillo(-109.5, -27.2, -109.2, -27.0)],
        ]),
        feature("CL-TA", [[anillo(-70, -23, -68, -20)]]),
        feature("XX-ZZ", [[anillo(0, 0, 1, 1)]]),  # no es una de las 16: se ignora
    ]}


def ejecutar(tmp_path, nombre_salida, *extra, entrada=None):
    if entrada is None:
        entrada = tmp_path / "entrada.geojson"
        entrada.write_text(json.dumps(geojson_sintetico()), encoding="utf-8")
    salida = tmp_path / nombre_salida
    r = subprocess.run([sys.executable, str(HERRAMIENTA), "--entrada", str(entrada),
                        "--salida", str(salida), *extra], capture_output=True, text=True)
    return r, salida


def test_formato_documentado_y_determinista(tmp_path):
    r1, s1 = ejecutar(tmp_path, "a.json", "--parcial")
    r2, s2 = ejecutar(tmp_path, "b.json", "--parcial")
    assert r1.returncode == 0, r1.stderr
    assert s1.read_bytes() == s2.read_bytes()
    datos = json.loads(s1.read_text(encoding="utf-8"))
    assert list(datos) == ["Arica y Parinacota", "Tarapacá"]  # solo las que están en la entrada
    ap = datos["Arica y Parinacota"]
    assert set(ap) == {"d", "bbox", "anillos", "centro"}
    # parte grande + hueco = 2 anillos; la isla minúscula y la oceánica no entran
    assert len(ap["anillos"]) == 2
    assert ap["d"].count("M") == 2
    x0, y0, x1, y1 = ap["bbox"]
    hueco = min(ap["anillos"], key=lambda a: max(x for x, _ in a) - min(x for x, _ in a))
    cx, cy = ap["centro"]
    assert x0 <= cx <= x1 and y0 <= cy <= y1
    assert dentro(cx, cy, ap["anillos"])
    assert not dentro(cx, cy, [hueco])  # el centro no cae dentro del hueco


def test_proyeccion_y_origen(tmp_path):
    r, salida = ejecutar(tmp_path, "p.json", "--parcial", "--alto", "1000")
    assert r.returncode == 0, r.stderr
    datos = json.loads(salida.read_text(encoding="utf-8"))
    # la extensión norte-sur de lo que se dibuja mide `alto` y empieza en y = 0
    y0 = min(r_["bbox"][1] for r_ in datos.values())
    y1 = max(r_["bbox"][3] for r_ in datos.values())
    x0 = min(r_["bbox"][0] for r_ in datos.values())
    assert y0 == pytest.approx(0, abs=0.2) and y1 == pytest.approx(1000, abs=0.2)
    assert x0 == pytest.approx(0, abs=0.2)
    # Arica (sur de la franja norte) queda más arriba (y menor) que Tarapacá
    assert datos["Arica y Parinacota"]["bbox"][1] < datos["Tarapacá"]["bbox"][1]


def test_faltan_regiones_sin_parcial(tmp_path):
    r, salida = ejecutar(tmp_path, "x.json")
    assert r.returncode != 0
    assert "faltan" in r.stderr.lower()
    assert not salida.exists()


def test_orden_de_regiones_estable_con_entrada_desordenada(tmp_path):
    g = geojson_sintetico()
    g["features"].reverse()
    entrada = tmp_path / "rev.geojson"
    entrada.write_text(json.dumps(g), encoding="utf-8")
    r, s = ejecutar(tmp_path, "rev.json", "--parcial", entrada=entrada)
    r0, s0 = ejecutar(tmp_path, "norm.json", "--parcial")
    assert r.returncode == 0 and s.read_bytes() == s0.read_bytes()


def test_claves_del_generador_son_las_regiones_cortas():
    assert set(sr.REGION_POR_ISO.values()) == set(REGIONES.values())
    assert len(sr.REGION_POR_ISO) == 16


def test_douglas_peucker():
    recta = [(0, 0), (1, 0.01), (2, -0.01), (3, 0)]
    assert sr.douglas_peucker(recta, 0.1) == [(0, 0), (3, 0)]
    pico = [(0, 0), (1, 5), (2, 0)]
    assert sr.douglas_peucker(pico, 0.1) == pico
    assert sr.douglas_peucker([(0, 0), (1, 1)], 10) == [(0, 0), (1, 1)]


def test_simplificar_anillo_cerrado_conserva_la_forma():
    # un cuadrado con muchos puntos colineales se reduce a sus 4 esquinas
    puntos = [(float(i), 0.0) for i in range(10)] + [(10.0, float(i)) for i in range(10)] \
        + [(10.0 - i, 10.0) for i in range(10)] + [(0.0, 10.0 - i) for i in range(10)]
    s = sr.simplificar_anillo(puntos, 0.1)
    assert sorted(s) == [(0.0, 0.0), (0.0, 10.0), (10.0, 0.0), (10.0, 10.0)]
