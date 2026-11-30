from pathlib import Path

import pytest

from acera.lectura import COLUMNAS_ESPERADAS, EsquemaError, leer_csv

CSV = Path(__file__).resolve().parent.parent / "entrada" / "Mapa de Proyectos ACERA.csv"


def test_total_filas():
    assert len(leer_csv(CSV)) == 1829


def test_con_almacenamiento_405():
    assert sum(f.tiene_almacenamiento for f in leer_csv(CSV)) == 405


def test_reconcilia_5802_mw_y_19176_mwh():
    sel = [f for f in leer_csv(CSV)
           if f.tiene_almacenamiento and f.estado in ("En Operación", "En Pruebas")]
    assert round(sum(f.mw_alm or 0 for f in sel)) == 5802
    assert round(sum(f.mwh or 0 for f in sel)) == 19176


def test_24_con_mw_sin_mwh():
    assert sum(1 for f in leer_csv(CSV) if (f.mw_alm or 0) > 0 and not f.mwh) == 24


def test_columna_faltante(tmp_path):
    ruta = tmp_path / "sin_region.csv"
    cols = [c for c in COLUMNAS_ESPERADAS if c != "Región"]
    ruta.write_text(",".join(f'"{c}"' for c in cols) + "\n", encoding="utf-8-sig")
    with pytest.raises(EsquemaError) as exc:
        leer_csv(ruta)
    assert exc.value.faltantes == ["Región"]


def test_campos_de_una_fila(tmp_path):
    ruta = tmp_path / "uno.csv"
    valores = {c: "" for c in COLUMNAS_ESPERADAS}
    valores.update({"Nombre": "BESS Demo", "Estado": "En Operación", "Incluye Almacenamiento": "Sí",
                    "Potencia Neta [MW]": "19,06", "Potencia Almacenamiento [MW]": "10.00000",
                    "Capacidad Almacenamiento [MWh]": ".00000", "Url SEIA": "https://x"})
    ruta.write_text(
        ",".join(f'"{c}"' for c in COLUMNAS_ESPERADAS) + "\n"
        + ",".join(f'"{valores[c]}"' for c in COLUMNAS_ESPERADAS) + "\n", encoding="utf-8-sig")
    (f,) = leer_csv(ruta)
    assert (f.fila, f.nombre, f.incluye_almacenamiento, f.url_seia) == (2, "BESS Demo", True, "https://x")
    assert (f.mw, f.mw_alm, f.mwh) == (19.06, 10.0, 0.0)
    assert f.tiene_almacenamiento
