"""Lector del reporte mensual del Ministerio y `datos/registro_ministerio.csv`."""
import csv
import json
import re
import shutil
from pathlib import Path

import pytest

from acera import boletin, entradas, registro
from acera.cli import main
from acera.render import hash_entradas

AQUI = Path(__file__).resolve().parent
FIXTURE = AQUI / "fixtures" / "reporte_proyectos_2026-10.txt"
PROYECTO = AQUI / "fixtures" / "proyecto"
PLANTILLA = AQUI.parent / "plantilla"
URL = ("https://energia.gob.cl/sites/default/files/documentos/"
       "reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf")
PDF_OCT = "reporte_de_proyectos_-_octubre_2026.pdf"
PDF_SEP = "reporte_de_proyectos_-_septiembre_2026.pdf"
MES = "2026-10"


@pytest.fixture
def texto() -> str:
    return FIXTURE.read_text(encoding="utf-8")


@pytest.fixture
def filas(texto):
    return registro.leer_reporte(texto, MES)[0]


def por_nombre(filas, nombre):
    return next(f for f in filas if f.nombre == nombre)


def quitar_filas(texto: str, *nombres: str) -> str:
    """El texto sin las líneas de datos de esos nombres (cada nombre está en una sola línea)."""
    return "\n".join(l for l in texto.split("\n") if not any(n in l for n in nombres))


# --- lector -------------------------------------------------------------------------------------

def test_lee_estela_con_nombre_anterior(filas):
    f = por_nombre(filas, "BESS Estela")
    assert f.nombre_anterior == "BESS PFV Aurora Solar"
    assert f.grupo == "Zelestra Energy"
    assert f.region == "Tarapacá"
    assert f.comuna == "Pozo Almonte"
    assert f.mw == 187.0
    assert f.mwh == 935.0
    assert f.estado == "operacion"
    assert f.mes == MES
    assert f.fecha_prevista == ""


def test_une_nombres_partidos_en_lineas(filas):
    f = por_nombre(filas, "BESS - Parque Fotovoltaico Algarrobal 200 MW")
    assert f.mwh == 1300.0
    assert f.mw == 200.0  # construcción: el encabezado trae Inversión antes de Capacidad
    assert f.grupo == "Grenergy"
    assert f.region == "Atacama"
    assert f.comuna == "Vallenar"
    assert f.estado == "construccion"
    assert f.fecha_prevista == "ene-27"
    assert por_nombre(filas, "Sistema de Almacenamiento BESS Copihue Nuevo").mwh == 80.0


def test_une_el_titular_partido_y_el_numero_en_medio(filas):
    f = por_nombre(filas, "BESS Santa Marta")
    assert f.grupo == "Empresa Consorcio Santa Marta"
    assert f.region == "Metropolitana"
    assert f.comuna == "Talagante"
    assert f.mwh == 50.0
    assert f.estado == "pruebas"


def test_miles_con_punto(filas):
    assert por_nombre(filas, "BESS - Parque Fotovoltaico Cristales").mwh == 1360.0
    assert por_nombre(filas, "BESS Elena Fase I").mwh == 3010.0
    assert por_nombre(filas, "BESS Elena Fase I").mw == 430.0


def test_titular_que_desborda_hacia_la_region(filas):
    f = por_nombre(filas, "BESS San Juan")
    assert (f.grupo, f.region, f.comuna) == ("Planta Solar San Juan SpA", "Ñuble", "Chillán")
    assert (f.mw, f.mwh, f.fecha_prevista) == (9.0, 45.0, "oct-26")


def test_fila_ilegible_se_cuenta_y_no_se_inventa(texto):
    filas, malas = registro.leer_reporte(texto, MES)
    assert malas == 1  # PSF BESS Las Violetas trae "s/i" en vez de los MWh
    assert all("Violetas" not in f.nombre for f in filas)
    assert len(filas) == 10  # 3 en operación, 3 en pruebas y 4 en construcción


def test_ignora_filas_solar(texto):
    # la Tabla 3 (generación) trae filas Solar; y una fila Solar dentro de una tabla de BESS
    # tampoco entra
    solar = ("     4     Parque Fotovoltaico Falso                              Alguien                             "
             "Atacama                     Copiapó               SEN             Solar                        "
             "   50             200")
    con_solar = texto.replace("     3     BESS Lile", solar + "\n     3     BESS Lile")
    assert solar in con_solar
    filas, malas = registro.leer_reporte(con_solar, MES)
    assert malas == 1
    assert not [f for f in filas if "Falso" in f.nombre or f.nombre == "Parque Fotovoltaico Cristales"]
    assert len(filas) == 10


SOLAR = ("     4     Parque Fotovoltaico Falso                              Alguien                             "
         "Atacama                     Copiapó               SEN             Solar                        "
         "   50             200")


