from dataclasses import replace

from acera.asociacion import cargar_reglas, plantas_con_bess, tecnologias_asociadas
from acera.lectura import Fila


def _f(n, nombre, tec, rel=""):
    return Fila(fila=n, nombre=nombre, estado="En Operación", titular="X", fecha_estado="", tecnologia=tec,
                segmento="", sistema="SEN", region="", clasificacion="", url_seia="",
                incluye_almacenamiento=True, mw=None, mw_alm=10.0, mwh=40.0, relacionado=rel)


def test_bess_toma_la_tecnologia_de_su_planta():
    filas = [_f(2, "PV Uno", "Solar fotovoltaica", "BESS Uno"), _f(3, "BESS Uno", "BESS", "PV Uno"),
             _f(4, "Eolico", "Eólica", "BESS Dos"), _f(5, "BESS Dos", "BESS", "Eolico")]
    r = tecnologias_asociadas(filas)
    assert r == {3: "Solar fotovoltaica", 5: "Eólica"}  # las plantas no son BESS: no salen


def test_nombre_con_coma_y_sin_planta():
    filas = [_f(2, "Solar Elena - Primera Etapa, Fase I", "Solar fotovoltaica"),
             _f(3, "BESS Elena", "BESS", "Solar Elena - Primera Etapa, Fase I"),
             _f(4, "BESS Suelto", "BESS"), _f(5, "BESS Otro", "BESS", "No existe")]
    assert tecnologias_asociadas(filas) == {3: "Solar fotovoltaica", 4: None, 5: None}


def test_dos_tecnologias_distintas_es_ambigua_y_regla_por_nombre(tmp_path):
    filas = [_f(2, "A", "Solar fotovoltaica"), _f(3, "B", "Eólica"), _f(4, "BESS AB", "BESS", "A, B"),
             _f(5, "Ampliación Central Alfalfal", "BESS")]
    ruta = tmp_path / "r.csv"
    ruta.write_text("patron,tecnologia,motivo\nalfalfal,Hidráulica,por nombre\n", encoding="utf-8")
    r = tecnologias_asociadas(filas, cargar_reglas(ruta))
    assert r == {4: None, 5: "Hidráulica"}


def test_plantas_hibridas_por_flag_o_por_bess_relacionado():
    def f(n, nombre, tec, rel="", incluye=False):
        return replace(_f(n, nombre, tec, rel), incluye_almacenamiento=incluye)
    filas = [f(2, "PV Solo", "Solar fotovoltaica"), f(3, "PV Flag", "Solar fotovoltaica", incluye=True),
             f(4, "Eol", "Eólica"), f(5, "BESS Eol", "BESS", "Eol", incluye=True),
             f(6, "BESS Suelto", "BESS", incluye=True)]
    assert plantas_con_bess(filas) == {3, 4}
