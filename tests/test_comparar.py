from pathlib import Path

from acera.comparar import comparar, validar
from acera.identidad import asignar_ids
from acera.lectura import Fila, leer_csv
from acera.normalizar import Alias

FIX = Path(__file__).resolve().parent / "fixtures"
ALIAS = Alias({})


def fila(n, mwh=None, mw_alm=None, tecnologia="BESS") -> Fila:
    return Fila(fila=n, nombre=f"P{n}", estado="Aprobado", titular="T", fecha_estado="",
                tecnologia=tecnologia, segmento="", sistema="SEN", region="Atacama",
                clasificacion="", url_seia="", incluye_almacenamiento=False, mw=None,
                mw_alm=mw_alm, mwh=mwh)


def test_cambio_de_estado():
    a = leer_csv(FIX / "mes_a.csv")
    b = leer_csv(FIX / "mes_b.csv")
    regs_a, ids_a = asignar_ids(a, [], ALIAS)
    res = comparar(b, regs_a, ALIAS)
    id_zeta = next(r.id for r in regs_a if r.nombre == "Proyecto Zeta")
    assert res["cambios_estado"] == [{"id": id_zeta, "de": "Aprobado", "a": "En Construcción"}]


def test_comparar_nuevos_retirados_y_renombres():
    a = leer_csv(FIX / "mes_a.csv")
    b = leer_csv(FIX / "mes_b.csv")
    regs_a, _ = asignar_ids(a, [], ALIAS)
    regs_b, ids_b = asignar_ids(b, regs_a, ALIAS)
    res = comparar(b, regs_a, ALIAS)
    nombre = {r.id: r.nombre for r in regs_b}
    assert sorted(nombre[i] for i in res["nuevos"]) == ["Nuevo Eólico Austral", "Solar X II"]
    assert sorted(nombre[i] for i in res["retirados"]) == ["Hidro Epsilon", "Solar X"]
    assert res["posibles_renombres"] == [
        {"retirado": next(r.id for r in regs_a if r.nombre == "Solar X"),
         "nuevo": ids_b[8]}]


def test_comparar_sin_cambios():
    a = leer_csv(FIX / "mes_a.csv")
    regs_a, _ = asignar_ids(a, [], ALIAS)
    res = comparar(a, regs_a, ALIAS)
    assert res == {"nuevos": [], "retirados": [], "cambios_estado": [],
                   "posibles_renombres": []}


def test_validar_totales_fuera_de_rango():
    filas = [fila(n, mwh=10, mw_alm=5) for n in range(100)]  # 100 proyectos
    errores = validar(filas, {"proyectos": 400, "mwh_alm": 1000.0}, 0.15)
    assert len(errores) == 1 and "proyectos" in errores[0]


def test_validar_mwh_fuera_de_rango():
    filas = [fila(n, mwh=10, mw_alm=5) for n in range(100)]  # 1000 MWh
    errores = validar(filas, {"proyectos": 100, "mwh_alm": 2000.0}, 0.15)
    assert len(errores) == 1 and "MWh" in errores[0]


def test_validar_dentro_de_tolerancia():
    filas = [fila(n, mwh=10, mw_alm=5) for n in range(100)]
    assert validar(filas, {"proyectos": 110, "mwh_alm": 1100.0}, 0.15) == []


def test_validar_csv_vacio():
    assert validar([], None, 0.15)
    assert validar([], {"proyectos": 400, "mwh_alm": 1000.0}, 0.15)


def test_validar_sin_resumen_previo_solo_no_vacio():
    assert validar([fila(1)], None, 0.15) == []


def test_posibles_renombres_persisten_en_meses_siguientes():
    a = leer_csv(FIX / "mes_a.csv")
    b = leer_csv(FIX / "mes_b.csv")
    regs_a, _ = asignar_ids(a, [], ALIAS)
    regs_b, ids_b = asignar_ids(b, regs_a, ALIAS)
    esperado = [{"retirado": next(r.id for r in regs_a if r.nombre == "Solar X"),
                 "nuevo": ids_b[8]}]
    assert comparar(b, regs_a, ALIAS)["posibles_renombres"] == esperado
    # mismo CSV al mes siguiente: la propuesta sigue pendiente
    assert comparar(b, regs_b, ALIAS)["posibles_renombres"] == esperado