def fila_bess_ilegible(texto: str, cifras: str) -> str:
    """La línea de BESS Lile con otro nombre y las cifras cambiadas (que no empiezan con dígito)."""
    lile = next(l for l in texto.split("\n") if "BESS Lile" in l)
    return re.sub(r"(BESS Ión-Litio\s+).*$", lambda m: m.group(1) + cifras,
                  lile.replace("BESS Lile", "BESS Roto"))


@pytest.mark.parametrize("cifras", ["s/i  s/i", ""])
@pytest.mark.parametrize("despues", ["solar", "bess", "fin_de_tabla"])
def test_fila_bess_ilegible_se_cuenta_aunque_siga_una_fila_no_bess(texto, cifras, despues):
    lile = next(l for l in texto.split("\n") if "BESS Lile" in l)
    rota = fila_bess_ilegible(texto, cifras)
    esperado = {"solar": [rota, SOLAR, lile], "bess": [rota, lile],
                "fin_de_tabla": [lile, rota]}[despues]
    nuevo = texto.replace(lile, "\n".join(esperado))
    assert rota in nuevo
    filas, malas = registro.leer_reporte(nuevo, MES)
    assert malas == 2  # Violetas y la fila rota
    assert len(filas) == 10
    assert all(f.nombre not in ("BESS Roto", "Parque Fotovoltaico Falso") for f in filas)


def test_sin_tablas_bess_no_hay_filas():
    assert registro.leer_reporte("Tabla 1. Algo\n  1  Foo  Bar\n", MES) == ([], 0)


def test_encabezado_sin_mwh_deja_todas_las_filas_como_ilegibles(texto):
    sin_mwh = texto.replace("MWh", "xxx")
    filas, malas = registro.leer_reporte(sin_mwh, MES)
    assert filas == []
    assert malas == 11


def test_mes_del_archivo():
    assert registro.mes_del_archivo(PDF_OCT) == "2026-10"
    assert registro.mes_del_archivo("reporte_de_proyectos_-_septiembre_2026.pdf") == "2026-09"
    assert registro.mes_del_archivo("Reporte proyectos Enero 2027.PDF") == "2027-01"
    for malo in ("reporte_de_proyectos.pdf", "reporte_octubre.pdf", "reporte_2026.pdf",
                 "reporte_marzo_abril_2026.pdf"):
        with pytest.raises(ValueError):
            registro.mes_del_archivo(malo)


# --- actualizar / cargar / errores --------------------------------------------------------------

@pytest.fixture
def textos(texto) -> dict[str, str]:
    """Lo que "devuelve pdftotext" para cada PDF de `raiz` (septiembre sin la fila de Lile)."""
    return {PDF_SEP: quitar_filas(texto, "BESS Lile"), PDF_OCT: texto}


@pytest.fixture
def raiz(tmp_path, monkeypatch, textos) -> Path:
    """Raíz con los PDF de septiembre y octubre; `pdftotext` se simula con `textos`."""
    carpeta = tmp_path / "entrada" / "ministerio"
    carpeta.mkdir(parents=True)
    (carpeta / PDF_SEP).write_bytes(b"%PDF-1.4 septiembre")
    (carpeta / PDF_OCT).write_bytes(b"%PDF-1.4 octubre")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pais.json").write_text(
        json.dumps({"plantilla_url_reporte": URL}), encoding="utf-8")
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: textos[Path(ruta).name])
    return tmp_path


def meses(filas) -> dict[str, int]:
    cuenta: dict[str, int] = {}
    for f in filas:
        cuenta[f.mes] = cuenta.get(f.mes, 0) + 1
    return cuenta


def test_actualizar_reemplaza_el_mes_y_conserva_los_otros(raiz, texto, textos):
    filas, avisos = registro.actualizar(raiz)
    assert meses(filas) == {"2026-09": 9, "2026-10": 10}
    assert any("1 fila" in a and PDF_OCT in a for a in avisos)  # la ilegible de octubre
    ruta = raiz / "datos" / "registro_ministerio.csv"
    with open(ruta, encoding="utf-8", newline="") as f:
        lector = list(csv.DictReader(f))
    assert list(lector[0]) == ["mes", "nombre", "nombre_anterior", "grupo", "region", "comuna",
                               "mw", "mwh", "estado", "fecha_prevista"]
    assert len(lector) == 19
    assert registro.cargar(raiz) == filas
    assert not [p for p in (raiz / "datos").iterdir() if p.name != "registro_ministerio.csv"]

    # octubre vuelve a leerse con menos filas: septiembre queda igual y octubre se reemplaza
    textos[PDF_OCT] = quitar_filas(texto, "BESS Lile", "BESS Estela")
    filas2, _ = registro.actualizar(raiz)
    assert meses(filas2) == {"2026-09": 9, "2026-10": 8}
    assert [f for f in filas2 if f.mes == "2026-09"] == [f for f in filas if f.mes == "2026-09"]
    assert not [f for f in filas2 if f.mes == "2026-10" and f.nombre == "BESS Estela"]
    assert registro.cargar(raiz) == filas2


