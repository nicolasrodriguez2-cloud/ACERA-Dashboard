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
from acera.asociacion import tecnologias_asociadas
from acera.lectura import Fila
from acera.generadoras import generadora_de, grupo_de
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


NOMBRES_POTENCIA = {"termica": "Térmica", "ernc": "ERNC", "hidraulica": "Hidráulica",
                    "ernc_h2": "ERNC + H2", "almacenamiento": "Almacenamiento"}


def _potencia_json(p: dict | None) -> dict | None:
    if not p or not p.get("mw_total"):
        return None
    total = p["mw_total"]
    salida = {"periodo": p["periodo"], "total_mw": total, "almacenamiento_mwh": p.get("mwh_almacenamiento"),
              "por_tecnologia": [{"clave": c, "nombre": n, "mw": p["mw"][c], "pct": p["mw"][c] / total}
                                 for c, n in NOMBRES_POTENCIA.items()]}
    aso = p.get("almacenamiento_asociado")
    if aso:  # baterías dentro de Solar, Eólica e Hidráulica (Tabla 3 del boletín)
        salida["almacenamiento_asociado"] = {k: {"mw": v[0], "mwh": v[1]} for k, v in aso.items()}
    cap = _capacidad_json(p, total)
    if cap:
        salida["capacidad"] = cap
    return salida


def _capacidad_json(p: dict, total: float) -> dict | None:
    """Capacidad instalada para el gráfico único: cinco categorías (Solar fotovoltaica, Térmica,
    Hidráulica, Eólica, Otras ERNC) con su detalle de la Tabla 3, y el almacenamiento stand-alone
    aparte. Otras ERNC = fila ERNC menos Solar y Eólica, más ERNC + H2. Todo sale de la tabla;
    sin las subfilas no hay desglose (None). El BESS dentro de solar, eólica e hidráulica es una
    nota de esa categoría: ya está contado en sus MW."""
    d = p.get("desglose")
    if not d:
        return None
    mw, aso = p["mw"], p.get("almacenamiento_asociado") or {}

    def nota(clave):
        v = aso.get(clave)
        return {"mw": v[0], "mwh": v[1]} if v else None

    otras = mw["ernc"] - d["solar"] - d["eolica"] + mw["ernc_h2"]
    cats = [
        ("solar", "Solar fotovoltaica", d["solar"], [], nota("solar")),
        ("termica", "Térmica", mw["termica"], [("Gas natural", d["gas_natural"]), ("Petróleo diésel", d["diesel"]),
                                               ("Carbón", d["carbon"]), ("Fuel oil N°6", d["fuel_oil"]),
                                               ("Petcoke", d["petcoke"]), ("Cogeneración", d["cogeneracion"]),
                                               ("Propano", d["propano"])], None),
        ("hidraulica", "Hidráulica", mw["hidraulica"], [("Embalse", d["hid_embalse"]), ("Pasada", d["hid_pasada"])],
         nota("hidraulica")),
        ("eolica", "Eólica", d["eolica"], [], nota("eolica")),
        ("otras_ernc", "Otras ERNC", otras, [("Mini hidráulica de pasada", d["mini_hidro"]), ("Biomasa", d["biomasa"]),
                                             ("Termosolar", d["termosolar"]), ("Geotérmica", d["geotermica"]),
                                             ("Biogás", d["biogas"]), ("Eólica + H2", d["eolica_h2"])], None),
    ]
    cats.sort(key=lambda c: -c[2])
    return {
        "categorias": [{"clave": c, "nombre": n, "mw": m, "pct": m / total, "bess": b,
                        "detalle": [{"nombre": dn, "mw": dm, "pct": dm / total} for dn, dm in det]}
                       for c, n, m, det, b in cats],
        "standalone": {"mw": mw["almacenamiento"], "mwh": p.get("mwh_almacenamiento"), "pct": mw["almacenamiento"] / total},
    }


def _matriz_json(matriz: dict | None) -> dict | None:
    """Tarjeta de la matriz: generación BESS del boletín (`gwh`, `pct`, pueden faltar) y la potencia
    instalada por tecnología (`potencia`, None si no hay). None si no hay ninguna de las dos."""
    if not matriz:
        return None
    potencia = _potencia_json(matriz.get("potencia"))
    tiene_energia = matriz.get("gwh_bess") is not None
    if not tiene_energia and potencia is None:
        return None
    return {"periodo": matriz.get("periodo") if tiene_energia else None,
            "gwh": matriz["gwh_bess"] if tiene_energia else None,
            "pct": matriz["pct_electricidad"] if tiene_energia else None, "potencia": potencia}


