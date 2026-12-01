"""Dashboard: datos para el navegador (esta sección) y render HTML (sección posterior)."""
import hashlib
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from acera.datos import CAMPOS, Dato
from acera.identidad import Registro
from acera.lectura import Fila
from acera.normalizar import Alias, clave_titular, normalizar_region

# ---------------------------------------------------------------------------
# Datos del dashboard
# ---------------------------------------------------------------------------


def leer_config(ruta: Path) -> dict:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def canonizar_datos(datos: list[Dato], alias: Alias) -> list[Dato]:
    """Copias con el proveedor en su forma canónica (alias "proveedor").

    Se aplica antes de `resolver`, que no conoce los alias: así dos grafías de un mismo
    proveedor no generan una discrepancia falsa. Los sin_dato no llevan valor y se dejan igual.
    """
    return [d if d.estado == "sin_dato" else replace(d, valor=alias.canonico("proveedor", d.valor))
            for d in datos]


def _titulares_a_mostrar(filas: list[Fila], alias: Alias | None) -> dict[str, str]:
    """clave de titular -> la grafía que se muestra para todas las filas con esa clave.

    Titulares que solo difieren en mayúsculas o puntuación ("Engie Energía Chile S.A." y "ENGIE
    Energía Chile S.A.") son uno solo para el ranking de generadoras. La grafía es la más
    frecuente entre las filas del CSV; a igual frecuencia, la menor en orden lexicográfico
    (determinista, sin tocar `alias.csv`).
    """
    alias = alias or Alias({})
    cuentas: dict[str, Counter] = {}
    for f in filas:
        cuentas.setdefault(clave_titular(alias, f.titular), Counter())[
            alias.canonico("titular", f.titular)] += 1
    return {clave: min(c, key=lambda g: (-c[g], g)) for clave, c in cuentas.items()}


def _proveedor(d: Dato | None, con_interno: bool) -> dict | None:
    if d is None or (d.interno and not con_interno):
        return None
    sin_dato = d.estado == "sin_dato"
    return {
        "valor": "" if sin_dato else d.valor,
        "url": "" if sin_dato or d.interno else d.fuente_url,
        "tipo": d.tipo_fuente,
        "interno": d.interno,
        "estado": d.estado,
        "mwh_byd": d.mwh_byd,
    }


def _fuente(d: Dato) -> dict:
    return {"valor": d.valor, "url": d.fuente_url, "tipo": d.tipo_fuente, "interno": d.interno}


def _discrepancia(disc: dict) -> dict:
    return {"id_proyecto": disc["id_proyecto"], "campo": disc["campo"],
            "ganador": _fuente(disc["ganador"]),
            "otros": [_fuente(d) for d in disc["otros"]],
            "urls": list(disc["urls"])}


def construir_datos(filas: list[Fila], regs: list[Registro], pares: dict[int, str],
                    resueltos: dict[tuple[str, str], Dato], matriz: dict | None, hoy: date,
                    con_interno: bool, *, config: dict, alias: Alias | None = None,
                    discrepancias: list[dict] | None = None,
                    sin_asociar: list[dict] | None = None) -> dict:
    """Estructura JSON-segura que consume el dashboard; una entrada por fila del CSV.

    `pares` es fila -> id (de `asignar_ids`); `regs` se acepta por simetría con esa llamada y
    no se usa: el dashboard muestra lo que dice el CSV. Sin `con_interno` el resultado no
    contiene ningún dato interno, aunque `resueltos`, `discrepancias` o `sin_asociar` lo traigan.
    """
    proyectos = []
    titulares = _titulares_a_mostrar(filas, alias)
    for f in filas:
        id_ = pares[f.fila]
        titular = titulares[clave_titular(alias or Alias({}), f.titular)]
        p = {"id": id_, "nombre": f.nombre, "estado": f.estado, "tecnologia": f.tecnologia,
             "mw": f.mw, "mw_alm": f.mw_alm, "mwh": f.mwh, "titular": titular,
             "region": normalizar_region(f.region)}
        for campo in CAMPOS:
            p[campo] = _proveedor(resueltos.get((id_, campo)), con_interno)
        proyectos.append(p)

    discs = [d for d in (discrepancias or [])
             if con_interno or not any(x.interno for x in (d["ganador"], *d["otros"]))]
    return {
        "generado": hoy.isoformat(),
        "con_interno": con_interno,
        "estados": list(config["estados"]),
        "estados_por_defecto": list(config["estados_por_defecto"]),
        "proyectos": proyectos,
        "matriz": ({"periodo": matriz["periodo"], "gwh": matriz["gwh_bess"],
                    "pct": matriz["pct_electricidad"]} if matriz else None),
        "discrepancias": [_discrepancia(d) for d in discs],
        "sin_asociar": list(sin_asociar or []) if con_interno else [],
    }