def test_actualizar_es_idempotente_y_toma_el_ultimo_pdf_por_mes(raiz, textos):
    registro.actualizar(raiz)
    antes = (raiz / "datos" / "registro_ministerio.csv").read_bytes()
    # un segundo archivo del mismo mes, que por nombre es el más reciente, manda
    (raiz / "entrada" / "ministerio" / "reporte_de_proyectos_-_octubre_2026_v2.pdf").write_bytes(b"x")
    textos["reporte_de_proyectos_-_octubre_2026_v2.pdf"] = textos[PDF_OCT]
    registro.actualizar(raiz)
    assert (raiz / "datos" / "registro_ministerio.csv").read_bytes() == antes


def test_actualizar_sin_carpeta_no_escribe_nada(tmp_path):
    assert registro.actualizar(tmp_path) == ([], [])
    assert not (tmp_path / "datos").exists()


def test_actualizar_con_pdf_ilegible_avisa_y_conserva(raiz, monkeypatch):
    registro.actualizar(raiz)
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: None)
    filas, avisos = registro.actualizar(raiz)
    assert meses(filas) == {"2026-09": 9, "2026-10": 10}
    assert any("no se pudo leer" in a for a in avisos)


def test_cargar_sin_archivo(tmp_path):
    assert registro.cargar(tmp_path) == []


def test_errores_sin_carpeta_es_vacio(tmp_path):
    assert registro.errores(tmp_path) == []


def test_errores_sin_filas_bess(raiz, texto, textos):
    textos[PDF_OCT] = "Tabla 1. Otra cosa\n  1  Algo  Otro\n"
    errores = registro.errores(raiz)
    assert len(errores) == 1
    assert PDF_OCT in errores[0] and "ninguna fila BESS" in errores[0]


def test_errores_cae_mas_de_30_por_ciento_contra_mes_anterior(raiz, texto, textos):
    registro.actualizar(raiz)  # septiembre 9 filas, octubre 10
    assert registro.errores(raiz) == []
    # 6 filas contra las 9 de septiembre: cae 33 %
    textos[PDF_OCT] = quitar_filas(
        texto, "BESS Lile", "BESS Estela", "BESS San Juan", "BESS Elena")
    errores = registro.errores(raiz)
    assert len(errores) == 1 and PDF_OCT in errores[0] and "30 %" in errores[0]
    # 7 filas contra 9: cae 22 %, se acepta
    textos[PDF_OCT] = quitar_filas(texto, "BESS Lile", "BESS Estela", "BESS San Juan")
    assert registro.errores(raiz) == []


def test_errores_compara_contra_el_registro_guardado(raiz, texto, textos):
    registro.actualizar(raiz)
    (raiz / "entrada" / "ministerio" / PDF_SEP).unlink()  # septiembre solo queda en el CSV
    textos[PDF_OCT] = quitar_filas(
        texto, "BESS Lile", "BESS Estela", "BESS San Juan", "BESS Elena")
    assert len(registro.errores(raiz)) == 1


def test_primer_mes_solo_exige_una_fila(raiz, texto, textos):
    (raiz / "entrada" / "ministerio" / PDF_SEP).unlink()
    textos[PDF_OCT] = "\n".join(texto.split("\n")[:9])  # solo la tabla de operación
    assert len(registro.leer_reporte(textos[PDF_OCT], MES)[0]) == 3
    assert registro.errores(raiz) == []
    textos[PDF_OCT] = quitar_filas(textos[PDF_OCT], "BESS Lile", "BESS Elena")
    assert registro.errores(raiz) == []  # una fila basta


def test_errores_nombre_de_archivo_sin_mes(raiz):
    (raiz / "entrada" / "ministerio" / "reporte.pdf").write_bytes(b"x")
    errores = registro.errores(raiz)
    assert any("reporte.pdf" in e and "mes" in e for e in errores)


def test_errores_pdf_que_no_se_puede_leer(raiz, monkeypatch):
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: None)
    errores = registro.errores(raiz)
    assert len(errores) == 2 and all("no se pudo leer" in e for e in errores)


def test_errores_plantilla_url_solo_se_exige_con_pdf(raiz, tmp_path):
    (raiz / "config" / "pais.json").write_text("{}", encoding="utf-8")
    assert any("plantilla_url_reporte" in e for e in registro.errores(raiz))
    sin_pdf = tmp_path / "otra"
    (sin_pdf / "entrada" / "ministerio").mkdir(parents=True)
    assert registro.errores(sin_pdf) == []  # carpeta vacía: la clave no se exige


