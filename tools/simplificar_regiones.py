#!/usr/bin/env python3
"""Simplifica los límites regionales (GeoJSON) al JSON compacto que dibuja el mapa.

Uso:
    python3 tools/simplificar_regiones.py --entrada ne_10m_admin_1_states_provinces.geojson \\
        --salida plantilla/regiones.json

Lee un GeoJSON local (la descarga está en docs/mapa-fuente.md; este script no usa la red) y
conserva las features cuya propiedad `iso_3166_2` es una de las 16 regiones de REGION_POR_ISO.

Pasos: descarta las partes que quedan al oeste de --lon-min (islas oceánicas), proyecta
(equirectangular con corrección cos(latitud media): x = (lon - lon_min) * k * cos(lat0),
y = (lat_max - lat) * k, con k tal que el alto del dibujo mide --alto unidades), simplifica cada
anillo con Douglas-Peucker (--tolerancia, en unidades), descarta las partes y los huecos de
menos de --area-minima unidades² (siempre se conserva la parte mayor de cada región) y redondea a
1 decimal.

Salida: un objeto JSON con exactamente las regiones encontradas, de norte a sur, cada una:
    {"d": "<path SVG, un M…Z por anillo>", "bbox": [x0, y0, x1, y1],
     "centro": [x, y], "anillos": [[[x, y], …], …]}
`anillos` incluye partes y huecos (sin repetir el primer punto al final): un punto está dentro
si cae en un número impar de anillos (regla par-impar). `centro` es un punto interior bien
alejado del borde, para usarlo de último recurso. El viewBox del dibujo se obtiene en el
navegador como la unión de los `bbox`. La salida es determinista.
"""
import argparse
import json
import math
import sys
from pathlib import Path

# Código ISO 3166-2 de la división -> nombre corto de la región (los de acera.normalizar).
# El orden es el de salida: de norte a sur.
REGION_POR_ISO = {
    "CL-AP": "Arica y Parinacota",
    "CL-TA": "Tarapacá",
    "CL-AN": "Antofagasta",
    "CL-AT": "Atacama",
    "CL-CO": "Coquimbo",
    "CL-VS": "Valparaíso",
    "CL-RM": "Metropolitana",
    "CL-LI": "O'Higgins",
    "CL-ML": "Maule",
    "CL-NB": "Ñuble",
    "CL-BI": "Biobío",
    "CL-AR": "Araucanía",
    "CL-LR": "Los Ríos",
    "CL-LL": "Los Lagos",
    "CL-AI": "Aysén",
    "CL-MA": "Magallanes",
}


# --- geometría ------------------------------------------------------------------------------

