"""Dataset de prueba para el dashboard y CLI para generar el HTML.

Uso: python3 tests/render_fixture.py SALIDA.html [--real] [--sin-interno] [--sin-potencia] [--potencia-hostil]

Sin --real escribe el HTML de un dataset en memoria escrito a mano con todos los casos raros
(sin_dato, inferencia, interno, MWh nulo, nombres largos, un nombre con `</script>`, tildes, MW de
almacenamiento sin MWh). Con --real arma el dataset desde `entrada/Mapa de Proyectos ACERA.csv`
sin proveedores ni boletín. Es para revisar a ojo: la salida no se versiona.

Selección por defecto (En Operación + En Pruebas) = proyectos 1-6 y 9:
  tarjetas: 7 proyectos ; MW generación 300+50+20+150+10+80 = 610 ;
            MW almac. 100+50+20+30+40+15 = 255 ; MWh 400+200+80+160+60 = 900 ; 1 sin MWh (id 5)
  cobertura batería: 400 (BYD) + 200 (CATL) + 80 (BYD interno) = 680 / 900 = 75,6 %
  pesoBYD: 400 + 60 (mwh_byd del interno) = 460 ; 51,1 % del total ; 67,6 % del identificado
"""
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from acera.render import construir_datos, leer_config, render_html  # noqa: E402

NOMBRE_XSS = "A</script><script>alert(1)</script>"
ESTADOS = ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"]


def _prov(valor, tipo, url=None, estado="confirmado", mwh_byd=None):
    interno = tipo == "interno"
    if url is None:
        url = "" if interno else "https://ejemplo.cl/" + valor.lower().replace(" ", "-")
    return {"valor": valor, "url": url, "tipo": tipo, "interno": interno, "estado": estado,
            "mwh_byd": mwh_byd}


def _sin_dato():
    return {"valor": "", "url": "", "tipo": "prensa", "interno": False, "estado": "sin_dato",
            "mwh_byd": None}


def _p(id_, nombre, estado, tecnologia, mw, mw_alm, mwh, titular, region,
       bateria=None, epc=None, bop=None):
    return {"id": id_, "nombre": nombre, "estado": estado, "tecnologia": tecnologia, "mw": mw,
            "mw_alm": mw_alm, "mwh": mwh, "titular": titular, "region": region,
            "bateria": bateria, "epc": epc, "bop": bop, "mwh_mapa": None, "corregido": False,
            "fuente_url": None, "tipo_fuente": None}


POTENCIA = [("termica", "Térmica", 11993.0), ("ernc", "ERNC", 20941.0), ("hidraulica", "Hidráulica", 6857.0),
            ("ernc_h2", "ERNC + H2", 3.0), ("almacenamiento", "Almacenamiento", 758.0)]
NOMBRE_HOSTIL = "<img src=x onerror=window.__hostil=1>"


def potencia_fixture(hostil: bool = False) -> dict:
    """Octubre 2026 del boletín: 40.552 MW; el almacenamiento (BESS stand-alone) 758 MW / 3.438 MWh."""
    total = 40552.0
    det = lambda *pares: [{"nombre": n, "mw": m, "pct": m / total} for n, m in pares]  # noqa: E731
    capacidad = {"categorias": [
        {"clave": "solar", "nombre": "Solar fotovoltaica", "mw": 12981.0, "pct": 12981.0 / total,
         "bess": {"mw": 2782.0, "mwh": 13370.0}, "detalle": []},
        {"clave": "termica", "nombre": "Térmica", "mw": 11993.0, "pct": 11993.0 / total, "bess": None,
         "detalle": det(("Gas natural", 5213.0), ("Carbón", 2848.0))},
        {"clave": "hidraulica", "nombre": "Hidráulica", "mw": 6857.0, "pct": 6857.0 / total,
         "bess": {"mw": 60.0, "mwh": 249.0}, "detalle": det(("Embalse", 3344.0), ("Pasada", 3514.0))},
        {"clave": "eolica", "nombre": "Eólica", "mw": 6424.0, "pct": 6424.0 / total,
         "bess": {"mw": 73.0, "mwh": 145.0}, "detalle": []},
        {"clave": "otras_ernc", "nombre": "Otras ERNC", "mw": 1539.0, "pct": 1539.0 / total, "bess": None,
         "detalle": det((NOMBRE_HOSTIL if hostil else "Biomasa", 608.0), ("Geotérmica", 83.0))},
    ], "standalone": {"mw": 758.0, "mwh": 3438.0, "pct": 758.0 / total}}
    return {"periodo": "2026-10", "total_mw": total, "almacenamiento_mwh": 3438.0, "capacidad": capacidad,
            "por_tecnologia": [{"clave": c, "nombre": n, "mw": mw, "pct": mw / total} for c, n, mw in POTENCIA]}