def test_validar_config_acepta_y_comprueba_plantilla_url_reporte():
    base = json.loads((PROYECTO / "config" / "pais.json").read_text(encoding="utf-8"))
    assert entradas._validar_config(base) == []  # sin la clave sigue siendo válida
    assert entradas._validar_config({**base, "plantilla_url_reporte": URL}) == []
    for malo in ("https://x.example/{anio}.pdf", "https://x.example/{mes_nombre}.pdf", "", 7):
        problemas = entradas._validar_config({**base, "plantilla_url_reporte": malo})
        assert len(problemas) == 1 and "plantilla_url_reporte" in problemas[0]


def test_validar_config_acepta_y_comprueba_tolerancia_cifras():
    base = json.loads((PROYECTO / "config" / "pais.json").read_text(encoding="utf-8"))
    assert entradas._validar_config({**base, "tolerancia_cifras": 0.2}) == []
    for malo in (0, -0.1, "0.15", None, True, float("nan")):
        problemas = entradas._validar_config({**base, "tolerancia_cifras": malo})
        assert len(problemas) == 1 and "tolerancia_cifras" in problemas[0], malo
    real = json.loads((AQUI.parent / "config" / "pais.json").read_text(encoding="utf-8"))
    assert real["tolerancia_cifras"] == 0.15


# --- conexión con el pipeline -------------------------------------------------------------------

@pytest.fixture
def proyecto(tmp_path, monkeypatch, texto) -> Path:
    monkeypatch.setenv("ACERA_PLANTILLA", str(PLANTILLA))
    destino = tmp_path / "proyecto"
    shutil.copytree(PROYECTO, destino)
    config = json.loads((destino / "config" / "pais.json").read_text(encoding="utf-8"))
    config["plantilla_url_reporte"] = URL
    (destino / "config" / "pais.json").write_text(json.dumps(config), encoding="utf-8")
    (destino / "entrada" / "ministerio").mkdir()
    (destino / "entrada" / "ministerio" / PDF_OCT).write_bytes(b"%PDF-1.4 octubre")
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: texto)
    return destino


def correr(capsys, proyecto, cmd, *args):
    capsys.readouterr()
    codigo = main([cmd, "--raiz", str(proyecto), "--fecha", "2026-11-30", *args])
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def test_procesar_escribe_el_registro_avisa_y_lo_incluye_en_el_hash(proyecto, capsys):
    codigo, out, err = correr(capsys, proyecto, "procesar")
    assert codigo == 0, err
    assert len(registro.cargar(proyecto)) == 10
    assert "Aviso: " in out and "1 fila" in out  # la fila ilegible llega a los avisos
    assert (proyecto / "estado" / "entradas.sha256").read_text(encoding="utf-8") == (
        hash_entradas(proyecto) + "\n")
    # tocar el PDF cambia el hash aunque el CSV del registro no cambie
    antes = hash_entradas(proyecto)
    (proyecto / "entrada" / "ministerio" / PDF_OCT).write_bytes(b"%PDF-1.4 otro")
    assert hash_entradas(proyecto) != antes


def test_render_actualiza_el_registro_y_guarda_el_hash_final(proyecto, capsys):
    assert correr(capsys, proyecto, "procesar")[0] == 0
    (proyecto / "datos" / "registro_ministerio.csv").unlink()
    (proyecto / "entrada" / "ministerio" / PDF_OCT).write_bytes(b"%PDF-1.4 reemitido")
    codigo, out, err = correr(capsys, proyecto, "render")
    assert codigo == 0, err
    assert len(registro.cargar(proyecto)) == 10
    assert (proyecto / "estado" / "entradas.sha256").read_text(encoding="utf-8") == (
        hash_entradas(proyecto) + "\n")
    assert correr(capsys, proyecto, "render")[1].strip() == "Sin cambios"


def test_render_con_el_registro_commiteado_y_sin_cambios_dice_sin_cambios(proyecto, capsys):
    """Un checkout fresco de la rama (con `datos/registro_ministerio.csv` commiteado por CI) no
    reconstruye: el hash que dejó `procesar` incluye el registro y sigue igual."""
    assert correr(capsys, proyecto, "procesar")[0] == 0
    assert (proyecto / "datos" / "registro_ministerio.csv").is_file()
    codigo, out, err = correr(capsys, proyecto, "render")
    assert codigo == 0, err
    assert out.strip() == "Sin cambios"


def test_validar_falla_si_el_pdf_no_trae_filas_bess(proyecto, capsys, monkeypatch):
    assert correr(capsys, proyecto, "validar")[0] == 0
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: "Tabla 1. Otra cosa\n")
    codigo, out, err = correr(capsys, proyecto, "validar")
    assert codigo != 0
    assert "ninguna fila BESS" in out + err