def _distancia_a_segmento(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    largo2 = dx * dx + dy * dy
    if largo2 == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / largo2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def douglas_peucker(puntos, tolerancia):
    """Línea abierta simplificada; conserva siempre el primer y el último punto."""
    n = len(puntos)
    if n < 3:
        return list(puntos)
    mantener = [False] * n
    mantener[0] = mantener[-1] = True
    pila = [(0, n - 1)]
    while pila:
        i, j = pila.pop()
        mayor, indice = 0.0, -1
        for k in range(i + 1, j):
            d = _distancia_a_segmento(puntos[k], puntos[i], puntos[j])
            if d > mayor:
                mayor, indice = d, k
        if indice != -1 and mayor > tolerancia:
            mantener[indice] = True
            pila.append((i, indice))
            pila.append((indice, j))
    return [p for p, m in zip(puntos, mantener) if m]


def simplificar_anillo(puntos, tolerancia):
    """Anillo (sin repetir el primer punto) simplificado: se parte en el punto más lejano al
    primero y se simplifican las dos mitades como líneas abiertas."""
    if len(puntos) < 4:
        return list(puntos)
    lejano = max(range(1, len(puntos)),
                 key=lambda k: (math.hypot(puntos[k][0] - puntos[0][0],
                                           puntos[k][1] - puntos[0][1]), -k))
    mitad1 = douglas_peucker(puntos[:lejano + 1], tolerancia)
    mitad2 = douglas_peucker(puntos[lejano:] + [puntos[0]], tolerancia)
    return mitad1[:-1] + mitad2[:-1]


def area_firmada(anillo):
    n = len(anillo)
    return sum(anillo[i][0] * anillo[(i + 1) % n][1] - anillo[(i + 1) % n][0] * anillo[i][1]
               for i in range(n)) / 2


def dentro(x, y, anillos):
    """Punto en polígono con regla par-impar sobre todos los anillos (partes y huecos)."""
    en = False
    for anillo in anillos:
        n = len(anillo)
        for i in range(n):
            x1, y1 = anillo[i]
            x2, y2 = anillo[(i + 1) % n]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                en = not en
    return en


def distancia_al_borde(x, y, anillos):
    return min(_distancia_a_segmento((x, y), a[i], a[(i + 1) % len(a)])
               for a in anillos for i in range(len(a)))


def centro_interior(anillos):
    """Punto dentro del polígono lo más lejos posible del borde (búsqueda en rejilla y
    refinamiento; no es el óptimo exacto pero sí interior y determinista)."""
    xs = [x for a in anillos for x, _ in a]
    ys = [y for a in anillos for _, y in a]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    paso = max(x1 - x0, y1 - y0) / 30
    mejor, mejor_d = None, -1.0
    y = y0
    while y <= y1:
        x = x0
        while x <= x1:
            if dentro(x, y, anillos):
                d = distancia_al_borde(x, y, anillos)
                if d > mejor_d:
                    mejor, mejor_d = (x, y), d
            x += paso
        y += paso
    if mejor is None:  # región más fina que la rejilla: cualquier vértice sirve
        return anillos[0][0]
    for _ in range(3):
        paso /= 3
        cx, cy = mejor
        for i in range(-3, 4):
            for j in range(-3, 4):
                x, y = cx + i * paso, cy + j * paso
                if dentro(x, y, anillos):
                    d = distancia_al_borde(x, y, anillos)
                    if d > mejor_d:
                        mejor, mejor_d = (x, y), d
    return mejor


# --- lectura y proyección -------------------------------------------------------------------

def _poligonos(geometria):
    """Lista de polígonos; cada uno es [exterior, hueco, …] con anillos de [lon, lat]."""
    if geometria["type"] == "Polygon":
        return [geometria["coordinates"]]
    if geometria["type"] == "MultiPolygon":
        return geometria["coordinates"]
    return []


def _sin_cierre(anillo):
    pts = [(float(p[0]), float(p[1])) for p in anillo]
    return pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts


def leer_regiones(geojson, lon_min):
    """{nombre corto: [polígono, …]} con anillos en (lon, lat), sin las partes de las islas
    oceánicas (todo punto al oeste de lon_min)."""
    por_region = {}
    for f in geojson["features"]:
        nombre = REGION_POR_ISO.get(str((f.get("properties") or {}).get("iso_3166_2", "")).strip())
        if nombre is None or not f.get("geometry"):
            continue
        for poligono in _poligonos(f["geometry"]):
            anillos = [_sin_cierre(a) for a in poligono]
            if not anillos or not anillos[0]:
                continue
            if max(lon for lon, _ in anillos[0]) < lon_min:
                continue
            por_region.setdefault(nombre, []).append(anillos)
    return por_region


def _extension(por_region):
    pts = [p for polis in por_region.values() for poli in polis for p in poli[0]]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return min(lons), max(lons), min(lats), max(lats)


def _proyector(ext, alto):
    lon0, _, lat_min, lat_max = ext
    k = alto / (lat_max - lat_min)
    c = math.cos(math.radians((lat_min + lat_max) / 2))
    return k, (lambda lon, lat: ((lon - lon0) * k * c, (lat_max - lat) * k))


def _redondear(v):
    r = round(v, 1)
    return 0.0 if r == 0 else r


def _num(v):
    return int(v) if v == int(v) else v


def _texto(v):
    t = f"{v:.1f}"
    return t[:-2] if t.endswith(".0") else t


def _limpiar(anillo):
    """Redondea a 1 decimal y quita puntos repetidos consecutivos."""
    out = []
    for x, y in anillo:
        p = (_redondear(x), _redondear(y))
        if not out or out[-1] != p:
            out.append(p)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def construir(geojson, *, lon_min, alto, tolerancia, area_minima, parcial=False):
    por_region = leer_regiones(geojson, lon_min)
    faltan = [n for n in REGION_POR_ISO.values() if n not in por_region]
    if faltan and not parcial:
        raise SystemExit(f"Faltan regiones en la entrada: {', '.join(faltan)}")
    if not por_region:
        raise SystemExit("La entrada no trae ninguna región reconocible (iso_3166_2)")

    # 1) Escala provisional con todo lo que queda al este de lon_min, solo para medir el área
    #    mínima en unidades; así las islas minúsculas no fijan el origen del dibujo.
    k0, proy0 = _proyector(_extension(por_region), alto)
    c0 = math.cos(math.radians(sum(_extension(por_region)[2:]) / 2))
    umbral_grados2 = area_minima / (k0 * k0 * c0)

    def area_grados2(poli):
        return abs(area_firmada(poli[0]))

    for nombre, polis in por_region.items():
        mayor = max(polis, key=area_grados2)
        por_region[nombre] = [p for p in polis if p is mayor or area_grados2(p) >= umbral_grados2]

    # 2) Proyección definitiva con las partes que sobreviven.
    _, proy = _proyector(_extension(por_region), alto)
    salida = {}
    for nombre in REGION_POR_ISO.values():
        if nombre not in por_region:
            continue
        anillos = []
        mayor_area, mayor_idx = -1.0, 0
        for poli in por_region[nombre]:
            for i, geo in enumerate(poli):
                xy = [proy(lon, lat) for lon, lat in geo]
                s = _limpiar(simplificar_anillo(xy, tolerancia))
                a = abs(area_firmada(s)) if len(s) >= 3 else 0.0
                if len(s) < 3 or a == 0:
                    continue
                if i == 0:  # parte exterior
                    if a > mayor_area:
                        mayor_area, mayor_idx = a, len(anillos)
                elif a < area_minima:  # hueco insignificante
                    continue
                anillos.append((i == 0, a, s))
        # una parte exterior pequeña solo se conserva si es la mayor de la región
        anillos = [(ext, a, s) for n, (ext, a, s) in enumerate(anillos)
                   if not ext or a >= area_minima or n == mayor_idx]
        rings = [s for _, _, s in anillos]
        xs = [x for s in rings for x, _ in s]
        ys = [y for s in rings for _, y in s]
        bbox = [math.floor(min(xs) * 10) / 10, math.floor(min(ys) * 10) / 10,
                math.ceil(max(xs) * 10) / 10, math.ceil(max(ys) * 10) / 10]
        cx, cy = centro_interior(rings)
        d = "".join("M" + " ".join(f"{_texto(x)} {_texto(y)}" for x, y in s) + "Z" for s in rings)
        salida[nombre] = {
            "d": d,
            "bbox": [_num(v) for v in bbox],
            "centro": [_num(_redondear(cx)), _num(_redondear(cy))],
            "anillos": [[[_num(x), _num(y)] for x, y in s] for s in rings],
        }
    return salida


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--entrada", required=True, type=Path, help="GeoJSON local con los límites")
    ap.add_argument("--salida", required=True, type=Path, help="regiones.json a escribir")
    ap.add_argument("--lon-min", type=float, default=-76.0,
                    help="se descartan las partes enteramente al oeste de esta longitud "
                         "(islas oceánicas); por defecto -76")
    ap.add_argument("--alto", type=float, default=1000.0, help="alto del dibujo en unidades")
    ap.add_argument("--tolerancia", type=float, default=0.5,
                    help="tolerancia de Douglas-Peucker, en unidades del dibujo")
    ap.add_argument("--area-minima", type=float, default=2.0,
                    help="área mínima (unidades²) de una parte o hueco")
    ap.add_argument("--parcial", action="store_true",
                    help="no falla si faltan regiones (para pruebas con datos sintéticos)")
    args = ap.parse_args(argv)

    with open(args.entrada, encoding="utf-8") as f:
        geojson = json.load(f)
    datos = construir(geojson, lon_min=args.lon_min, alto=args.alto, tolerancia=args.tolerancia,
                      area_minima=args.area_minima, parcial=args.parcial)
    texto = json.dumps(datos, ensure_ascii=False, separators=(",", ":")) + "\n"
    args.salida.write_text(texto, encoding="utf-8")
    puntos = sum(len(a) for r in datos.values() for a in r["anillos"])
    print(f"{len(datos)} regiones, {puntos} puntos, {len(texto.encode('utf-8'))} bytes "
          f"-> {args.salida}", file=sys.stderr)


if __name__ == "__main__":
    main()