def construir_datos(filas: list[Fila], regs: list[Registro], pares: dict[int, str],
                    resueltos: dict[tuple[str, str], Dato], matriz: dict | None, hoy: date,
                    con_interno: bool, *, config: dict, alias: Alias | None = None,
                    correcciones=(), reglas_grupo=(), reglas_asoc=(), generadoras=None) -> dict:
    """Estructura JSON-segura que consume el dashboard; una entrada por fila del CSV.

    `pares` es fila -> id (de `asignar_ids`); `regs` se acepta por simetría con esa llamada y
    no se usa: el dashboard muestra lo que dice el CSV. Sin `con_interno` el resultado no
    contiene ningún dato interno, aunque `resueltos` lo traiga. Las discrepancias entre fuentes y
    las filas de BYD sin asociar NO van en el JSON de la página (no las usa): viven solo en el
    resumen del PR.

    `filas` ya trae el MWh corregido (`pipeline._corregir`); `correcciones` son las APLICADAS
    (no las obsoletas): cada proyecto sale con `corregido` y con el `mwh_mapa` que traía el
    mapa, más la fuente (`fuente_url`, `tipo_fuente`) para la nota del dashboard. Solo campos
    públicos: la marca es igual con y sin `con_interno`.
    """
    por_id = {c.id_proyecto: c for c in correcciones}
    proyectos = []
    titulares = _titulares_a_mostrar(filas, alias)
    asociadas = tecnologias_asociadas(filas, reglas_asoc)
    for f in filas:
        id_ = pares[f.fila]
        titular = titulares[clave_titular(alias or Alias({}), f.titular)]
        p = {"id": id_, "nombre": f.nombre, "estado": f.estado, "tecnologia": f.tecnologia,
             "mw": f.mw, "mw_alm": f.mw_alm, "mwh": f.mwh, "titular": titular,
             "grupo": grupo_de(titular, reglas_grupo) or titular,
             "region": normalizar_region(f.region)}
        gen = generadora_de(titular, reglas_grupo, generadoras or {})
        if gen:
            p["generadora"] = gen["grupo"]
            p["generadora_estado"] = gen["estado"]
            if gen.get("operador"):
                p["operador"] = gen["operador"]
                p["operador_estado"] = gen.get("operador_estado") or "no_verificado"
            if gen["url"]:
                p["generadora_url"] = gen["url"]
        if asociadas.get(f.fila):
            p["tec_asociada"] = asociadas[f.fila]  # BESS dentro de una planta: no es stand-alone
        c = por_id.get(id_)
        p.update(mwh_mapa=c.mwh_mapa if c else None, corregido=c is not None,
                 fuente_url=c.fuente_url if c else None, tipo_fuente=c.tipo_fuente if c else None)
        for campo in CAMPOS:
            p[campo] = _proveedor(resueltos.get((id_, campo)), con_interno)
        proyectos.append(p)

    return {
        "generado": hoy.isoformat(),
        "con_interno": con_interno,
        "estados": list(config["estados"]),
        "estados_por_defecto": list(config["estados_por_defecto"]),
        "categorias_boletin": dict(config.get("categorias_boletin", {})),
        "proyectos": proyectos,
        "matriz": _matriz_json(matriz),
    }


MATRICES_DERIVADAS = ("matriz_energia.csv", "matriz_potencia.csv")
PLANTILLA_HASH = ("*.js", "*.html", "*.css", "regiones.json")


def hash_entradas(raiz: Path) -> str:
    """sha256 de lo que determina el dashboard (ruta relativa + contenido).

    CSV del mapa, boletines, `entrada/ministerio/*`, links y `datos/*.csv` salvo las matrices
    `matriz_energia.csv` y `matriz_potencia.csv` (que se derivan de los boletines), las copias `datos/fuentes/*.txt`, más `config/pais.json` y los archivos de
    `plantilla/` (`*.js`, `*.html`, `*.css`, `regiones.json`; no sus pruebas): así `render` y `procesar --solo-si-cambio`
    reconstruyen también tras cambiar la configuración o la página. Los archivos ausentes se
    ignoran. Siempre se mira `<raiz>/plantilla`, aunque el CLI use otra con `ACERA_PLANTILLA`.
    """
    raiz = Path(raiz)
    rutas = [raiz / "entrada" / "Mapa de Proyectos ACERA.csv", raiz / "entrada" / "links.txt",
             raiz / "config" / "pais.json"]
    boletines = raiz / "entrada" / "boletines"
    if boletines.is_dir():
        rutas += [r for r in boletines.iterdir() if r.is_file()]
    datos = raiz / "datos"
    ministerio = raiz / "entrada" / "ministerio"  # reporte del Ministerio (PDF)
    if ministerio.is_dir():
        rutas += [r for r in ministerio.iterdir() if r.is_file()]
    if datos.is_dir():
        rutas += [r for r in datos.glob("*.csv")
                  if r.is_file() and r.name not in MATRICES_DERIVADAS]
    if (datos / "fuentes").is_dir():  # copias archivadas: cambian la sección del resumen del PR
        rutas += [r for r in (datos / "fuentes").glob("*.txt") if r.is_file()]
    plantilla = raiz / "plantilla"
    if plantilla.is_dir():
        for patron in PLANTILLA_HASH:
            rutas += [r for r in plantilla.glob(patron) if r.is_file()]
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
