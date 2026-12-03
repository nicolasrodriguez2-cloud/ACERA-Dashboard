from pathlib import Path

import pytest

from acera.lectura import leer_csv
from acera.normalizar import Alias, normalizar, normalizar_region

CSV = Path(__file__).resolve().parent.parent / "entrada" / "Mapa de Proyectos ACERA.csv"
ALIAS_REAL = Path(__file__).resolve().parent.parent / "datos" / "alias.csv"


def test_variantes_engie():
    assert normalizar("ENGIE Energía Chile S.A.") == normalizar("Engie Energia Chile S.A")
    assert normalizar("ENGIE Energía Chile S.A.") == "engie energia chile"


@pytest.mark.parametrize("texto, esperado", [
    ("  Colbún   S.A. ", "colbun"),
    ("Parque Eólico X SpA", "parque eolico x"),
    ("Empresa Y Ltda.", "empresa y"),
    ("Empresa Z Limitada", "empresa z"),
    ("BESS Cóndor-Sur (Fase 1)", "bess condor sur fase 1"),
])
def test_normalizar_casos(texto, esperado):
    assert normalizar(texto) == esperado


@pytest.mark.parametrize("texto, esperado", [
    ("BYD’s", "byd"),
    ("Sungrow's", "sungrow"),
    ("BYD’s MC Cube T", "byd mc cube t"),
    ("the BYD's, and Sungrow’s.", "the byd and sungrow"),
    ("O'Higgins", "ohiggins"),
    ("D'Orbigny", "dorbigny"),
    ("Gral. Bdo O'higgins", "gral bdo ohiggins"),
    ("O’Higgins", "ohiggins"),
    ("L'sa Cumbre", "lsa cumbre"),       # "'s" seguido de letra: no es un posesivo
    ("O'Sullivan", "osullivan"),
    ("Cerro Pelado", "cerro pelado"),
    ("Rock 's", "rock s"),               # un apóstrofo suelto no se toca
])
def test_posesivo_ingles_se_quita_y_los_apostrofos_de_nombres_no_cambian(texto, esperado):
    assert normalizar(texto) == esperado


def test_alias_gana(tmp_path):
    ruta = tmp_path / "alias.csv"
    ruta.write_text(
        'tipo,variante,canonico\ntitular,"enel generacion chile sa",enel\n', encoding="utf-8")
    alias = Alias.cargar(ruta)
    assert alias.canonico("titular", "Enel Generación Chile S.A.") == "enel"


def test_sin_alias_devuelve_texto_original(tmp_path):
    ruta = tmp_path / "alias.csv"
    ruta.write_text("tipo,variante,canonico\n", encoding="utf-8")
    assert Alias.cargar(ruta).canonico("titular", "  Colbún S.A. ") == "Colbún S.A."


def test_alias_es_por_tipo(tmp_path):
    ruta = tmp_path / "alias.csv"
    ruta.write_text("tipo,variante,canonico\nproveedor,byd,BYD\n", encoding="utf-8")
    alias = Alias.cargar(ruta)
    assert alias.canonico("proveedor", "BYD") == "BYD"
    assert alias.canonico("titular", "BYD") == "BYD"  # sin alias: texto original
    assert alias.canonico("titular", " byd ") == "byd"


def test_alias_csv_real_solo_cabecera():
    assert ALIAS_REAL.read_text(encoding="utf-8").splitlines()[0] == "tipo,variante,canonico"
    Alias.cargar(ALIAS_REAL)


def test_16_regiones_del_csv():
    assert len({normalizar_region(f.region) for f in leer_csv(CSV)}) == 16


def test_regiones_cortas():
    assert normalizar_region("Gral. Bdo O'higgins") == "O'Higgins"
    assert normalizar_region("Magallanes y de la Antártica Chilena") == "Magallanes"


def test_region_desconocida():
    with pytest.raises(ValueError):
        normalizar_region("Narnia")


def test_tipo_desconocido_en_alias_lanza_valueerror(tmp_path):
    ruta = tmp_path / "alias.csv"
    ruta.write_text(
        "tipo,variante,canonico\ntitular,enel sa,enel\nprovedor,byd,BYD\n", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        Alias.cargar(ruta)
    assert "provedor" in str(exc.value)
    assert "3" in str(exc.value)  # línea del CSV con el error