def hash_entradas(raiz: Path) -> str:
    """sha256 de las entradas que determinan el dashboard (ruta relativa + contenido).

    CSV del mapa, boletines, links y `datos/*.csv` salvo la matriz, que se deriva de los
    boletines. Los archivos ausentes se ignoran.
    """
    raiz = Path(raiz)
    rutas = [raiz / "entrada" / "Mapa de Proyectos ACERA.csv", raiz / "entrada" / "links.txt"]
    boletines = raiz / "entrada" / "boletines"
    if boletines.is_dir():
        rutas += [r for r in boletines.iterdir() if r.is_file()]
    datos = raiz / "datos"
    if datos.is_dir():
        rutas += [r for r in datos.glob("*.csv")
                  if r.is_file() and r.name != "matriz_energia.csv"]
    h = hashlib.sha256()
    for ruta in sorted({r for r in rutas if r.is_file()}):
        rel = ruta.relative_to(raiz).as_posix().encode("utf-8")
        contenido = ruta.read_bytes()
        h.update(len(rel).to_bytes(8, "big") + rel)
        h.update(len(contenido).to_bytes(8, "big") + contenido)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Render HTML
# ---------------------------------------------------------------------------

SCRIPTS = ("metricas.js", "mapa.js", "app.js")  # orden de inclusión; los ausentes se omiten
_MARCADOR = re.compile(r"<!--(ESTILOS|AVISO|DATOS|SCRIPTS)-->")
AVISO_INTERNO = ('<p class="aviso-interno" role="note">Versión con datos internos de BYD — '
                 'los valores marcados «interno» no son públicos</p>')


def _json_en_script(obj) -> str:
    """JSON apto para un <script type="application/json">: sin `<` ni separadores de línea."""
    texto = json.dumps(obj, ensure_ascii=False, allow_nan=False)
    return (texto.replace("<", "\\u003c")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _bloque_json(id_: str, obj) -> str:
    return f'<script type="application/json" id="{id_}">{_json_en_script(obj)}</script>'


def _sin_cierre(texto: str, etiqueta: str, nombre: str) -> str:
    if f"</{etiqueta}" in texto.lower():
        raise ValueError(f"{nombre} contiene '</{etiqueta}' y rompería el HTML")
    return texto


def render_html(datos: dict, plantilla_dir: Path) -> str:
    """HTML autocontenido: plantilla + CSS, datos JSON y scripts inline (sin red).

    NaN o infinito en `datos` levantan ValueError (`allow_nan=False`): una cifra inválida no
    se publica. `regiones.json` se incrusta solo si existe.
    """
    plantilla_dir = Path(plantilla_dir)
    plantilla = (plantilla_dir / "dashboard.html").read_text(encoding="utf-8")
    css_ruta = plantilla_dir / "dashboard.css"
    css = css_ruta.read_text(encoding="utf-8") if css_ruta.is_file() else ""
    datos_html = _bloque_json("datos", datos)
    regiones = plantilla_dir / "regiones.json"
    if regiones.is_file():
        with open(regiones, encoding="utf-8") as f:
            datos_html += "\n" + _bloque_json("regiones", json.load(f))
    scripts = []
    for nombre in SCRIPTS:
        ruta = plantilla_dir / nombre
        if ruta.is_file():
            fuente = _sin_cierre(ruta.read_text(encoding="utf-8"), "script", nombre)
            scripts.append(f"<script>\n{fuente}\n</script>")
    partes = {
        "ESTILOS": f"<style>\n{_sin_cierre(css, 'style', 'dashboard.css')}\n</style>",
        "AVISO": AVISO_INTERNO if datos.get("con_interno") else "",
        "DATOS": datos_html,
        "SCRIPTS": "\n".join(scripts),
    }
    encontrados = _MARCADOR.findall(plantilla)
    if sorted(encontrados) != sorted(partes):
        raise ValueError(f"dashboard.html debe tener cada marcador una vez: {sorted(partes)}")
    # Una sola pasada: el contenido insertado no se vuelve a escanear.
    return _MARCADOR.sub(lambda m: partes[m.group(1)], plantilla)
