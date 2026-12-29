import re
import shutil
import subprocess
from pathlib import Path

import pytest

import acera.boletin as boletin
from acera.boletin import (actualizar_matriz, actualizar_potencia, leer_fila_bess, leer_potencia,
                           ultima_potencia, ultimo_valor)

AGOSTO_TXT = (Path(__file__).parent / "fixtures" / "boletin_agosto.txt").read_text(encoding="utf-8")
CABECERA = "periodo,gwh_bess,pct_electricidad\n"


def texto_boletin(titulo: str, fila: str) -> str:
    return f"{titulo}\n\n  Tecnología     GWh     %\n  Solar   2.145   27,6 %\n  {fila}\n  Total   7.755   100,0 %\n"


def test_agosto():
    assert leer_fila_bess(AGOSTO_TXT) == ("2026-08", 562.0, 7.2)


def test_coma_decimal_y_miles():
    txt = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Sep-26", "BESS     584     7,9 %")
    assert leer_fila_bess(txt) == ("2026-09", 584.0, 7.9)
    txt = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Oct-26", "BESS   1.234   12,5%")
    assert leer_fila_bess(txt) == ("2026-10", 1234.0, 12.5)
    txt = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Oct-26", "BESS   1.234   7,2 %")
    assert leer_fila_bess(txt) == ("2026-10", 1234.0, 7.2)


@pytest.mark.parametrize("titulo,periodo", [
    ("Tabla 1: Generación de energía eléctrica SEN Ene-26", "2026-01"),
    ("Tabla 1: Generación de energía eléctrica SEN Febrero-26", "2026-02"),
    ("TABLA 1: GENERACION DE ENERGIA ELECTRICA SEN MAR-26", "2026-03"),
    ("Tabla 1: Generación de energía eléctrica SEN abril 2026", "2026-04"),
    ("Tabla 1: Generación de energía eléctrica SEN Mayo de 2026", "2026-05"),
    ("Tabla 1: Generación de energía eléctrica SEN Jun-2026", "2026-06"),
    ("Tabla 1: Generación de energía eléctrica SEN Jul-26", "2026-07"),
    ("Tabla 1: Generación de energía eléctrica SEN Agosto-26", "2026-08"),
    ("Tabla 1: Generación de energía eléctrica SEN Sept-26", "2026-09"),
    ("Tabla 1: Generación de energía eléctrica SEN Septiembre-26", "2026-09"),
    ("Tabla 1: Generación de energía eléctrica SEN Setiembre 26", "2026-09"),
    ("Tabla 1: Generación de energía eléctrica SEN Oct-26", "2026-10"),
    ("Tabla 1: Generación de energía eléctrica SEN Nov-26", "2026-11"),
    ("Tabla 1: Generación de energía eléctrica SEN Diciembre-25", "2025-12"),
])
def test_meses_en_el_titulo(titulo, periodo):
    assert leer_fila_bess(texto_boletin(titulo, "BESS   555   7,3 %")) == (periodo, 555.0, 7.3)


def test_sin_fila_bess():
    assert leer_fila_bess("nada") is None
    sin_bess = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Ago-26", "Carbón   980   12,6 %")
    assert leer_fila_bess(sin_bess) is None


def test_sin_periodo_no_adivina():
    assert leer_fila_bess("Tabla de generación\n  BESS   555   7,3 %\n") is None
    assert leer_fila_bess(texto_boletin("Tabla 1: Generación de energía eléctrica SEN Xyz-26", "BESS 555 7,3 %")) is None


def test_no_toma_bess_de_otra_tabla():
    # la fila BESS de la Tabla 2 (capacidad) no cuenta si la Tabla 1 no la trae
    txt = ("Tabla 1: Generación de energía eléctrica SEN Ago-26\n  Carbón  980  12,6 %\n\n"
           "Tabla 2: Capacidad instalada SEN Ago-26\n  BESS  1.850  9,0 %\n")
    assert leer_fila_bess(txt) is None


def test_fila_bess_sin_numeros_o_sin_porcentaje():
    assert leer_fila_bess(texto_boletin("Tabla 1: Generación de energía eléctrica SEN Ago-26", "BESS   n/d")) is None
    assert leer_fila_bess(texto_boletin("Tabla 1: Generación de energía eléctrica SEN Ago-26", "BESS   562")) is None