def datos_fixture(con_interno: bool = True, potencia: bool = True, hostil: bool = False) -> dict:
    proyectos = [
        _p("P0001", "Parque Solar Ñandú del Desierto Grande de Atacama con almacenamiento y "
           "un nombre muy largo para probar el corte", "En Operación", "Solar fotovoltaica",
           300.0, 100.0, 400.0, "Compañía Eléctrica de Generación Renovable del Norte Grande SpA",
           "Antofagasta", _prov("BYD", "oficial"), _prov("Acciona", "empresa")),
        _p("P0002", NOMBRE_XSS, "En Pruebas", "BESS", 50.0, 50.0, 200.0, 'Tit & <Co> "Q"',
           "Atacama", _prov("CATL", "prensa"), _sin_dato(),
           _prov("Ingeniería Sur", "inferencia",
                 url="https://ejemplo.cl/uno https://ejemplo.cl/dos")),
        _p("P0003", "BESS Litoral Uno", "En Operación", "BESS", 20.0, 20.0, 80.0, "Beta Energía",
           "Coquimbo", _prov("BYD", "interno", mwh_byd=60.0)),
        _p("P0004", "Eólico Sin Almacenamiento", "En Operación", "Eólica", 150.0, None, None,
           "Viento SpA", "Biobío"),
        _p("P0005", "BESS sin MWh", "En Operación", "BESS", 10.0, 30.0, None, "Beta Energía",
           "Atacama", _sin_dato()),
        _p("P0006", "Solar Inferido", "En Pruebas", "Solar fotovoltaica", 80.0, 40.0, 160.0,
           "Gamma", "Valparaíso", _prov("Sungrow", "inferencia")),
        _p("P0007", "Hidro en Construcción", "En Construcción", "Mini Hidráulica Pasada", 25.0,
           None, None, "Agua SpA", "Los Ríos"),
        _p("P0008", "BESS Aprobado Grande", "Aprobado", "BESS", None, 200.0, 800.0, "Delta SpA",
           "Tarapacá", _prov("Tesla", "empresa")),
        _p("P0009", "Almacenamiento Puro", "En Operación", "BESS", None, 15.0, 60.0, "Gamma",
           "Metropolitana"),
    ]
    for i in range(105):  # relleno para la paginación (no entra en el filtro por defecto)
        proyectos.append(_p(f"P{i + 10:04d}", f"Proyecto Relleno {i + 1:03d}",
                            "En Calificación", "Solar fotovoltaica", 1.0, None, None,
                            "Relleno SpA", "Atacama"))
    for p in proyectos:  # capacidades corregidas respecto al mapa (la segunda con una fuente hostil)
        if p["id"] == "P0003":
            p.update(corregido=True, mwh_mapa=0.08, fuente_url="https://ejemplo.cl/reporte.pdf",
                     tipo_fuente="oficial")
        if p["id"] == "P0006":
            p.update(corregido=True, mwh_mapa=200.0, fuente_url="javascript:alert(1)",
                     tipo_fuente="prensa")
    if not con_interno:
        for p in proyectos:
            for campo in ("bateria", "epc", "bop"):
                if p[campo] and p[campo]["interno"]:
                    p[campo] = None
    return {
        "generado": "2026-11-30",
        "con_interno": con_interno,
        "estados": ESTADOS,
        "estados_por_defecto": ["En Operación", "En Pruebas"],
        "categorias_boletin": {"Solar fotovoltaica": "ernc", "Eólica": "ernc", "BESS": "almacenamiento"},
        "proyectos": proyectos,
        "matriz": {"periodo": "2026-08", "gwh": 562.0, "pct": 7.2,
                   "potencia": potencia_fixture(hostil) if potencia else None},
    }


def datos_reales() -> dict:
    from acera.identidad import asignar_ids
    from acera.lectura import leer_csv
    from acera.normalizar import Alias

    filas = leer_csv(RAIZ / "entrada" / "Mapa de Proyectos ACERA.csv")
    alias = Alias({})
    regs, pares = asignar_ids(filas, [], alias)
    return construir_datos(filas, regs, pares, {}, None, date.today(), False,
                           config=leer_config(RAIZ / "config" / "pais.json"), alias=alias)


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        raise SystemExit(__doc__)
    if "--real" in argv:
        datos = datos_reales()
    else:
        datos = datos_fixture(con_interno="--sin-interno" not in argv,
                              potencia="--sin-potencia" not in argv, hostil="--potencia-hostil" in argv)
    Path(args[0]).write_text(render_html(datos, RAIZ / "plantilla"), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
