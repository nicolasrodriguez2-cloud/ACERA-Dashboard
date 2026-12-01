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


def _fila_csv(valores: dict[str, str], sep: str = ",") -> str:
    return (sep.join(f'"{c}"' for c in COLUMNAS_ESPERADAS) + "\n"
            + sep.join(f'"{valores.get(c, "")}"' for c in COLUMNAS_ESPERADAS) + "\n")


def test_los_bom_incrustados_en_los_campos_se_eliminan(tmp_path):
    ruta = tmp_path / "bom.csv"
    ruta.write_text(_fila_csv({"Nombre": "\ufeffMch El Portal", "Titular": "Ti\ufeff tular ",
                               "Estado": "En Operación"}), encoding="utf-8-sig")
    (f,) = leer_csv(ruta)
    assert f.nombre == "Mch El Portal" and f.titular == "Ti tular"
    assert all("\ufeff" not in v for v in (f.nombre, f.titular, f.estado, f.region, f.url_seia))


def test_el_csv_real_no_tiene_bom_incrustados_en_los_nombres():
    assert not [f for f in leer_csv(CSV) if "\ufeff" in f.nombre or "\ufeff" in f.titular]


def test_archivo_que_no_es_utf8_dice_como_exportar_de_nuevo(tmp_path):
    ruta = tmp_path / "latin.csv"
    ruta.write_bytes(_fila_csv({"Nombre": "Almacenamiento Ñuble"}).encode("latin-1"))
    with pytest.raises(ValueError) as exc:
        leer_csv(ruta)
    assert "UTF-8" in str(exc.value) and "exporta de nuevo con el botón del mapa" in str(exc.value)


def test_un_xlsx_renombrado_a_csv_se_reconoce(tmp_path):
    ruta = tmp_path / "mapa.csv"
    ruta.write_bytes(b"PK\x03\x04\x14\x00\x06\x00" + bytes(range(128, 255)) * 4)
    with pytest.raises(ValueError) as exc:
        leer_csv(ruta)
    assert "Excel" in str(exc.value) and "exporta de nuevo con el botón del mapa" in str(exc.value)


@pytest.mark.parametrize("sep,nombre", [(";", "punto y coma"), ("\t", "tabulador")])
def test_delimitador_distinto_de_coma_se_detecta_y_no_lista_las_17_columnas(tmp_path, sep, nombre):
    ruta = tmp_path / "otro.csv"
    ruta.write_text(_fila_csv({"Nombre": "X"}, sep=sep), encoding="utf-8-sig")
    with pytest.raises(ValueError) as exc:
        leer_csv(ruta)
    texto = str(exc.value)
    assert nombre in texto and "separado por comas" in texto
    assert "Columnas faltantes" not in texto and "Potencia Neta" not in texto