TITULO_AGO = "Tabla 1: Generación de energía eléctrica SEN Ago-26"


@pytest.mark.parametrize("fila", [
    "BESS  562  45  7,2 %",     # columna extra entre GWh y %: no se puede identificar cuál es cuál
    "BESS 584 700 7,9 %",       # el espacio separa columnas, no es separador de miles
    "BESS 1 234 7,2 %",         # idem: tres cifras, no se fusionan
    "BESS 562 -7,2 %",          # los negativos no existen aquí
    "BESS -562 7,2 %",
    "BESS 99999999 7,2",        # GWh fuera de rango
    "BESS 0 7,2 %",
    "BESS 562 0 %",
    "BESS 562 101 %",
])
def test_fila_bess_ambigua_o_implausible_da_none(fila):
    assert leer_fila_bess(texto_boletin(TITULO_AGO, fila)) is None


def test_porcentaje_sin_signo_con_dos_numeros_vale():
    assert leer_fila_bess(texto_boletin(TITULO_AGO, "BESS 562 7,2")) == ("2026-08", 562.0, 7.2)


def test_miles_con_punto():
    assert leer_fila_bess(texto_boletin(TITULO_AGO, "BESS 1.234 7,2 %")) == ("2026-08", 1234.0, 7.2)


def test_tabla_2_sin_dos_puntos_cierra_la_seccion():
    txt = ("Tabla 1: Generación de energía eléctrica SEN Ago-26\n  Carbón  980  12,6 %\n\n"
           "Tabla 2 Capacidad instalada SEN Ago-26\n  BESS  1.850  9,0 %\n")
    assert leer_fila_bess(txt) is None


def test_sin_pdfs_no_falla(tmp_path):
    assert actualizar_matriz(tmp_path, tmp_path / "m.csv") == []
    assert (tmp_path / "m.csv").read_text(encoding="utf-8") == CABECERA


def test_directorio_inexistente_no_falla(tmp_path):
    assert actualizar_matriz(tmp_path / "no_existe", tmp_path / "m.csv") == []


def pdfs_falsos(tmp_path, monkeypatch, textos: dict[str, str | None]) -> Path:
    carpeta = tmp_path / "boletines"
    carpeta.mkdir()
    for nombre in textos:
        (carpeta / nombre).write_bytes(b"%PDF-falso")
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: textos[Path(ruta).name])
    return carpeta


def test_actualizar_agrega_ordena_y_no_duplica(tmp_path, monkeypatch):
    sep = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Sep-26", "BESS  584  7,9 %")
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"b_sep.pdf": sep, "a_ago.pdf": AGOSTO_TXT})
    csv_ = tmp_path / "datos" / "m.csv"
    assert actualizar_matriz(carpeta, csv_) == []
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n2026-09,584.0,7.9\n"
    assert actualizar_matriz(carpeta, csv_) == []  # segunda vez: nada nuevo, nada duplicado
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n2026-09,584.0,7.9\n"


def test_actualizar_conserva_filas_previas_y_ordena(tmp_path, monkeypatch):
    csv_ = tmp_path / "m.csv"
    csv_.write_text(CABECERA + "2026-10,555.0,7.3\n", encoding="utf-8")
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"ago.pdf": AGOSTO_TXT})
    assert actualizar_matriz(carpeta, csv_) == []
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n2026-10,555.0,7.3\n"


def test_actualizar_avisa_si_ilegible_o_sin_fila(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"roto.pdf": None, "vacio.pdf": "nada",
                                                  "ago.pdf": AGOSTO_TXT})
    csv_ = tmp_path / "m.csv"
    avisos = actualizar_matriz(carpeta, csv_)
    assert len(avisos) == 2
    assert any("roto.pdf" in a for a in avisos) and any("vacio.pdf" in a for a in avisos)
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n"


def test_pdftotext_ausente_da_aviso(tmp_path, monkeypatch):
    def sin_pdftotext(*args, **kwargs):
        raise FileNotFoundError("pdftotext")
    monkeypatch.setattr(boletin.subprocess, "run", sin_pdftotext)
    carpeta = tmp_path / "boletines"
    carpeta.mkdir()
    (carpeta / "ago.pdf").write_bytes(b"%PDF-falso")
    avisos = actualizar_matriz(carpeta, tmp_path / "m.csv")
    assert len(avisos) == 1 and "ago.pdf" in avisos[0]


def test_ultimo_valor_si_falta_el_mes(tmp_path):
    csv_ = tmp_path / "m.csv"
    csv_.write_text(CABECERA + "2026-10,555.0,7.3\n2026-08,562.0,7.2\n2026-09,584.0,7.9\n", encoding="utf-8")
    assert ultimo_valor(csv_) == {"periodo": "2026-10", "gwh_bess": 555.0, "pct_electricidad": 7.3}


def test_ultimo_valor_sin_archivo_o_vacio(tmp_path):
    assert ultimo_valor(tmp_path / "no_existe.csv") is None
    vacio = tmp_path / "m.csv"
    vacio.write_text(CABECERA, encoding="utf-8")
    assert ultimo_valor(vacio) is None


def pdf_minimo(lineas: list[str]) -> bytes:
    """PDF de una página con texto Helvetica, escrito a mano (sin librerías)."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    flujo = "BT /F1 11 Tf 14 TL 50 780 Td\n" + "".join(f"({esc(l)}) Tj T*\n" for l in lineas) + "ET"
    flujo_b = flujo.encode("latin-1")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(flujo_b) + flujo_b + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    salida = bytearray(b"%PDF-1.4\n")
    posiciones = []
    for n, obj in enumerate(objetos, start=1):
        posiciones.append(len(salida))
        salida += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    for p in posiciones:
        salida += b"%010d 00000 n \n" % p
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    return bytes(salida)


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext no está instalado")
def test_pdftotext_real_con_pdf_minimo(tmp_path):
    carpeta = tmp_path / "boletines"
    carpeta.mkdir()
    (carpeta / "boletin_ago.pdf").write_bytes(pdf_minimo([
        "Tabla 1: Generación de energía eléctrica SEN Ago-26",
        "Tecnología        GWh        %",
        "Carbón            980        12,6 %",
        "BESS              562        7,2 %",
    ]))
    csv_ = tmp_path / "m.csv"
    assert actualizar_matriz(carpeta, csv_) == []
    assert ultimo_valor(csv_) == {"periodo": "2026-08", "gwh_bess": 562.0, "pct_electricidad": 7.2}


# --- B4: periodos repetidos o corregidos ---

AGOSTO_V2 = texto_boletin("Tabla 1: Generación de energía eléctrica SEN Ago-26", "BESS  570  7,4 %")


def test_dos_pdf_con_el_mismo_periodo_avisan_y_gana_el_ultimo_por_nombre(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"boletin_v2.pdf": AGOSTO_V2,
                                                  "boletin.pdf": AGOSTO_TXT})
    csv_ = tmp_path / "m.csv"
    avisos = actualizar_matriz(carpeta, csv_)
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,570.0,7.4\n"
    assert len(avisos) == 1
    assert "boletin.pdf y boletin_v2.pdf" in avisos[0] and "2026-08" in avisos[0]
    assert "valores distintos" in avisos[0] and "se usa boletin_v2.pdf" in avisos[0]


def test_el_resultado_no_depende_del_orden_en_que_el_sistema_lista_los_archivos(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"b.pdf": AGOSTO_TXT, "a.pdf": AGOSTO_V2})
    csv_ = tmp_path / "m.csv"
    actualizar_matriz(carpeta, csv_)
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n"  # b.pdf > a.pdf


def test_dos_pdf_con_el_mismo_periodo_y_valor_avisan_sin_cambiar_nada(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"a.pdf": AGOSTO_TXT, "a_copia.pdf": AGOSTO_TXT})
    avisos = actualizar_matriz(carpeta, tmp_path / "m.csv")
    assert len(avisos) == 1 and "con el mismo valor" in avisos[0]
    assert (tmp_path / "m.csv").read_text(encoding="utf-8") == CABECERA + "2026-08,562.0,7.2\n"


def test_un_pdf_con_valor_distinto_de_un_periodo_guardado_avisa_y_lo_reemplaza(tmp_path, monkeypatch):
    csv_ = tmp_path / "m.csv"
    csv_.write_text(CABECERA + "2026-08,562.0,7.2\n", encoding="utf-8")
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"ago_corregido.pdf": AGOSTO_V2})
    avisos = actualizar_matriz(carpeta, csv_)
    assert csv_.read_text(encoding="utf-8") == CABECERA + "2026-08,570.0,7.4\n"
    assert len(avisos) == 1 and "ago_corregido.pdf" in avisos[0] and "distinto de lo guardado" in avisos[0]
    assert actualizar_matriz(carpeta, csv_) == []  # ya está guardado: sin aviso la vez siguiente


def test_un_pdf_con_el_mismo_valor_guardado_no_avisa(tmp_path, monkeypatch):
    csv_ = tmp_path / "m.csv"
    csv_.write_text(CABECERA + "2026-08,562.0,7.2\n", encoding="utf-8")
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"ago.pdf": AGOSTO_TXT})
    assert actualizar_matriz(carpeta, csv_) == []


# --- Task 9: potencia instalada (tabla "Potencia Neta [MW]" del boletín) ---

POTENCIA_TXT = (Path(__file__).parent / "fixtures" / "boletin_tabla_potencia_2026-10.txt").read_text(
    encoding="utf-8")
CABECERA_POT = ("periodo,mw_termica,mw_ernc,mw_hidraulica,mw_ernc_h2,mw_almacenamiento,mw_total,"
                "mwh_almacenamiento,mw_alm_eolica,mwh_alm_eolica,mw_alm_solar,mwh_alm_solar,"
                "mw_alm_hidraulica,mwh_alm_hidraulica,mw_alm_total,mwh_alm_total,"
                "mw_sub_solar,mw_sub_eolica,mw_sub_biogas,mw_sub_biomasa,mw_sub_geotermica,mw_sub_mini_hidro,"
                "mw_sub_termosolar,mw_sub_hid_embalse,mw_sub_hid_pasada,mw_sub_carbon,mw_sub_cogeneracion,"
                "mw_sub_fuel_oil,mw_sub_gas_natural,mw_sub_diesel,mw_sub_propano,mw_sub_petcoke,mw_sub_eolica_h2\n")
EXTRA_ASOC = ("73.0,145.0,2782.0,13370.0,60.0,249.0,3672.0,17202.0,"
              "12981.0,6424.0,60.0,608.0,83.0,676.0,108.0,3344.0,3514.0,2848.0,20.0,134.0,5213.0,3742.0,14.0,21.0,3.0")
FILA_OCT = "2026-10,11993.0,20941.0,6857.0,3.0,758.0,40552.0,3438.0," + EXTRA_ASOC + "\n"


def test_leer_potencia_del_boletin_de_octubre():
    assert leer_potencia(POTENCIA_TXT) == {
        "periodo": "2026-10",
        "mw": {"termica": 11993.0, "ernc": 20941.0, "hidraulica": 6857.0, "ernc_h2": 3.0,
               "almacenamiento": 758.0},
        "mw_total": 40552.0,
        "mwh_almacenamiento": 3438.0,
        "almacenamiento_asociado": {"eolica": [73.0, 145.0], "solar": [2782.0, 13370.0],
                                    "hidraulica": [60.0, 249.0], "total": [3672.0, 17202.0]},
        "desglose": {"solar": 12981.0, "eolica": 6424.0, "biogas": 60.0, "biomasa": 608.0, "geotermica": 83.0,
                     "mini_hidro": 676.0, "termosolar": 108.0, "hid_embalse": 3344.0, "hid_pasada": 3514.0,
                     "carbon": 2848.0, "cogeneracion": 20.0, "fuel_oil": 134.0, "gas_natural": 5213.0,
                     "diesel": 3742.0, "propano": 14.0, "petcoke": 21.0, "eolica_h2": 3.0},
    }


def test_desglose_se_omite_si_las_subfilas_no_suman_su_fila_padre():
    pot = leer_potencia(POTENCIA_TXT.replace("3.344", "1.344"))
    assert pot is not None and "desglose" not in pot  # nunca se adivina


def test_leer_potencia_no_cuenta_dos_veces_las_subfilas():
    pot = leer_potencia(POTENCIA_TXT)
    assert sum(pot["mw"].values()) == pot["mw_total"]  # BESS, Solar, Carbón... no suman aparte


def test_leer_potencia_rechaza_suma_que_no_cuadra():
    alterado = POTENCIA_TXT.replace("40.552", "41.200")
    assert "41.200" in alterado
    assert leer_potencia(alterado) is None


def test_leer_potencia_tolera_diferencia_menor_a_medio_por_ciento():
    # 40.552 -> 40.700: 0,36 % de diferencia
    assert leer_potencia(POTENCIA_TXT.replace("40.552", "40.700"))["mw_total"] == 40700.0


@pytest.mark.parametrize("fila", ["Térmica", "ERNC", "Hidráulica Convencional", "Almacenamiento [2]",
                                  "ERNC + H2", "Total General"])
def test_leer_potencia_rechaza_fila_faltante(fila):
    lineas = [l for l in POTENCIA_TXT.splitlines() if not re.match(rf"\s*{re.escape(fila)}\s+\d", l)]
    assert len(lineas) == len(POTENCIA_TXT.splitlines()) - 1
    assert leer_potencia("\n".join(lineas)) is None


def test_leer_potencia_sin_periodo_o_sin_tabla_da_none():
    assert leer_potencia("nada") is None
    sin_titulo = "\n".join(POTENCIA_TXT.splitlines()[1:])
    assert leer_potencia(sin_titulo) is None


def test_leer_potencia_acepta_punto_de_miles():
    pot = leer_potencia(POTENCIA_TXT)
    assert pot["mwh_almacenamiento"] == 3438.0 and pot["mw_total"] == 40552.0  # "3.438 MWh", "40.552"


def test_leer_potencia_mwh_ausente_queda_en_none_sin_adivinar():
    sin_mwh = POTENCIA_TXT.replace("758 MW / 3.438 MWh", "          -")
    pot = leer_potencia(sin_mwh)
    assert pot is not None and pot["mwh_almacenamiento"] is None and pot["mw"]["almacenamiento"] == 758.0


def test_leer_potencia_usa_el_periodo_de_la_tabla_1_si_la_tabla_3_no_lo_trae():
    texto = ("Tabla 1: Generación de energía eléctrica SEN Sep-26\n  Carbón 980 12,6 %\n\n"
             + POTENCIA_TXT.replace("Tabla 3: Capacidad instalada Octubre-26", "Tabla 3: Capacidad instalada"))
    assert leer_potencia(texto)["periodo"] == "2026-09"


def pot_pdf(mes: str, total: str = "40.552") -> str:
    return POTENCIA_TXT.replace("Octubre-26", mes).replace("40.552", total)


def test_actualizar_potencia_un_periodo_por_fila_y_el_mas_reciente_gana(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"b_oct.pdf": POTENCIA_TXT, "a_sep.pdf": pot_pdf("Sep-26", "40.553")})
    csv_ = tmp_path / "datos" / "p.csv"
    assert actualizar_potencia(carpeta, csv_) == []
    texto = csv_.read_text(encoding="utf-8")
    assert texto.startswith(CABECERA_POT)
    assert texto.splitlines()[1:] == [
        "2026-09,11993.0,20941.0,6857.0,3.0,758.0,40553.0,3438.0," + EXTRA_ASOC, FILA_OCT.strip()]
    assert actualizar_potencia(carpeta, csv_) == []  # idempotente
    assert csv_.read_text(encoding="utf-8") == texto
    assert ultima_potencia(csv_) == leer_potencia(POTENCIA_TXT)


def test_actualizar_potencia_avisa_cifras_distintas_para_el_mismo_periodo(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"boletin.pdf": POTENCIA_TXT,
                                                  "boletin_v2.pdf": pot_pdf("Octubre-26", "40.553")})
    csv_ = tmp_path / "p.csv"
    avisos = actualizar_potencia(carpeta, csv_)
    assert len(avisos) == 1 and "boletin.pdf y boletin_v2.pdf" in avisos[0]
    assert "2026-10" in avisos[0] and "valores distintos" in avisos[0] and "se usa boletin_v2.pdf" in avisos[0]
    assert csv_.read_text(encoding="utf-8") == CABECERA_POT + "2026-10,11993.0,20941.0,6857.0,3.0,758.0,40553.0,3438.0," + EXTRA_ASOC + "\n"


def test_actualizar_potencia_valor_guardado_distinto_se_reemplaza_con_aviso(tmp_path, monkeypatch):
    csv_ = tmp_path / "p.csv"
    csv_.write_text(CABECERA_POT + "2026-10,1.0,2.0,3.0,0.0,4.0,10.0,5.0\n", encoding="utf-8")
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"oct.pdf": POTENCIA_TXT})
    avisos = actualizar_potencia(carpeta, csv_)
    assert len(avisos) == 1 and "oct.pdf" in avisos[0] and "distinto de lo guardado" in avisos[0]
    assert csv_.read_text(encoding="utf-8") == CABECERA_POT + FILA_OCT
    assert actualizar_potencia(carpeta, csv_) == []


def test_actualizar_potencia_avisa_si_ilegible_o_sin_tabla_y_no_inventa(tmp_path, monkeypatch):
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"roto.pdf": None, "vacio.pdf": "nada",
                                                  "mala.pdf": POTENCIA_TXT.replace("40.552", "41.200"),
                                                  "oct.pdf": POTENCIA_TXT})
    csv_ = tmp_path / "p.csv"
    avisos = actualizar_potencia(carpeta, csv_)
    assert len(avisos) == 3
    assert any("roto.pdf" in a for a in avisos) and any("vacio.pdf" in a for a in avisos)
    assert any("mala.pdf" in a and "no suman" in a for a in avisos)
    assert csv_.read_text(encoding="utf-8") == CABECERA_POT + FILA_OCT


def test_actualizar_potencia_sin_pdfs_o_carpeta_inexistente(tmp_path):
    assert actualizar_potencia(tmp_path / "no_existe", tmp_path / "p.csv") == []
    assert (tmp_path / "p.csv").read_text(encoding="utf-8") == CABECERA_POT


def test_ultima_potencia_sin_archivo_vacio_o_con_filas_rotas(tmp_path):
    assert ultima_potencia(tmp_path / "no_existe.csv") is None
    csv_ = tmp_path / "p.csv"
    csv_.write_text(CABECERA_POT, encoding="utf-8")
    assert ultima_potencia(csv_) is None
    csv_.write_text(CABECERA_POT + "2026-11,x,1,1,1,1,1,1\n" + FILA_OCT, encoding="utf-8")
    assert ultima_potencia(csv_)["periodo"] == "2026-10"
    csv_.write_text(CABECERA_POT + "2026-10,11993.0,20941.0,6857.0,3.0,758.0,40552.0,\n", encoding="utf-8")
    assert ultima_potencia(csv_)["mwh_almacenamiento"] is None


def test_fila_real_con_tres_columnas_de_variacion():
    # Tabla 1 del boletín de octubre 2026: GWh, %, variación mes anterior, mismo mes año anterior, YTD
    fila = "BESS                         555          7,3%        -5,0%           161,7%            5,3%"
    assert leer_fila_bess(texto_boletin("Tabla 1: Generación de energía eléctrica SEN Octubre-26", fila)) == ("2026-10", 555.0, 7.3)


@pytest.mark.parametrize("fila", [
    "BESS 555 7,3% -5,0% 161,7%",          # cuatro cifras: no es ninguno de los dos formatos
    "BESS 555 7,3% -5,0% 161,7% 5,3% 1,0%",
    "BESS 555 7,3 -5,0% 161,7% 5,3%",       # sin % en la segunda columna
    "BESS 555% 7,3% -5,0% 161,7% 5,3%",     # GWh con %
    "BESS 555 -7,3% -5,0% 161,7% 5,3%",     # % de energía negativo
    "BESS 555 7,3% -5,0 161,7% 5,3%",       # una variación sin %
])
def test_fila_de_cinco_columnas_solo_con_el_formato_exacto(fila):
    assert leer_fila_bess(texto_boletin(TITULO_AGO, fila)) is None


def test_potencia_guarda_y_devuelve_el_almacenamiento_asociado(tmp_path, monkeypatch):
    csv_ = tmp_path / "p.csv"
    carpeta = pdfs_falsos(tmp_path, monkeypatch, {"oct.pdf": POTENCIA_TXT})
    actualizar_potencia(carpeta, csv_)
    aso = ultima_potencia(csv_)["almacenamiento_asociado"]
    assert aso == {"eolica": [73.0, 145.0], "solar": [2782.0, 13370.0],
                   "hidraulica": [60.0, 249.0], "total": [3672.0, 17202.0]}


def test_potencia_sin_columna_de_almacenamiento_asociado_no_lo_inventa():
    texto = "\n".join(l for l in POTENCIA_TXT.splitlines()
                      if not l.strip().startswith(("Eólica ", "Solar Fotovoltaica", "Hidráulica Convencional")))
    pot = leer_potencia(texto)
    assert pot is None or "eolica" not in pot.get("almacenamiento_asociado", {})
