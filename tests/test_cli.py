"""CLI de punta a punta: cada prueba trabaja sobre una copia del proyecto mínimo en tmp_path."""
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from acera import capacidades, fuentes, resumen
from acera.cli import main
from acera.comparar import validar
from acera.datos import Dato
from acera.lectura import leer_csv
from acera.render import hash_entradas
from acera.red import Sesion
from servidor_local import Servidor, html

REPO = Path(__file__).resolve().parent.parent
PLANTILLA = REPO / "plantilla"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "proyecto"
CSV = "entrada/Mapa de Proyectos ACERA.csv"
FECHA = "2026-11-30"
MARCADOR = "MARCADOR-INTERNO-7f3a"
BANNER = "Versión con datos internos de BYD"
SALIDAS = ("estado/proyectos.csv", "estado/resumen.json", "estado/entradas.sha256",
           "datos/matriz_energia.csv", "pendientes.json", "dashboard.html",
           "dashboard_sin_interno.html", "docs/resumen-pr.md")


@pytest.fixture(autouse=True)
def plantilla_real(monkeypatch):
    monkeypatch.setenv("ACERA_PLANTILLA", str(PLANTILLA))


@pytest.fixture
def raiz(tmp_path) -> Path:
    destino = tmp_path / "proyecto"
    shutil.copytree(FIXTURE, destino)
    return destino


@pytest.fixture
def correr(capsys):
    def _correr(raiz: Path, cmd: str, *args: str, fecha: str = FECHA):
        capsys.readouterr()
        codigo = main([cmd, "--raiz", str(raiz), "--fecha", fecha, *args])
        salida = capsys.readouterr()
        return codigo, salida.out, salida.err
    return _correr


def foto(raiz: Path) -> dict[str, bytes]:
    return {p.relative_to(raiz).as_posix(): p.read_bytes()
            for p in sorted(raiz.rglob("*")) if p.is_file()}


def leer(raiz: Path, rel: str) -> str:
    return (raiz / rel).read_text(encoding="utf-8")


def datos_html(raiz: Path, nombre: str = "dashboard.html") -> dict:
    html = leer(raiz, nombre)
    m = re.search(r'<script type="application/json" id="datos">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


def pendientes(raiz: Path) -> list[dict]:
    return json.loads(leer(raiz, "pendientes.json"))


def editar(raiz: Path, rel: str, viejo: str, nuevo: str) -> None:
    ruta = raiz / rel
    texto = ruta.read_text(encoding="utf-8")
    assert viejo in texto
    ruta.write_text(texto.replace(viejo, nuevo), encoding="utf-8")


def sin_temporales(raiz: Path) -> bool:
    return not list(raiz.glob(".acera-tmp-*"))


def ids_por_nombre(raiz: Path, estado: str = "estado") -> dict[str, str]:
    with open(raiz / estado / "proyectos.csv", encoding="utf-8", newline="") as f:
        return {r["nombre"]: r["id"] for r in csv.DictReader(f)}


# --- validar ---------------------------------------------------------------


def test_validar_ok_devuelve_0(raiz, correr):
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 0
    assert "Validación correcta" in out
    assert foto(raiz) == foto(FIXTURE)  # no escribe nada


def test_validar_falla_devuelve_1_con_alerta(raiz, correr):
    editar(raiz, CSV, '"Región"', '"Region"')
    codigo, out, err = correr(raiz, "validar")
    assert codigo == 1
    assert "Columnas faltantes" in out and "Región" in out
    assert "Traceback" not in out + err


# --- procesar: salidas y primer mes ----------------------------------------


def test_primer_mes_sin_estado_escribe_todo(raiz, correr):
    assert not (raiz / "estado").exists()
    codigo, out, err = correr(raiz, "procesar")
    assert codigo == 0, out + err
    for rel in SALIDAS:
        assert (raiz / rel).is_file(), rel
    hist = raiz / "historial" / "2026-11"
    assert (hist / "Mapa de Proyectos ACERA.csv").read_bytes() == (raiz / CSV).read_bytes()
    assert (hist / "dashboard.html").read_bytes() == (raiz / "dashboard.html").read_bytes()
    assert (hist / "dashboard_sin_interno.html").read_bytes() == \
        (raiz / "dashboard_sin_interno.html").read_bytes()
    assert sin_temporales(raiz)
    assert ids_por_nombre(raiz)["Alfa BESS"] == "P0001"
    assert "4 pendientes por investigar" in out


def test_resumen_json_coincide_con_la_definicion_de_validar(raiz, correr):
    correr(raiz, "procesar")
    resumen_json = json.loads(leer(raiz, "estado/resumen.json"))
    assert resumen_json == {"proyectos": 12, "mwh_alm": 1620.0}
    filas = leer_csv(raiz / CSV)
    assert validar(filas, resumen_json, 0.0) == []


def test_hash_guardado_es_el_de_las_entradas(raiz, correr):
    correr(raiz, "procesar")
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


def test_pendientes_json_formato(raiz, correr):
    correr(raiz, "procesar")
    texto = leer(raiz, "pendientes.json")
    items = json.loads(texto)
    assert texto == json.dumps(items, ensure_ascii=False, indent=2) + "\n"
    # primero la etapa (En Operación, En Construcción, Aprobado), luego MWh descendente
    assert [i["id"] for i in items] == ["P0010", "P0012", "P0005", "P0007"]
    assert set(items[0]) == {"id", "nombre", "titular", "mwh", "region", "motivo"}
    # el interno confirmado (Beta, Gamma) y lo público confirmado cuentan como cubiertos
    assert {"P0001", "P0002", "P0006"}.isdisjoint(i["id"] for i in items)


def mapa_por_etapas(raiz: Path) -> None:
    """Un proyecto BESS nuevo por etapa; el más grande (900 MWh) es el más temprano."""
    encabezado = leer(raiz, CSV).splitlines()[0]
    filas = [("Alfa Calificación", "En Calificación", 900), ("Beta Aprobado", "Aprobado", 700),
             ("Gamma Construcción", "En Construcción", 300), ("Delta Pruebas", "En Pruebas", 200),
             ("Epsilon Operación", "En Operación", 150), ("Zeta Operación", "En Operación", 400)]
    cuerpo = [f'"{n}","{e}","Titular {n} SpA","01/10/2026","BESS","Utility Scale","Sí","","SEN",'
              f'"Atacama","Almacenamiento","","{m // 4}","{m}","","",""' for n, e, m in filas]
    (raiz / CSV).write_text("\n".join([encabezado, *cuerpo]) + "\n", encoding="utf-8")
    proveedores = raiz / "datos" / "proveedores.csv"  # sin proveedores ya confirmados
    proveedores.write_text(leer(raiz, "datos/proveedores.csv").splitlines()[0] + "\n",
                           encoding="utf-8")


ORDEN_ETAPAS = ["Zeta Operación", "Epsilon Operación", "Delta Pruebas", "Gamma Construcción",
                "Beta Aprobado", "Alfa Calificación"]


def test_pendientes_ordenados_por_etapa_del_config_y_luego_mwh(raiz, correr):
    mapa_por_etapas(raiz)
    assert correr(raiz, "procesar")[0] == 0
    items = pendientes(raiz)
    assert [i["nombre"] for i in items] == ORDEN_ETAPAS
    # el más grande (900 MWh, En Calificación) va después del operativo más chico (150 MWh)
    nombres = [i["nombre"] for i in items]
    assert nombres.index("Epsilon Operación") < nombres.index("Alfa Calificación")
    assert all(set(i) == {"id", "nombre", "titular", "mwh", "region", "motivo"} for i in items)


def test_render_ordena_pendientes_igual_que_procesar(raiz, correr):
    mapa_por_etapas(raiz)
    assert correr(raiz, "procesar")[0] == 0
    (raiz / "pendientes.json").unlink()
    assert correr(raiz, "render")[0] == 0
    assert [i["nombre"] for i in pendientes(raiz)] == ORDEN_ETAPAS


def test_modulo_ejecutable_con_pythonpath(raiz):
    r = subprocess.run(
        [sys.executable, "-m", "acera.cli", "validar", "--raiz", str(raiz), "--fecha", FECHA],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")})
    assert r.returncode == 0, r.stderr
    assert "Validación correcta" in r.stdout


# --- idempotencia -----------------------------------------------------------


def test_csv_identico_no_hace_nada(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    antes = foto(raiz)
    mtimes = {p: p.stat().st_mtime_ns for p in raiz.rglob("*") if p.is_file()}
    codigo, out, _ = correr(raiz, "procesar", "--solo-si-cambio")
    assert codigo == 0 and "Sin cambios" in out
    assert foto(raiz) == antes
    assert {p: p.stat().st_mtime_ns for p in raiz.rglob("*") if p.is_file()} == mtimes
    # y render tampoco toca nada
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and "Sin cambios" in out
    assert {p: p.stat().st_mtime_ns for p in raiz.rglob("*") if p.is_file()} == mtimes


def test_procesar_repetido_no_modifica_contenido(raiz, correr):
    # misma base de comparación (main aún sin estado): la segunda corrida da lo mismo
    sin_main = ("--base-diff", str(raiz / "no-existe"))
    correr(raiz, "procesar", *sin_main)
    antes = foto(raiz)
    mtimes = {p: p.stat().st_mtime_ns for p in raiz.rglob("*") if p.is_file()}
    assert correr(raiz, "procesar", *sin_main)[0] == 0
    assert foto(raiz) == antes
    cambiados = {p.relative_to(raiz).as_posix() for p, m in mtimes.items()
                 if p.stat().st_mtime_ns != m}
    assert cambiados <= {"estado/entradas.sha256"}  # la marca se borra y se vuelve a mover


@pytest.mark.parametrize("rel,viejo,nuevo", [
    (CSV, '"Lambda Solar"', '"Lambda Solar Dos"'),
    ("datos/proveedores.csv", "Acciona", "Sacyr"),
    ("datos/alias.csv", "BYD Energy Storage", "BYD Storage"),
])
def test_solo_si_cambio_procesa_si_cambia_una_entrada(raiz, correr, rel, viejo, nuevo):
    correr(raiz, "procesar")
    editar(raiz, rel, viejo, nuevo)
    codigo, out, _ = correr(raiz, "procesar", "--solo-si-cambio")
    assert codigo == 0 and "Sin cambios" not in out
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


def test_solo_si_cambio_sin_historial_procesa(raiz, correr):
    codigo, out, _ = correr(raiz, "procesar", "--solo-si-cambio")
    assert codigo == 0 and (raiz / "dashboard.html").is_file()


def test_dos_corridas_mismos_ids(raiz, correr):
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 1.0')
    correr(raiz, "procesar")
    ids1 = ids_por_nombre(raiz)
    correr(raiz, "procesar")
    assert ids_por_nombre(raiz) == ids1
    # las filas cambian de orden y llega una nueva: los ids existentes no se mueven
    lineas = leer(raiz, CSV).splitlines(keepends=True)
    cabecera, filas = lineas[0], lineas[1:]
    nueva = filas[0].replace("Alfa BESS", "Aaa BESS Nuevo").replace("9001", "9999")
    (raiz / CSV).write_text("".join([cabecera, nueva, *reversed(filas)]), encoding="utf-8")
    assert correr(raiz, "procesar")[0] == 0
    ids2 = ids_por_nombre(raiz)
    assert {n: i for n, i in ids2.items() if n in ids1} == ids1
    assert ids2["Aaa BESS Nuevo"] == "P0013"


def test_base_ids_conserva_los_ids_de_la_rama_y_base_diff_compara_con_main(raiz, correr):
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 1.0')
    correr(raiz, "procesar")
    main_estado = raiz.parent / "main_estado"
    shutil.copytree(raiz / "estado", main_estado)
    nuevo = "Nuevo X BESS"
    lineas = leer(raiz, CSV).splitlines(keepends=True)
    fila_x = lineas[1].replace("Alfa BESS", nuevo).replace("9001", "9901")
    (raiz / CSV).write_text("".join([*lineas, fila_x]), encoding="utf-8")
    args = ("--base-diff", str(main_estado), "--base-ids", str(raiz / "estado"))
    assert correr(raiz, "procesar", *args)[0] == 0
    assert ids_por_nombre(raiz)[nuevo] == "P0013"
    # llega otro proyecto que se ordena antes: el de la rama conserva P0013
    fila_y = lineas[1].replace("Alfa BESS", "Aaa Otro BESS").replace("9001", "9902")
    (raiz / CSV).write_text("".join([*lineas, fila_x, fila_y]), encoding="utf-8")
    assert correr(raiz, "procesar", *args)[0] == 0
    ids = ids_por_nombre(raiz)
    assert ids[nuevo] == "P0013" and ids["Aaa Otro BESS"] == "P0014"
    # los nuevos (de la comparación con main) salen con los ids definitivos
    por_id = {i["id"]: i for i in pendientes(raiz)}
    assert por_id["P0013"]["nombre"] == nuevo and por_id["P0013"]["motivo"] == "nuevo"
    assert por_id["P0014"]["nombre"] == "Aaa Otro BESS" and por_id["P0014"]["motivo"] == "nuevo"
    md = leer(raiz, "docs/resumen-pr.md")
    assert "P0014" in md and "Aaa Otro BESS" in md
    # "Nuevo X" y "Aaa" salen del CSV de la rama (quedan retirados) y entra otro: su id
    # definitivo es P0015, aunque frente a main sea el primer nuevo (la comparación lo numera P0013)
    fila_z = lineas[1].replace("Alfa BESS", "Zzz Tercero BESS").replace("9001", "9903")
    (raiz / CSV).write_text("".join([*lineas, fila_z]), encoding="utf-8")
    assert correr(raiz, "procesar", *args)[0] == 0
    assert ids_por_nombre(raiz)["Zzz Tercero BESS"] == "P0015"
    por_id = {i["id"]: i for i in pendientes(raiz)}
    assert por_id["P0015"]["motivo"] == "nuevo" and "P0013" not in por_id
    assert "P0015 Zzz Tercero BESS" in seccion(leer(raiz, "docs/resumen-pr.md"), "Proyectos nuevos")


def test_base_inexistente_equivale_a_primer_mes(raiz, correr):
    codigo, _, _ = correr(raiz, "procesar", "--base-diff", str(raiz / "no-existe"),
                          "--base-ids", str(raiz / "tampoco"))
    assert codigo == 0
    assert ids_por_nombre(raiz)["Zeta BESS sin MWh"] == "P0012"


# --- fallos: alerta y nada escrito -----------------------------------------


def comprobar_aborto(raiz, correr, antes, esperado: str, *args, fecha: str = FECHA):
    codigo, out, err = correr(raiz, "procesar", *args, fecha=fecha)
    assert codigo == 1
    assert esperado in out
    assert "Traceback" not in out + err and 0 < len(err.strip().splitlines()) <= 2
    assert foto(raiz) == antes
    assert sin_temporales(raiz)


def test_columnas_cambiadas_no_escribe_dashboard(raiz, correr):
    editar(raiz, CSV, '"Capacidad Almacenamiento [MWh]"', '"Capacidad [MWh]"')
    antes = foto(raiz)
    comprobar_aborto(raiz, correr, antes, "Capacidad Almacenamiento [MWh]")
    assert not (raiz / "dashboard.html").exists() and not (raiz / "estado").exists()


def test_alerta_es_el_texto_del_issue(raiz, correr):
    editar(raiz, CSV, '"Región"', '"Region"')
    _, out, err = correr(raiz, "procesar")
    assert out.startswith("# ") and "## Errores" in out and "## Qué hacer" in out
    assert "- Columnas faltantes en el CSV: Región" in out
    assert FECHA in out
    assert "alerta" in err.lower()


def test_totales_fuera_de_rango_aborta(raiz, correr):
    correr(raiz, "procesar")
    lineas = leer(raiz, CSV).splitlines(keepends=True)
    (raiz / CSV).write_text("".join(lineas[:6]), encoding="utf-8")  # 5 de 12 proyectos
    antes = foto(raiz)
    comprobar_aborto(raiz, correr, antes, "Total de proyectos fuera de ±15%")


def test_totales_se_comparan_contra_base_diff(raiz, correr):
    correr(raiz, "procesar")
    main_estado = raiz.parent / "main_estado"
    shutil.copytree(raiz / "estado", main_estado)
    (main_estado / "resumen.json").write_text('{"proyectos": 12, "mwh_alm": 5000}\n')
    antes = foto(raiz)
    comprobar_aborto(raiz, correr, antes, "MWh con almacenamiento fuera de ±15%",
                     "--base-diff", str(main_estado))


def test_csv_vacio_aborta(raiz, correr):
    cabecera = leer(raiz, CSV).splitlines(keepends=True)[0]
    (raiz / CSV).write_text(cabecera, encoding="utf-8")
    comprobar_aborto(raiz, correr, foto(raiz), "El CSV está vacío")


def test_region_desconocida_alerta_sin_traceback(raiz, correr):
    editar(raiz, CSV, '"Antofagasta"', '"Narnia"')
    comprobar_aborto(raiz, correr, foto(raiz), "Narnia")


def test_cifra_no_finita_en_el_csv_alerta(raiz, correr):
    editar(raiz, CSV, '"400"', '"nan"')
    comprobar_aborto(raiz, correr, foto(raiz), "Alfa BESS")


def test_fila_mas_corta_que_la_cabecera_alerta(raiz, correr):
    with open(raiz / CSV, "a", encoding="utf-8") as f:
        f.write('"Solo dos","columnas"\n')
    comprobar_aborto(raiz, correr, foto(raiz), "menos columnas")


def test_csv_no_utf8_alerta_con_la_pista_de_como_exportarlo(raiz, correr):
    (raiz / CSV).write_bytes(leer(raiz, CSV).lstrip("\ufeff").replace("Alfa", "Álfa").encode("latin-1"))
    comprobar_aborto(raiz, correr, foto(raiz), "exporta de nuevo con el botón del mapa")


def test_csv_con_punto_y_coma_alerta_sin_listar_las_columnas(raiz, correr):
    texto = leer(raiz, CSV)
    (raiz / CSV).write_text(texto.replace('","', '";"'), encoding="utf-8")
    comprobar_aborto(raiz, correr, foto(raiz), "separado por punto y coma")
    assert "Columnas faltantes" not in correr(raiz, "validar")[1]


def test_csv_ausente_alerta(raiz, correr):
    (raiz / CSV).unlink()
    comprobar_aborto(raiz, correr, foto(raiz), "Mapa de Proyectos ACERA.csv")


@pytest.mark.parametrize("rel,viejo,nuevo,esperado", [
    ("datos/proveedores.csv", "oficial", "rumor", "tipo_fuente"),
    ("datos/proveedores.csv", "2026-12-15", "15/12/2026", "revisar_desde"),
    ("datos/byd_interno.csv", "proveedor_baterias,200", "socio,200", "rol"),
    ("datos/alias.csv", "proveedor,", "marca,", "tipo desconocido"),
    ("config/pais.json", '"tolerancia": 0.15,', "", "tolerancia"),
])
def test_datos_invalidos_alertan_sin_escribir(raiz, correr, rel, viejo, nuevo, esperado):
    editar(raiz, rel, viejo, nuevo)
    comprobar_aborto(raiz, correr, foto(raiz), esperado)


def test_la_alerta_de_totales_fuera_de_rango_dice_como_aceptar_un_salto_real(raiz, correr):
    correr(raiz, "procesar")
    lineas = leer(raiz, CSV).splitlines(keepends=True)
    (raiz / CSV).write_text("".join(lineas[:6]), encoding="utf-8")
    codigo, out, _ = correr(raiz, "procesar")
    assert codigo == 1
    assert "sube `tolerancia` en `config/pais.json` (por ejemplo 0.3)" in out
    assert "vuelve a subir el CSV" in out


CONFIG_MALA = [
    ('"tolerancia": 0.15', '"tolerancia": "0.3"', "tolerancia"),
    ('"tolerancia": 0.15', '"tolerancia": null', "tolerancia"),
    ('"tolerancia": 0.15', '"tolerancia": 0', "tolerancia"),
    ('"tolerancia": 0.15', '"tolerancia": true', "tolerancia"),
    ('"umbral_mwh": 100', '"umbral_mwh": "100"', "umbral_mwh"),
    ('"umbral_mwh": 100', '"umbral_mwh": -5', "umbral_mwh"),
    ('"estados": ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"]',
     '"estados": []', "estados"),
    ('"estados": ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"]',
     '"estados": "En Operación"', "estados"),
    ('"estados_por_defecto": ["En Operación", "En Pruebas"]', '"estados_por_defecto": []',
     "estados_por_defecto"),
    ('"estados_por_defecto": ["En Operación", "En Pruebas"]',
     '"estados_por_defecto": ["En Operación", "Cerrado"]', "estados_por_defecto"),
    ('"estados_por_defecto": ["En Operación", "En Pruebas"]',
     '"estados_por_defecto": ["En Operación", 3]', "estados_por_defecto"),
    ('"dias_revision": 90', '"dias_revision": 90.5', "dias_revision"),
    ('"dias_revision": 90', '"dias_revision": 0', "dias_revision"),
    ('"dias_revision": 90', '"dias_revision": "90"', "dias_revision"),
    ('"dias_revision": 90', '"dias_revision": 90,\n  "tope_busquedas": 0', "tope_busquedas"),
    ('"dias_revision": 90', '"dias_revision": 90,\n  "tope_busquedas": "60"', "tope_busquedas"),
    ('"dias_revision": 90', '"dias_revision": 90,\n  "tope_copias_mes": 0', "tope_copias_mes"),
    ('"dias_revision": 90', '"dias_revision": 90,\n  "tope_copias_mes": "30"', "tope_copias_mes"),
    ('"dias_revision": 90', '"dias_revision": 90,\n  "tope_copias_mes": 2.5', "tope_copias_mes"),
]


@pytest.mark.parametrize("viejo,nuevo,campo", CONFIG_MALA)
def test_config_con_tipos_erroneos_alerta_sin_traceback_y_sin_escribir(raiz, correr, viejo,
                                                                       nuevo, campo):
    editar(raiz, "config/pais.json", viejo, nuevo)
    comprobar_aborto(raiz, correr, foto(raiz), f"config/pais.json: {campo} debe ser")
    codigo, out, err = correr(raiz, "validar")
    assert codigo == 1 and campo in out and "Traceback" not in out + err


@pytest.mark.parametrize("contenido", ["null", "[]", '"x"', "42"])
def test_config_que_no_es_un_objeto_alerta(raiz, correr, contenido):
    (raiz / "config" / "pais.json").write_text(contenido, encoding="utf-8")
    comprobar_aborto(raiz, correr, foto(raiz), "config/pais.json")


def test_config_valida_con_enteros_y_flotantes_se_acepta(raiz, correr):
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 1')
    editar(raiz, "config/pais.json", '"umbral_mwh": 100', '"umbral_mwh": 99.5')
    assert correr(raiz, "validar")[0] == 0


def test_proveedores_sin_columnas_alerta(raiz, correr):
    (raiz / "datos/proveedores.csv").write_text("id_proyecto,valor\nP0001,CATL\n",
                                                encoding="utf-8")
    comprobar_aborto(raiz, correr, foto(raiz), "columnas faltantes")


def test_falla_en_el_render_no_cambia_ninguna_salida(raiz, correr, tmp_path, monkeypatch):
    assert correr(raiz, "procesar")[0] == 0
    mala = tmp_path / "plantilla_mala"  # a la plantilla le faltan marcadores: el render falla
    shutil.copytree(PLANTILLA, mala)
    (mala / "dashboard.html").write_text("<html><!--DATOS--></html>", encoding="utf-8")
    monkeypatch.setenv("ACERA_PLANTILLA", str(mala))
    antes = foto(raiz)
    comprobar_aborto(raiz, correr, antes, "No se pudo generar el dashboard", fecha="2026-12-20")


# --- con_interno ------------------------------------------------------------


def test_con_interno_solo_en_dashboard_con_interno(raiz, correr):
    correr(raiz, "procesar")
    con, sin = datos_html(raiz), datos_html(raiz, "dashboard_sin_interno.html")
    assert con["con_interno"] is True and sin["con_interno"] is False
    html_con, html_sin = leer(raiz, "dashboard.html"), leer(raiz, "dashboard_sin_interno.html")
    assert BANNER in html_con and BANNER not in html_sin
    assert MARCADOR not in html_con and MARCADOR not in html_sin  # las notas internas no van al HTML
    # la fila sin asociar y las discrepancias viven solo en el resumen del PR, no en la página
    assert "Proyecto Inexistente" not in html_con + html_sin
    assert "sin_asociar" not in con and "discrepancias" not in con
    assert "sin_asociar" not in sin and "discrepancias" not in sin
    assert "Proyecto Inexistente" in leer(raiz, "docs/resumen-pr.md")
    internos_sin = [p[c] for p in sin["proyectos"] for c in ("bateria", "epc", "bop")
                    if p[c] and p[c]["interno"]]
    assert internos_sin == []
    por_id = {p["id"]: p for p in con["proyectos"]}
    assert por_id["P0006"]["bateria"]["valor"] == "BYD" and por_id["P0006"]["bateria"]["interno"]
    sin_por_id = {p["id"]: p for p in sin["proyectos"]}
    assert sin_por_id["P0006"]["bateria"]["valor"] == "Sungrow"
    assert "## Discrepancias entre fuentes (1)" in leer(raiz, "docs/resumen-pr.md")


def test_sin_filas_internas_asociadas_no_hay_banner(raiz, correr):
    (raiz / "datos/byd_interno.csv").write_text(
        "proyecto,titular,rol,MWh_BYD,estado,nota\n", encoding="utf-8")
    correr(raiz, "procesar")
    assert datos_html(raiz)["con_interno"] is False
    assert BANNER not in leer(raiz, "dashboard.html")
    assert (raiz / "dashboard_sin_interno.html").read_bytes() == \
        (raiz / "dashboard.html").read_bytes()


def test_solo_filas_sin_asociar_tampoco_activan_con_interno(raiz, correr):
    (raiz / "datos/byd_interno.csv").write_text(
        "proyecto,titular,rol,MWh_BYD,estado,nota\n"
        "Proyecto Inexistente,,epc,,confirmado,x\n", encoding="utf-8")
    correr(raiz, "procesar")
    assert datos_html(raiz)["con_interno"] is False
    assert "Proyecto Inexistente" in leer(raiz, "docs/resumen-pr.md")


def test_canonizacion_tambien_de_las_filas_internas(raiz, correr):
    # el alias lleva a "BYD Company" tanto la grafía pública como el "BYD" fijo del panel interno
    with open(raiz / "datos/alias.csv", "a", encoding="utf-8") as f:
        f.write("proveedor,BYD,BYD Company\nproveedor,BYD Energy Storage,BYD Company\n")
    correr(raiz, "procesar")
    con = datos_html(raiz)
    por_id = {p["id"]: p for p in con["proyectos"]}
    assert por_id["P0002"]["bateria"]["valor"] == "BYD Company"
    assert por_id["P0006"]["bateria"]["valor"] == "BYD Company"
    seccion_disc = leer(raiz, "docs/resumen-pr.md").split("## Discrepancias entre fuentes")[1] \
        .split("## Proyectos grandes")[0]
    assert "P0006" in seccion_disc and "P0002" not in seccion_disc


def test_canonizacion_antes_de_resolver(raiz, correr):
    # P0002: prensa "BYD Energy Storage" (alias de BYD) y el interno "BYD": no es discrepancia
    correr(raiz, "procesar")
    con = datos_html(raiz)
    seccion_disc = leer(raiz, "docs/resumen-pr.md").split("## Discrepancias entre fuentes")[1] \
        .split("## Proyectos grandes")[0]
    assert "P0006" in seccion_disc and "P0002" not in seccion_disc
    por_id = {p["id"]: p for p in con["proyectos"]}
    assert por_id["P0002"]["bateria"]["valor"] == "BYD"
    sin = datos_html(raiz, "dashboard_sin_interno.html")
    assert {p["id"]: p for p in sin["proyectos"]}["P0002"]["bateria"]["valor"] == "BYD"
    assert "P0002" not in seccion(leer(raiz, "docs/resumen-pr.md"), "Discrepancias entre fuentes")


# --- resumen del PR ---------------------------------------------------------


def seccion(md: str, titulo: str) -> str:
    return md.split(f"## {titulo}", 1)[1].split("\n## ", 1)[0]


def test_resumen_pr_lista_pendientes(raiz, correr):
    codigo, out, _ = correr(raiz, "procesar")
    md = leer(raiz, "docs/resumen-pr.md")
    assert md.rstrip().splitlines()[-1] == "4 pendientes por investigar"
    assert "4 pendientes por investigar" in out
    for titulo in resumen.TITULOS:
        assert f"## {titulo}" in md, titulo
    nuevos = seccion(md, "Proyectos nuevos")
    assert "(12)" in nuevos and "Alfa BESS" in nuevos
    grandes = seccion(md, "Proyectos grandes sin proveedor")  # ≥ 100 MWh sin batería confirmada
    assert "(2)" in grandes and "Epsilon Almacenamiento" in grandes
    assert "Iota BESS Aprobado" in grandes and "Mu Solar" not in grandes
    assert grandes.index("Epsilon") < grandes.index("Iota")  # En Construcción antes que Aprobado
    sin_asociar = seccion(md, "Filas de BYD sin asociar")
    assert "Proyecto Inexistente" in sin_asociar and "sin_coincidencia" in sin_asociar
    disc = seccion(md, "Discrepancias entre fuentes")
    assert "P0006" in disc and "https://ejemplo.cl/gamma" in disc
    assert "BYD" in disc and "Sungrow" in disc and "interno" in disc


def test_resumen_pr_cambios_entre_meses(raiz, correr):
    correr(raiz, "procesar")
    main_estado = raiz.parent / "main_estado"
    shutil.copytree(raiz / "estado", main_estado)
    editar(raiz, CSV, '"Epsilon Almacenamiento","En Construcción"',
           '"Epsilon Almacenamiento","En Pruebas"')
    # Lambda cambia de nombre y pierde su Url SEIA: queda retirado + nuevo parecido
    lineas = leer(raiz, CSV).splitlines(keepends=True)
    i = next(n for n, ln in enumerate(lineas) if ln.startswith('"Lambda Solar"'))
    lineas[i] = lineas[i].replace('"Lambda Solar"', '"Lambda Solar II"').replace("9011", "")
    # Theta sale y entra Omega
    j = next(n for n, ln in enumerate(lineas) if ln.startswith('"Theta Hidro"'))
    lineas[j] = lineas[1].replace("Alfa BESS", "Omega BESS Nuevo").replace("9001", "9777") \
        .replace("Antofagasta", "Atacama").replace('"100","400"', '"10","40"')
    (raiz / CSV).write_text("".join(lineas), encoding="utf-8")
    assert correr(raiz, "procesar", "--base-diff", str(main_estado),
                  "--base-ids", str(main_estado), fecha="2026-12-20")[0] == 0
    md = leer(raiz, "docs/resumen-pr.md")
    assert "Omega BESS Nuevo" in seccion(md, "Proyectos nuevos")
    assert "Theta Hidro" in seccion(md, "Proyectos retirados")
    cambios = seccion(md, "Cambios de estado")
    assert "Epsilon Almacenamiento" in cambios and "En Construcción" in cambios \
        and "En Pruebas" in cambios and "→" in cambios
    renombres = seccion(md, "Posibles renombres por confirmar")
    assert "Lambda Solar" in renombres and "Lambda Solar II" in renombres and "P0009" in renombres
    # Epsilon (500 MWh) cambió de estado y Kappa venció el 2026-12-15
    por_id = {p["id"]: p for p in pendientes(raiz)}
    assert por_id["P0005"]["motivo"] == "cambio_estado"
    assert por_id["P0008"]["motivo"] == "sin_dato_vencido"


def test_proyecto_retirado_que_vuelve_se_lista_como_reactivado(raiz, correr):
    correr(raiz, "procesar")
    original = leer(raiz, CSV)
    lineas = original.splitlines(keepends=True)
    (raiz / CSV).write_text("".join(ln for ln in lineas if "Lambda Solar" not in ln),
                            encoding="utf-8")
    correr(raiz, "procesar")  # base = estado del mes anterior, en la misma raíz
    assert "Lambda Solar" in seccion(leer(raiz, "docs/resumen-pr.md"), "Proyectos retirados")
    main_estado = raiz.parent / "main_estado"
    shutil.copytree(raiz / "estado", main_estado)
    (raiz / CSV).write_text(original, encoding="utf-8")
    assert correr(raiz, "procesar", "--base-diff", str(main_estado),
                  "--base-ids", str(main_estado))[0] == 0
    md = leer(raiz, "docs/resumen-pr.md")
    assert "P0009" in seccion(md, "Proyectos reactivados")
    assert ids_por_nombre(raiz)["Lambda Solar"] == "P0009"


def test_fecha_inyectada_define_revisar_desde(raiz, correr):
    correr(raiz, "procesar", fecha="2026-11-30")
    assert "P0008" not in {i["id"] for i in pendientes(raiz)}  # revisar_desde 2026-12-15
    correr(raiz, "procesar", fecha="2026-12-14")
    assert "P0008" not in {i["id"] for i in pendientes(raiz)}
    correr(raiz, "procesar", fecha="2026-12-15")
    por_id = {i["id"]: i for i in pendientes(raiz)}
    assert por_id["P0008"]["motivo"] == "sin_dato_vencido"
    assert datos_html(raiz)["generado"] == "2026-12-15"
    assert (raiz / "historial" / "2026-12" / "dashboard.html").is_file()


def test_fecha_se_valida(capsys):
    with pytest.raises(SystemExit) as e:
        main(["validar", "--fecha", "30/11/2026"])
    assert e.value.code == 2
    assert "AAAA-MM-DD" in capsys.readouterr().err


def dato(n: int) -> Dato:
    return Dato(id_proyecto=f"P{n:04d}", campo="bateria", valor="CATL", fuente_url=f"https://x/{n}",
                tipo_fuente="oficial", fecha="2026-10-01", estado="confirmado",
                revisar_desde="", cita=f"cita {n}", fecha_fuente="")


def test_muestra_de_auditoria_es_determinista_y_de_10():
    datos = [dato(n) for n in range(1, 40)]
    a = resumen.muestra(datos, date(2026, 11, 30))
    assert a == resumen.muestra(datos, date(2026, 11, 30))
    assert len(a) == 10 and len({d.id_proyecto for d in a}) == 10
    assert a != resumen.muestra(datos, date(2026, 12, 31))
    corta = resumen.muestra(datos[:3], date(2026, 11, 30))
    assert sorted(d.id_proyecto for d in corta) == ["P0001", "P0002", "P0003"]


def test_muestra_excluye_sin_dato_e_internos():
    datos = [dato(1), dato(2)]
    datos[0] = Dato(**{**datos[0].__dict__, "estado": "sin_dato"})
    datos[1] = Dato(**{**datos[1].__dict__, "interno": True, "tipo_fuente": "interno"})
    assert resumen.muestra(datos + [dato(3)], date(2026, 11, 30)) == [dato(3)]


def test_resumen_muestra_cita_y_url(raiz, correr):
    correr(raiz, "procesar")
    muestra = seccion(leer(raiz, "docs/resumen-pr.md"), "Muestra para auditar")
    for texto in ("CATL suministra las baterías de Alfa BESS", "https://ejemplo.cl/alfa",
                  "oficial", "bateria", "Alfa BESS"):
        assert texto in muestra
    assert MARCADOR not in muestra  # solo filas públicas


TITULO_COPIAS = "Fuentes archivadas (revisar a mano)"


def copiar(raiz: Path, url: str, texto: str = "texto de la fuente") -> None:
    fuentes.guardar(raiz, url, texto, date(2026, 11, 30))


def test_resumen_pr_sin_copias_no_tiene_la_seccion_de_fuentes_archivadas(raiz, correr):
    correr(raiz, "procesar")
    assert TITULO_COPIAS not in leer(raiz, "docs/resumen-pr.md")


def test_resumen_pr_lista_las_filas_cuya_fuente_solo_existe_como_copia(raiz, correr):
    copiar(raiz, "https://ejemplo.cl/alfa")  # fila de P0001 en proveedores.csv
    copiar(raiz, "https://ejemplo.cl/no-es-de-ninguna-fila")
    correr(raiz, "procesar")
    md = leer(raiz, "docs/resumen-pr.md")
    cuerpo = seccion(md, TITULO_COPIAS)
    assert "https://ejemplo.cl/alfa" in cuerpo and "P0001 Alfa BESS" in cuerpo
    assert "no-es-de-ninguna-fila" not in cuerpo and "ejemplo.cl/beta" not in cuerpo
    assert "1 fila(s) en 1 fuente(s)" in cuerpo
    assert md.index("## Avisos del boletín") < md.index(f"## {TITULO_COPIAS}") \
        < md.index("## Muestra para auditar")


def test_resumen_pr_lista_las_copias_alteradas_con_alerta(raiz, correr):
    copiar(raiz, "https://ejemplo.cl/alfa")
    ruta = fuentes.ruta_copia(raiz, "https://ejemplo.cl/alfa")
    ruta.write_text(ruta.read_text(encoding="utf-8") + "!", encoding="utf-8")
    codigo, out, err = correr(raiz, "procesar")  # procesar sigue: el aviso va en el PR
    assert codigo == 0, out + err
    cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), TITULO_COPIAS)
    assert "https://ejemplo.cl/alfa" in cuerpo and "P0001 Alfa BESS" in cuerpo
    assert "copia alterada: no verificable" in cuerpo and "sha256\\_texto" in cuerpo  # md() escapa el guion bajo


def test_validar_falla_con_una_copia_invalida(raiz, correr):
    copiar(raiz, "https://ejemplo.cl/alfa")
    assert correr(raiz, "validar")[0] == 0
    ruta = fuentes.ruta_copia(raiz, "https://ejemplo.cl/alfa")
    ruta.write_text(ruta.read_text(encoding="utf-8").replace("via: firecrawl", "via: otro"),
                    encoding="utf-8")
    codigo, out, err = correr(raiz, "validar")
    assert codigo == 1 and "datos/fuentes/" in out and "via debe ser firecrawl" in out
    assert "Traceback" not in out + err


def test_validar_falla_si_un_mes_tiene_mas_copias_que_el_tope(raiz, correr):
    editar(raiz, "config/pais.json", '"dias_revision": 90',
           '"dias_revision": 90,\n  "tope_copias_mes": 2')
    for n in range(2):
        fuentes.guardar(raiz, f"https://ejemplo.cl/c{n}", "texto", date(2026, 11, 3))
    assert correr(raiz, "validar")[0] == 0
    fuentes.guardar(raiz, "https://ejemplo.cl/c2", "texto", date(2026, 11, 20))
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "3 copias" in out and "tope_copias_mes (2)" in out


def test_render_agrega_la_seccion_cuando_aparece_una_copia(raiz, correr, tmp_path):
    correr(raiz, "procesar")
    assert TITULO_COPIAS not in leer(raiz, "docs/resumen-pr.md")
    copiar(raiz, "https://ejemplo.cl/beta")
    vacio = tmp_path / "estado_de_main"
    vacio.mkdir()
    codigo, out, _ = correr(raiz, "render", "--base-diff", str(vacio))
    assert codigo == 0 and "Sin cambios" not in out
    assert "P0002 Beta" in seccion(leer(raiz, "docs/resumen-pr.md"), TITULO_COPIAS)
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


def test_plantilla_documenta_las_secciones_del_resumen():
    texto = (REPO / "docs" / "PR-plantilla.md").read_text(encoding="utf-8")
    for titulo in resumen.TITULOS:
        assert f"## {titulo}" in texto, titulo
    assert f"## {TITULO_COPIAS}" in texto  # sección condicional: solo si hay copias
    assert "N pendientes por investigar" in texto
    assert "alerta-dashboard" in texto and "## Errores" in texto and "## Qué hacer" in texto


# --- render -----------------------------------------------------------------


def test_render_reconstruye_solo_lo_derivado_si_cambia_el_hash(raiz, correr, tmp_path):
    correr(raiz, "procesar")
    antes = foto(raiz)
    editar(raiz, "datos/proveedores.csv", "Acciona", "Sacyr")
    vacio = tmp_path / "estado_de_main"  # como main antes de la primera corrida
    vacio.mkdir()
    codigo, out, _ = correr(raiz, "render", "--base-diff", str(vacio))
    assert codigo == 0 and "Sin cambios" not in out
    despues = foto(raiz)
    cambiados = {r for r in despues if despues[r] != antes.get(r)}
    # la muestra de auditoría del resumen incluye la fila EPC editada; los ids y el CSV no cambian
    assert cambiados == {"datos/proveedores.csv", "dashboard.html", "dashboard_sin_interno.html",
                         "estado/entradas.sha256", "historial/2026-11/dashboard.html",
                         "historial/2026-11/dashboard_sin_interno.html", "docs/resumen-pr.md"}
    assert "Sacyr" in despues["dashboard.html"].decode()
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"
    assert correr(raiz, "render")[1].strip().endswith("Sin cambios")


def test_render_reconstruye_si_falta_un_html(raiz, correr):
    correr(raiz, "procesar")
    (raiz / "dashboard_sin_interno.html").unlink()
    assert correr(raiz, "render")[0] == 0
    assert (raiz / "dashboard_sin_interno.html").is_file()


def test_render_sin_estado_pide_procesar(raiz, correr):
    codigo, out, err = correr(raiz, "render")
    assert codigo == 1 and "procesar" in out and "Traceback" not in out + err
    assert not (raiz / "dashboard.html").exists()


def test_render_exige_que_el_csv_no_haya_cambiado_desde_el_estado(raiz, correr):
    correr(raiz, "procesar")
    editar(raiz, CSV, '"Lambda Solar"', '"Lambda Solar Dos"')
    editar(raiz, CSV, "9011", "9999")
    antes = foto(raiz)
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 1 and "procesar" in out
    assert foto(raiz) == antes


def agregar_fila(raiz: Path, fila: str) -> None:
    ruta = raiz / "datos" / "proveedores.csv"
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto + fila + "\n", encoding="utf-8")


def test_render_refresca_pendientes_y_resumen_tras_investigar(raiz, correr):
    correr(raiz, "procesar")
    assert "P0005" in {p["id"] for p in pendientes(raiz)}
    assert "P0005 Epsilon Almacenamiento" in leer(raiz, "docs/resumen-pr.md").split(
        "## Proyectos grandes sin proveedor")[1].split("## Avisos")[0]
    antes_estado = leer(raiz, "estado/proyectos.csv")
    # Claude confirma P0005 y aporta una segunda fuente que contradice a la de Alfa
    agregar_fila(raiz, "P0005,bateria,Huawei,https://ejemplo.cl/eps,oficial,2026-12-01,confirmado,,"
                       "Huawei suministra las baterías de Epsilon Almacenamiento,2026-11-20")
    agregar_fila(raiz, "P0001,bateria,Sungrow,https://ejemplo.cl/alfa2,prensa,2026-12-01,"
                       "confirmado,,Sungrow reemplaza a CATL en Alfa BESS,2026-11-21")
    codigo, out, err = correr(raiz, "render")
    assert codigo == 0, out + err
    assert "P0005" not in {p["id"] for p in pendientes(raiz)}
    md = leer(raiz, "docs/resumen-pr.md")
    assert "P0005 Epsilon Almacenamiento" not in md.split(
        "## Proyectos grandes sin proveedor")[1].split("## Avisos")[0]
    muestra = md.split("## Muestra para auditar")[1]
    assert "Huawei" in muestra and "Epsilon Almacenamiento" in muestra
    discrepancias = md.split("## Discrepancias entre fuentes")[1].split("## Proyectos grandes")[0]
    assert "P0001 Alfa BESS" in discrepancias and "Sungrow" in discrepancias
    assert md.rstrip().endswith(f"{len(pendientes(raiz))} pendientes por investigar")
    assert leer(raiz, "estado/proyectos.csv") == antes_estado  # los ids no cambian
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


def test_render_con_base_diff_de_main_conserva_los_motivos_de_procesar(raiz, correr, tmp_path):
    correr(raiz, "procesar")
    main_estado = tmp_path / "main_estado"  # main nunca vio estos proyectos
    main_estado.mkdir()
    agregar_fila(raiz, "P0005,bateria,Huawei,https://ejemplo.cl/eps,oficial,2026-12-01,confirmado,,"
                       "Huawei suministra las baterías de Epsilon Almacenamiento,2026-11-20")
    codigo, out, err = correr(raiz, "render", "--base-diff", str(main_estado),
                              "--base-ids", str(raiz / "estado"))
    assert codigo == 0, out + err
    assert {p["id"]: p["motivo"] for p in pendientes(raiz)} == {
        "P0007": "nuevo", "P0010": "nuevo", "P0012": "nuevo"}


def test_render_sin_cambios_de_entradas_no_toca_nada(raiz, correr):
    correr(raiz, "procesar")
    antes = foto(raiz)
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and out.strip().endswith("Sin cambios")
    assert foto(raiz) == antes


def test_render_reconstruye_si_falta_pendientes_o_resumen(raiz, correr):
    correr(raiz, "procesar")
    (raiz / "pendientes.json").unlink()
    assert correr(raiz, "render")[0] == 0 and (raiz / "pendientes.json").is_file()
    (raiz / "docs" / "resumen-pr.md").unlink()
    assert correr(raiz, "render")[0] == 0 and (raiz / "docs" / "resumen-pr.md").is_file()


def test_dato_interno_no_cubre_un_proyecto_en_pendientes(raiz, correr):
    """R45: un proyecto que BYD lista internamente sigue pendiente de investigación pública."""
    with open(raiz / "datos" / "byd_interno.csv", "a", encoding="utf-8") as f:
        f.write(f"Epsilon Almacenamiento,,proveedor_baterias,100,confirmado,{MARCADOR} Epsilon\n")
    codigo, out, err = correr(raiz, "procesar")
    assert codigo == 0, out + err
    assert "P0005" in {p["id"] for p in pendientes(raiz)}
    assert MARCADOR not in leer(raiz, "pendientes.json")
    assert datos_html(raiz)["proyectos"][4]["bateria"]["interno"] is True  # el HTML interno sí


def test_pendientes_y_html_publico_identicos_con_y_sin_filas_internas(raiz, correr, tmp_path):
    otra = tmp_path / "sin_interno"
    shutil.copytree(FIXTURE, otra)
    (otra / "datos" / "byd_interno.csv").write_text(
        "proyecto,titular,rol,MWh_BYD,estado,nota\n", encoding="utf-8")
    with open(raiz / "datos" / "byd_interno.csv", "a", encoding="utf-8") as f:
        f.write("Epsilon Almacenamiento,,proveedor_baterias,100,confirmado,n\n"
                "Iota BESS Aprobado,,epc,,confirmado,n\n")
    assert correr(raiz, "procesar")[0] == 0 and correr(otra, "procesar")[0] == 0
    assert leer(raiz, "pendientes.json") == leer(otra, "pendientes.json")
    assert leer(raiz, "dashboard_sin_interno.html") == leer(otra, "dashboard_sin_interno.html")
    assert leer(raiz, "dashboard.html") != leer(otra, "dashboard.html")


def test_resumen_avisa_estados_desconocidos_con_su_conteo(raiz, correr):
    editar(raiz, CSV, '"Alfa BESS","En Operación"', '"Alfa BESS","Cerrado"')
    editar(raiz, CSV, '"Beta BESS","En Operación"', '"Beta BESS","Cerrado"')
    codigo, out, err = correr(raiz, "procesar")
    assert codigo == 0, out + err
    md = leer(raiz, "docs/resumen-pr.md")
    seccion = md.split("## Avisos de los datos")[1].split("## Avisos del boletín")[0]
    assert "(1)" in md.split("## Avisos de los datos")[1].splitlines()[0]
    assert "Estado desconocido «Cerrado» en 2 proyecto(s)" in seccion and "estados" in seccion


def test_resumen_lista_los_ids_de_proveedores_que_no_existen_en_el_mapa(raiz, correr):
    agregar_fila(raiz, "P0099,bateria,Huawei,https://ejemplo.cl/x,oficial,2026-12-01,confirmado,,"
                       "Huawei suministra las baterías,2026-11-20")
    agregar_fila(raiz, "P0099,epc,Acciona,https://ejemplo.cl/y,oficial,2026-12-01,confirmado,,"
                       "Acciona construirá el proyecto,2026-11-20")
    assert correr(raiz, "procesar")[0] == 0
    md = leer(raiz, "docs/resumen-pr.md")
    seccion = md.split("## Avisos de los datos")[1].split("## Avisos del boletín")[0]
    assert "2 fila(s) con id_proyecto `P0099`" in seccion and "no existe en el mapa" in seccion


def test_resumen_sin_problemas_de_datos_no_trae_avisos(raiz, correr):
    correr(raiz, "procesar")
    assert "## Avisos de los datos (0)\n\n_Ninguno._" in leer(raiz, "docs/resumen-pr.md")


def test_render_y_solo_si_cambio_reconstruyen_tras_cambiar_la_config_o_la_plantilla(
        raiz, correr, monkeypatch):
    shutil.copytree(PLANTILLA, raiz / "plantilla", ignore=shutil.ignore_patterns("tests"))
    monkeypatch.setenv("ACERA_PLANTILLA", str(raiz / "plantilla"))
    assert correr(raiz, "procesar")[0] == 0
    assert correr(raiz, "render")[1].strip().endswith("Sin cambios")
    editar(raiz, "config/pais.json", '"umbral_mwh": 100', '"umbral_mwh": 450')
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and "Sin cambios" not in out
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"
    with open(raiz / "plantilla" / "dashboard.css", "a", encoding="utf-8") as f:
        f.write("\n/* cambio */\n")
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and "Sin cambios" not in out and "/* cambio */" in leer(raiz, "dashboard.html")
    assert correr(raiz, "render")[1].strip().endswith("Sin cambios")
    with open(raiz / "plantilla" / "app.js", "a", encoding="utf-8") as f:
        f.write("\n// cambio\n")
    assert "Sin cambios" not in correr(raiz, "procesar", "--solo-si-cambio")[1]


# --- CSV real ---------------------------------------------------------------


def test_csv_real_humo(tmp_path, correr):
    raiz = tmp_path / "real"
    for carpeta in ("entrada", "datos", "config"):
        shutil.copytree(REPO / carpeta, raiz / carpeta)
    # Es "el primer mes" (sin `estado/`): las capacidades y correcciones citan ids de un estado previo.
    for nombre in ("capacidades_confirmadas.csv", "correcciones_mwh.csv"):
        ruta = raiz / "datos" / nombre
        ruta.write_text(ruta.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    codigo, out, err = correr(raiz, "procesar")
    assert codigo == 0, out + err
    datos = datos_html(raiz)
    assert len(datos["proyectos"]) == 1839
    sel = [p for p in datos["proyectos"]
           if p["estado"] in datos["estados_por_defecto"] and ((p["mwh"] or 0) > 0 or (p["mw_alm"] or 0) > 0)]
    assert round(sum(p["mw_alm"] or 0 for p in sel)) == 6769
    md = leer(raiz, "docs/resumen-pr.md")  # el primer mes todo es nuevo: cabe en un PR
    assert "## Proyectos nuevos (1839)" in md and "y 1639 más" in md and len(md) < 65000
    assert hashlib.sha256((raiz / CSV).read_bytes()).hexdigest() == hashlib.sha256(
        (raiz / "historial" / "2026-11" / "Mapa de Proyectos ACERA.csv").read_bytes()).hexdigest()


# --- publicación: el hash guardado es la marca de que la corrida terminó ----


def con_obstaculo(raiz: Path, correr) -> tuple[int, str, str]:
    """`pendientes.json` es una carpeta: el movimiento final falla tras publicar casi todo."""
    (raiz / "pendientes.json").mkdir()
    return correr(raiz, "procesar")


def test_falla_al_publicar_alerta_y_deja_sin_marca(raiz, correr):
    codigo, out, err = con_obstaculo(raiz, correr)
    assert codigo == 1
    assert "Falló la publicación de resultados" in out and "Vuelve a ejecutar `procesar`" in out
    assert "Traceback" not in out + err and 0 < len(err.strip().splitlines()) <= 2
    assert not (raiz / "estado" / "entradas.sha256").exists()
    assert sin_temporales(raiz)


def test_procesar_solo_si_cambio_tras_publicacion_interrumpida_reconstruye(raiz, correr):
    con_obstaculo(raiz, correr)
    (raiz / "pendientes.json").rmdir()
    codigo, out, _ = correr(raiz, "procesar", "--solo-si-cambio")
    assert codigo == 0 and "Sin cambios" not in out
    assert (raiz / "pendientes.json").is_file()
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


def test_render_tras_publicacion_interrumpida_reconstruye_y_no_da_la_corrida_por_completa(
        raiz, correr):
    con_obstaculo(raiz, correr)
    (raiz / "pendientes.json").rmdir()
    (raiz / "dashboard.html").unlink()
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and "Sin cambios" not in out
    assert (raiz / "dashboard.html").is_file()
    # sin la marca (publicación interrumpida) `procesar --solo-si-cambio` sigue sabiendo que falta
    assert (raiz / "pendientes.json").is_file()
    assert not (raiz / "estado" / "entradas.sha256").exists()
    codigo, out, _ = correr(raiz, "procesar", "--solo-si-cambio")
    assert codigo == 0 and "Sin cambios" not in out and (raiz / "pendientes.json").is_file()


def test_publicacion_normal_termina_con_la_marca_y_la_mueve_al_final(raiz, correr, monkeypatch):
    correr(raiz, "procesar")
    editar(raiz, "datos/proveedores.csv", "Acciona", "Sacyr")
    movidos = []
    original = Path.replace

    def espia(self, destino):
        movidos.append((Path(destino).relative_to(raiz).as_posix(),
                        (raiz / "estado" / "entradas.sha256").exists()))
        return original(self, destino)

    monkeypatch.setattr(Path, "replace", espia)
    assert correr(raiz, "procesar")[0] == 0
    nombres = [n for n, _ in movidos]
    assert nombres[-1] == "estado/entradas.sha256" and len(nombres) > 1
    assert all(existia is False for _, existia in movidos)  # la marca vieja se borró primero
    assert leer(raiz, "estado/entradas.sha256") == hash_entradas(raiz) + "\n"


# --- render y historial -----------------------------------------------------


def test_render_actualiza_el_historial_del_csv_no_el_de_la_fecha(raiz, correr):
    correr(raiz, "procesar", fecha="2026-11-30")
    editar(raiz, "datos/proveedores.csv", "Acciona", "Sacyr")
    assert correr(raiz, "render", fecha="2026-12-01")[0] == 0
    assert "Sacyr" in leer(raiz, "historial/2026-11/dashboard.html")
    assert "Sacyr" in leer(raiz, "historial/2026-11/dashboard_sin_interno.html")
    assert not (raiz / "historial" / "2026-12").exists()


def test_render_sin_historial_con_el_mismo_csv_no_toca_historial(raiz, correr):
    correr(raiz, "procesar", fecha="2026-11-30")
    antes = (raiz / "historial/2026-11/dashboard.html").read_bytes()
    editar(raiz, CSV, '"80"', '"85"')  # otro CSV, mismos proyectos
    editar(raiz, "datos/proveedores.csv", "Acciona", "Sacyr")
    codigo, out, err = correr(raiz, "render", fecha="2026-12-01")
    assert codigo == 0, out + err
    assert '"mw": 85.0' in leer(raiz, "dashboard.html") and "Sacyr" in leer(raiz, "dashboard.html")
    assert (raiz / "historial/2026-11/dashboard.html").read_bytes() == antes
    assert not (raiz / "historial" / "2026-12").exists()


# --- correcciones de capacidad ------------------------------------------------------------------

URL_PRENSA = "https://prensa.example/epsilon-500-mwh"
CITA_EPSILON = "El sistema Epsilon Almacenamiento de Titular Epsilon tendrá 500 MWh de capacidad"
ERROR_DE_UNIDAD = ('"","100","500"', '"","100","0,5"')  # Epsilon: 0,005 h en el mapa


def con_error_de_unidad(raiz: Path) -> None:
    editar(raiz, CSV, *ERROR_DE_UNIDAD)


def registrar_correccion(raiz: Path, id_: str = "P0005", **cambios) -> capacidades.Correccion:
    c = capacidades.Correccion(
        id_proyecto=id_, mwh_mapa=0.5, mwh_corregido=500.0, factor=1000.0, duracion_antes=0.005,
        duracion_despues=5.0, fuente_url=URL_PRENSA, tipo_fuente="prensa", cita=CITA_EPSILON,
        fecha=FECHA, fecha_fuente="2026-11-20")
    c = replace(c, **cambios)
    capacidades.guardar(raiz, c)
    return c


def sha(raiz: Path, rel: str) -> str:
    return hashlib.sha256((raiz / rel).read_bytes()).hexdigest()


def preparar_correccion(raiz, correr) -> str:
    """Primer mes con el error de unidad y la corrección ya registrada; devuelve el id de Epsilon."""
    con_error_de_unidad(raiz)
    assert correr(raiz, "procesar")[0] == 0
    id_ = ids_por_nombre(raiz)["Epsilon Almacenamiento"]
    registrar_correccion(raiz, id_)
    return id_


def mwh_en_html(raiz: Path, nombre: str, html: str = "dashboard.html") -> float:
    return next(p["mwh"] for p in datos_html(raiz, html)["proyectos"] if p["nombre"] == nombre)


def test_no_se_edita_el_csv_del_mapa(raiz, correr):
    antes = sha(raiz, CSV)
    id_ = preparar_correccion(raiz, correr)
    con_error = sha(raiz, CSV)
    assert correr(raiz, "procesar")[0] == 0
    assert sha(raiz, CSV) == con_error != antes
    assert mwh_en_html(raiz, "Epsilon Almacenamiento") == 500.0
    assert "0,5" in leer(raiz, CSV) and id_ == "P0005"
    assert sha(raiz, "historial/2026-11/" + "Mapa de Proyectos ACERA.csv") == con_error


def test_resumen_json_usa_totales_crudos(raiz, correr):
    id_ = preparar_correccion(raiz, correr)
    crudo = leer(raiz, "estado/resumen.json")
    assert correr(raiz, "procesar")[0] == 0
    assert leer(raiz, "estado/resumen.json") == crudo  # con la corrección aplicada
    totales = json.loads(crudo)
    assert totales["mwh_alm"] == pytest.approx(1120.5)  # 400+200+80+0,5+240+160+40: crudos
    assert totales["mwh_alm"] == resumen_crudo(raiz)
    assert "P0005" in leer(raiz, "estado/proyectos.csv")
    assert "Capacidad de almacenamiento: 1.620,0 MWh" in leer(raiz, "docs/resumen-pr.md")
    assert id_ in leer(raiz, "estado/proyectos.csv")


def resumen_crudo(raiz: Path) -> float:
    filas = leer_csv(raiz / CSV)
    return sum(f.mwh or 0 for f in filas if f.tiene_almacenamiento)


def test_procesar_no_falla_por_totales_al_corregir(raiz, correr):
    preparar_correccion(raiz, correr)
    for _ in range(3):  # el total corregido (+44 %) nunca se compara contra el crudo del mes anterior
        codigo, out, _ = correr(raiz, "procesar")
        assert codigo == 0 and "Total de" not in out
    assert mwh_en_html(raiz, "Epsilon Almacenamiento") == 500.0
    assert ids_por_nombre(raiz)["Epsilon Almacenamiento"] == "P0005"


def test_estado_proyectos_queda_crudo(raiz, correr):
    preparar_correccion(raiz, correr)
    correr(raiz, "procesar")
    with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
        filas = {r["nombre"]: r for r in csv.DictReader(f)}
    assert float(filas["Epsilon Almacenamiento"]["mwh"]) == 0.5  # lo que dice el mapa
    assert float(filas["Alfa BESS"]["mwh"]) == 400.0


def test_pendientes_usa_mwh_corregido(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    assert "Epsilon Almacenamiento" not in [p["nombre"] for p in pendientes(raiz)
                                           if p["motivo"] == "sin_proveedor_grande"]
    registrar_correccion(raiz, "P0005")
    correr(raiz, "procesar")  # segundo mes: ya no es "nuevo"
    p = next(p for p in pendientes(raiz) if p["id"] == "P0005")
    assert p["mwh"] == 500.0 and p["motivo"] == "sin_proveedor_grande"
    assert [x["id"] for x in pendientes(raiz)][0] == "P0005"  # En Construcción, el mayor


def test_resumen_pr_lista_correcciones_y_sospechas(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    md = leer(raiz, "docs/resumen-pr.md")
    assert "## Capacidades corregidas" not in md
    sospechas = seccion(md, "Sospechas sin confirmar")
    assert "(1)" in sospechas and "P0005 Epsilon Almacenamiento" in sospechas
    assert "0,5 MWh" in sospechas and "0,005 h" in sospechas
    registrar_correccion(raiz, "P0005")
    correr(raiz, "procesar")
    md = leer(raiz, "docs/resumen-pr.md")
    assert "## Sospechas sin confirmar" not in md  # ya tiene corrección
    corregidas = seccion(md, "Capacidades corregidas (revisar)")
    assert "(1)" in corregidas and "P0005 Epsilon Almacenamiento" in corregidas
    for texto in ("0,5 MWh", "500 MWh", "×1000", URL_PRENSA, "prensa", CITA_EPSILON):
        assert texto in corregidas, texto
    assert md.index("## Proyectos grandes sin proveedor") < md.index("## Capacidades corregidas") \
        < md.index("## Avisos de los datos")


def test_resumen_pr_correccion_obsoleta_dice_que_ya_no_hace_falta(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    registrar_correccion(raiz, "P0005")
    editar(raiz, CSV, *ERROR_DE_UNIDAD[::-1])  # ACERA arregló el mapa: vuelve a 500
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.5')  # el salto es real
    assert correr(raiz, "procesar")[0] == 0
    corregidas = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades corregidas (revisar)")
    assert "P0005" in corregidas and "ya corregido en el mapa" in corregidas
    assert mwh_en_html(raiz, "Epsilon Almacenamiento") == 500.0  # no se multiplica otra vez


def test_resumen_pr_correccion_con_el_mapa_cambiado_dice_el_mapa_cambio(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    registrar_correccion(raiz, "P0005")
    editar(raiz, CSV, *ERROR_DE_UNIDAD[::-1])
    editar(raiz, CSV, '"","100","500"', '"","100","450"')  # ACERA puso otro valor
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.5')
    assert correr(raiz, "procesar")[0] == 0
    corregidas = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades corregidas (revisar)")
    assert "el mapa cambió" in corregidas and "450 MWh" in corregidas
    assert "ya corregido" not in corregidas and mwh_en_html(raiz, "Epsilon Almacenamiento") == 450.0


def test_correccion_de_proyecto_retirado_avisa_en_el_pr(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    registrar_correccion(raiz, "P0005")
    texto = leer(raiz, CSV)
    linea = next(ln for ln in texto.splitlines(keepends=True) if "Epsilon Almacenamiento" in ln)
    (raiz / CSV).write_text(texto.replace(linea, ""), encoding="utf-8")
    assert correr(raiz, "procesar")[0] == 0
    avisos = seccion(leer(raiz, "docs/resumen-pr.md"), "Avisos de los datos")
    assert "P0005" in avisos and "retirado" in avisos


def test_correccion_invalida_aborta_procesar_sin_escribir(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    registrar_correccion(raiz, "P0005", factor=100.0, mwh_corregido=50.0, duracion_despues=0.5,
                         cita="Epsilon Almacenamiento tendrá 50 MWh de capacidad")
    antes = foto(raiz)
    codigo, out, _ = correr(raiz, "procesar")
    assert codigo == 1 and "factor" in out and "P0005" in out
    assert foto(raiz) == antes


def test_errores_correcciones_factor_invalido_hace_fallar_validar(raiz, correr):
    preparar_correccion(raiz, correr)
    assert correr(raiz, "validar")[0] == 0
    editar(raiz, "datos/correcciones_mwh.csv", ",1000,", ",100,")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "correcciones_mwh.csv" in out and "factor" in out and "P0005" in out


def test_render_aplica_la_correccion_y_deja_el_estado_crudo(raiz, correr):
    con_error_de_unidad(raiz)
    correr(raiz, "procesar")
    registrar_correccion(raiz, "P0005")
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 0 and "Sin cambios" not in out
    assert mwh_en_html(raiz, "Epsilon Almacenamiento") == 500.0
    assert mwh_en_html(raiz, "Epsilon Almacenamiento", "dashboard_sin_interno.html") == 500.0
    assert mwh_en_html(raiz, "Epsilon Almacenamiento", "historial/2026-11/dashboard.html") == 500.0
    assert "Capacidades corregidas" in leer(raiz, "docs/resumen-pr.md")
    assert next(p for p in pendientes(raiz) if p["id"] == "P0005")["mwh"] == 500.0
    with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
        assert next(float(r["mwh"]) for r in csv.DictReader(f) if r["id"] == "P0005") == 0.5
    assert json.loads(leer(raiz, "estado/resumen.json"))["mwh_alm"] == pytest.approx(1120.5)
    assert correr(raiz, "render")[1].strip().endswith("Sin cambios")


# --- corregir-capacidad ------------------------------------------------------------------------

URL_REPORTE = ("https://energia.gob.cl/sites/default/files/documentos/"
               "reporte_de_proyectos_-_octubre_2026.pdf")


def con_registro(raiz: Path, mwh: float = 500.0) -> None:
    """Registro del Ministerio de octubre con Epsilon, y el estado ya procesado."""
    from acera import registro
    con_error_de_unidad(raiz)
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.15, '
           f'"plantilla_url_reporte": "{URL_REPORTE.replace("octubre_2026", "{mes_nombre}_{anio}")}"')
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="Epsilon Almacenamiento", nombre_anterior="", grupo="Titular Epsilon",
        region="Tarapacá", comuna="Pozo Almonte", mw=100.0, mwh=mwh, estado="construccion",
        fecha_prevista="2027-03")])


def corregir(raiz: Path, capsys, *args: str):
    capsys.readouterr()
    codigo = main(["corregir-capacidad", "--raiz", str(raiz), *args])
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def test_cli_corregir_capacidad_registra_con_registro_ministerio(raiz, capsys):
    con_registro(raiz)
    assert main(["cruzar-nombres", "--nombre", "Epsilon Almacenamiento", "--raiz", str(raiz)]) == 0
    assert "fuerte" in capsys.readouterr().out
    codigo, out, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                                "--fuente-url", URL_REPORTE)
    assert codigo == 0, err
    assert "P0005" in out and "500" in out and URL_REPORTE in out
    [c] = capacidades.cargar(raiz)
    assert (c.id_proyecto, c.mwh_mapa, c.mwh_corregido, c.factor) == ("P0005", 0.5, 500.0, 1000.0)
    assert c.tipo_fuente == "oficial" and c.fuente_url == URL_REPORTE and c.fecha == date.today().isoformat()
    assert c.cita.startswith("Epsilon Almacenamiento | Titular Epsilon | Tarapacá") \
        and c.cita.endswith("500 MWh")
    assert c.duracion_antes == pytest.approx(0.005) and c.duracion_despues == pytest.approx(5.0)
    assert capacidades.errores(raiz) == []
    # otra vez para el mismo id: se rechaza, no se duplica
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500", "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "ya tiene una corrección" in err
    assert len(capacidades.cargar(raiz)) == 1


def test_cli_corregir_capacidad_rechaza_sin_cruce_fuerte(raiz, capsys):
    con_registro(raiz)
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "cruce" in err and not (raiz / "datos" / "correcciones_mwh.csv").exists()
    # un cruce débil tampoco basta; débil DE VERDAD hoy: otro nombre, y solo coinciden la región,
    # la cifra con error de unidad y una palabra del grupo ("Epsilon" en "Titular Epsilon")
    from acera import registro
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="Epsilon Solar Norte", nombre_anterior="", grupo="Epsilon Energy",
        region="Tarapacá", comuna="Pozo Almonte", mw=100.0, mwh=500.0, estado="construccion",
        fecha_prevista="2027-03")])
    assert main(["cruzar-nombres", "--nombre", "Epsilon", "--raiz", str(raiz)]) == 0
    assert "debil" in capsys.readouterr().out
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "débil" in err and not (raiz / "datos" / "correcciones_mwh.csv").exists()
    # R13: editar la fuerza a mano en cruces.csv no lo convierte en fuerte
    ruta = raiz / "datos" / "cruces.csv"
    assert ",debil," in ruta.read_text(encoding="utf-8")
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(",debil,", ",fuerte,"), encoding="utf-8")
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "débil" in err and not (raiz / "datos" / "correcciones_mwh.csv").exists()


def test_cli_corregir_capacidad_rechaza_mwh_distinto_del_registro(raiz, capsys):
    con_registro(raiz, mwh=700.0)
    assert main(["cruzar-nombres", "--nombre", "Epsilon Almacenamiento", "--raiz", str(raiz)]) == 0
    capsys.readouterr()
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "registro" in err and "700" in err


def test_cli_corregir_capacidad_compara_el_registro_con_tolerancia_cifras(raiz, capsys):
    con_registro(raiz, mwh=700.0)
    assert main(["cruzar-nombres", "--nombre", "Epsilon Almacenamiento", "--raiz", str(raiz)]) == 0
    capsys.readouterr()
    args = ("--id", "P0005", "--mwh", "500", "--fuente-url", URL_REPORTE)
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.5')
    assert corregir(raiz, capsys, *args)[0] == 1  # la tolerancia de totales no cuenta
    editar(raiz, "config/pais.json", '"tolerancia": 0.5', '"tolerancia": 0.15, "tolerancia_cifras": 0.5')
    codigo, _, err = corregir(raiz, capsys, *args)
    assert codigo == 0, err


def test_cli_corregir_capacidad_con_cruces_csv_dañado_no_da_traceback(raiz, capsys):
    con_registro(raiz)
    assert main(["cruzar-nombres", "--nombre", "Epsilon Almacenamiento", "--raiz", str(raiz)]) == 0
    capsys.readouterr()
    editar(raiz, "datos/cruces.csv", ",2026-10,", ",2026-13,")
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_REPORTE)
    assert codigo == 2 and "mes_registro" in err and "Traceback" not in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()
    capsys.readouterr()
    codigo = main(["validar", "--raiz", str(raiz), "--fecha", FECHA])
    assert codigo == 1 and "mes_registro" in capsys.readouterr().out


def test_cli_corregir_capacidad_oficial_de_un_mes_que_no_esta_en_el_registro_se_rechaza(raiz, capsys):
    """Hallazgo: con el mes de septiembre fuera del registro la CLI tomaba la ruta de factor libre
    y guardaba una cita inventada como `oficial`."""
    con_registro(raiz)  # registro local: solo octubre
    (raiz / "datos" / "capacidades_confirmadas.csv").write_text(
        "id_proyecto,mw,mwh,confirmado_por,fecha,nota\n"
        "P0005,100,400,la persona dueña,2026-12-02,confirmado en el chat\n", encoding="utf-8")
    codigo, _, err = corregir(
        raiz, capsys, "--id", "P0005", "--mwh", "400", "--fuente-url",
        URL_REPORTE.replace("octubre", "septiembre"), "--tipo-fuente", "oficial",
        "--cita", "Epsilon Almacenamiento 100 MW / 400 MWh", "--fecha-fuente", "2026-11-01")
    assert codigo == 1 and "2026-09" in err and "registro_ministerio.csv" in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()


def test_cli_corregir_capacidad_con_prensa(raiz, capsys):
    con_registro(raiz)
    args = ("--id", "P0005", "--fuente-url", URL_PRENSA, "--tipo-fuente", "prensa",
            "--cita", CITA_EPSILON, "--fecha-fuente", "2026-11-20")
    codigo, out, err = corregir(raiz, capsys, *args, "--mwh", "500")
    assert codigo == 0, err
    [c] = capacidades.cargar(raiz)
    assert c.tipo_fuente == "prensa" and c.cita == CITA_EPSILON and c.fecha_fuente == "2026-11-20"


def test_cli_corregir_capacidad_rechaza_factor_100_y_cita_con_otra_cifra(raiz, capsys):
    con_registro(raiz)
    base = ("--id", "P0005", "--fuente-url", URL_PRENSA, "--tipo-fuente", "prensa",
            "--fecha-fuente", "2026-11-20")
    codigo, _, err = corregir(raiz, capsys, *base, "--mwh", "50",
                              "--cita", "Epsilon Almacenamiento tendrá 50 MWh de capacidad")
    assert codigo == 1 and "factor" in err
    codigo, _, err = corregir(raiz, capsys, *base, "--mwh", "500",
                              "--cita", "Epsilon Almacenamiento tendrá 5.000 MWh de capacidad")
    assert codigo == 1 and "cita" in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()


def test_cli_corregir_capacidad_pide_lo_que_falta(raiz, capsys):
    con_registro(raiz)
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_PRENSA)
    assert codigo == 2 and "--cita" in err
    codigo, _, err = corregir(raiz, capsys, "--id", "P9999", "--mwh", "500",
                              "--fuente-url", URL_PRENSA)
    assert codigo == 1 and "P9999" in err
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500", "--fuente-url", URL_PRENSA,
                              "--tipo-fuente", "prensa", "--cita", CITA_EPSILON)
    assert codigo == 2 and "--fecha-fuente" in err


def con_copihue(raiz: Path, mw: str = "20", mwh: str = "100", mwh_registro: float = 80.0) -> str:
    """Epsilon hace de BESS Copihue Nuevo: el mapa trae `mw` y `mwh`; el registro del
    Ministerio de octubre (Antuko Energy, Antofagasta) dice `mwh_registro`. Estado ya procesado;
    devuelve el id del proyecto."""
    from acera import registro
    ruta = raiz / CSV
    texto = ruta.read_text(encoding="utf-8")
    linea = next(ln for ln in texto.splitlines(keepends=True)
                 if ln.startswith('"Epsilon Almacenamiento"'))
    ruta.write_text(texto.replace(linea, linea.replace('"Epsilon Almacenamiento"', '"BESS Copihue Nuevo"')
                                  .replace('"Tarapacá"', '"Antofagasta"')
                                  .replace('"","100","500"', f'"","{mw}","{mwh}"')), encoding="utf-8")
    proveedores = raiz / "datos" / "proveedores.csv"  # los ids se reparten por nombre: sin filas ajenas
    proveedores.write_text(proveedores.read_text(encoding="utf-8").splitlines()[0] + "\n",
                           encoding="utf-8")
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.15, '
           f'"plantilla_url_reporte": "{URL_REPORTE.replace("octubre_2026", "{mes_nombre}_{anio}")}"')
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="Sistema de Almacenamiento BESS Copihue Nuevo", nombre_anterior="",
        grupo="Antuko Energy", region="Antofagasta", comuna="Sierra Gorda", mw=None,
        mwh=mwh_registro, estado="construccion", fecha_prevista="2027-03")])
    return ids_por_nombre(raiz)["BESS Copihue Nuevo"]


def confirmar_copihue(raiz: Path, id_: str, mw: str, mwh: str) -> None:
    (raiz / "datos" / "capacidades_confirmadas.csv").write_text(
        "id_proyecto,mw,mwh,confirmado_por,fecha,nota\n"
        f"{id_},{mw},{mwh},la persona dueña,2026-12-02,confirmado en el chat\n", encoding="utf-8")


def test_cli_corregir_capacidad_copihue_de_punta_a_punta(raiz, capsys):
    id_ = con_copihue(raiz)
    editar(raiz, "config/pais.json", '"umbral_mwh": 100', '"umbral_mwh": 50')  # 80 MWh sigue en pendientes
    nombre = "Sistema de Almacenamiento BESS Copihue Nuevo"
    assert main(["cruzar-nombres", "--nombre", nombre, "--raiz", str(raiz)]) == 0
    assert "fuerte" in capsys.readouterr().out
    args = ("--id", id_, "--mwh", "80", "--fuente-url", URL_REPORTE)
    # sin la confirmación de la persona dueña, el factor 0,8 se rechaza
    codigo, _, err = corregir(raiz, capsys, *args)
    assert codigo == 1 and "factor distinto de 1000: falta confirmación de la persona dueña en " \
        "datos/capacidades_confirmadas.csv" in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()
    # confirmado otro MWh: tampoco
    confirmar_copihue(raiz, id_, "20", "90")
    assert corregir(raiz, capsys, *args)[0] == 1
    confirmar_copihue(raiz, id_, "20", "80")
    codigo, out, err = corregir(raiz, capsys, *args)
    assert codigo == 0, err
    [c] = capacidades.cargar(raiz)
    assert (c.id_proyecto, c.mwh_mapa, c.mwh_corregido, c.factor) == (id_, 100.0, 80.0, 0.8)
    assert c.tipo_fuente == "oficial" and c.fuente_url == URL_REPORTE
    assert c.cita.startswith(nombre) and c.cita.endswith("80 MWh")
    assert (c.duracion_antes, c.duracion_despues) == (5.0, 4.0)
    assert ",0.8," in leer(raiz, "datos/correcciones_mwh.csv")
    assert capacidades.errores(raiz) == []
    assert main(["validar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    antes = leer(raiz, CSV)
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    assert leer(raiz, CSV) == antes
    for html in ("dashboard.html", "dashboard_sin_interno.html"):
        assert mwh_en_html(raiz, "BESS Copihue Nuevo", html) == 80.0
    assert next(p for p in pendientes(raiz) if p["id"] == id_)["mwh"] == 80.0
    with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
        assert next(float(r["mwh"]) for r in csv.DictReader(f) if r["id"] == id_) == 100.0
    assert f"{id_} BESS Copihue Nuevo" in seccion(leer(raiz, "docs/resumen-pr.md"),
                                                 "Capacidades corregidas (revisar)")
    # sin la confirmación, la corrección ya guardada hace fallar validar y procesar
    (raiz / "datos" / "capacidades_confirmadas.csv").unlink()
    assert main(["validar", "--raiz", str(raiz), "--fecha", FECHA]) == 1
    assert "falta confirmación de la persona dueña" in capsys.readouterr().out


def test_cli_corregir_capacidad_factor_libre_exige_cruce_fuerte(raiz, capsys):
    id_ = con_copihue(raiz)
    confirmar_copihue(raiz, id_, "20", "80")
    codigo, _, err = corregir(raiz, capsys, "--id", id_, "--mwh", "80",
                              "--fuente-url", URL_REPORTE)  # sin `cruzar-nombres`
    assert codigo == 1 and "cruce" in err and not (raiz / "datos" / "correcciones_mwh.csv").exists()
    codigo, _, err = corregir(raiz, capsys, "--id", id_, "--mwh", "80", "--fuente-url", URL_PRENSA,
                              "--tipo-fuente", "prensa", "--fecha-fuente", "2026-11-20",
                              "--cita", "El BESS Copihue Nuevo tendrá 80 MWh de almacenamiento")
    assert codigo == 1 and "factor" in err and not (raiz / "datos" / "correcciones_mwh.csv").exists()


def test_cli_corregir_capacidad_factor_libre_con_oficial_y_url_que_no_es_del_reporte(raiz, capsys):
    """`--tipo-fuente oficial` es una etiqueta: sin la URL del reporte del Ministerio no vale."""
    id_ = con_copihue(raiz)
    confirmar_copihue(raiz, id_, "20", "80")
    for url in ("https://example.com/x", URL_PRENSA):
        codigo, _, err = corregir(
            raiz, capsys, "--id", id_, "--mwh", "80", "--fuente-url", url, "--tipo-fuente", "oficial",
            "--fecha-fuente", "2026-11-20",
            "--cita", "El BESS Copihue Nuevo tendrá 80 MWh de almacenamiento")
        assert codigo == 1 and "factor distinto de 1000: solo se acepta con la fuente oficial del " \
            "reporte del Ministerio" in err, err
        assert not (raiz / "datos" / "correcciones_mwh.csv").exists()
    assert main(["validar", "--raiz", str(raiz), "--fecha", FECHA]) == 0


@pytest.mark.parametrize("url", ["https://user:pw@prensa.example/x", "https://prensa.example/a b",
                                 "https://prensa.example/a\nb", "https://", "javascript:alert(1)",
                                 "ftp://prensa.example/x"])
def test_cli_corregir_capacidad_rechaza_la_fuente_url_que_validar_rechaza(raiz, capsys, url):
    con_registro(raiz)
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500", "--fuente-url", url,
                              "--tipo-fuente", "prensa", "--cita", CITA_EPSILON,
                              "--fecha-fuente", "2026-11-20")
    assert codigo == 2 and "http(s)" in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()


def test_cli_corregir_capacidad_acepta_el_esquema_en_mayusculas(raiz, capsys):
    con_registro(raiz)
    codigo, _, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "500",
                              "--fuente-url", URL_PRENSA.replace("https", "HTTPS"),
                              "--tipo-fuente", "prensa", "--cita", CITA_EPSILON,
                              "--fecha-fuente", "2026-11-20")
    assert codigo == 0, err
    assert capacidades.errores(raiz) == []


def test_cli_corregir_capacidad_con_confirmadas_danado_pide_arreglarlo(raiz, capsys):
    id_ = con_copihue(raiz)
    (raiz / "datos" / "capacidades_confirmadas.csv").write_text(f"id,mwh\n{id_},80\n", encoding="utf-8")
    codigo, _, err = corregir(raiz, capsys, "--id", id_, "--mwh", "80", "--fuente-url", URL_REPORTE)
    assert codigo == 2 and "capacidades_confirmadas.csv" in err


def test_las_salinas_confirmada_sin_correccion(raiz, correr, capsys):
    """Mapa 200 MW y 800 MWh, registro 400, la persona dueña confirma 800: el mapa es correcto."""
    id_ = con_copihue(raiz, mw="200", mwh="800", mwh_registro=400.0)
    confirmar_copihue(raiz, id_, "200", "800")
    assert correr(raiz, "procesar")[0] == 0
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()
    cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades distintas (mapa frente a registro)")
    assert "confirmado 800 MWh" in cuerpo and "el mapa es correcto" in cuerpo
    assert "falta corregir" not in cuerpo
    assert mwh_en_html(raiz, "BESS Copihue Nuevo") == 800.0
    # corregir a lo que dice el registro (400) no está confirmado: se rechaza
    assert main(["cruzar-nombres", "--nombre", "Sistema de Almacenamiento BESS Copihue Nuevo",
                 "--raiz", str(raiz)]) == 0
    codigo, _, err = corregir(raiz, capsys, "--id", id_, "--mwh", "400", "--fuente-url", URL_REPORTE)
    assert codigo == 1 and "no coincide con el MWh propuesto" in err and "falta confirmación" not in err
    assert not (raiz / "datos" / "correcciones_mwh.csv").exists()


# --- ids estables con el estado crudo ------------------------------------------------------------

def _dos_con_la_misma_clave(raiz: Path) -> None:
    """Dos filas con el mismo nombre, titular y región (Alfa): A (430 MW, 3,01 MWh con error de
    unidad) y B (430 MW, 3010 MWh)."""
    ruta = raiz / CSV
    texto = ruta.read_text(encoding="utf-8")
    lineas = texto.splitlines(keepends=True)
    alfa = next(ln for ln in lineas if ln.startswith('"Alfa BESS"'))
    a = alfa.replace('"","100","400"', '"","430","3,01"')
    b = alfa.replace('"","100","400"', '"","430","3010"').replace("id_expediente=9001", "id_expediente=")
    a = a.replace("id_expediente=9001", "id_expediente=")
    ruta.write_text(texto.replace(alfa, a + b), encoding="utf-8")


def test_dos_proyectos_con_la_misma_clave_mantienen_sus_ids_con_una_correccion(raiz, correr):
    _dos_con_la_misma_clave(raiz)
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.5')
    assert correr(raiz, "procesar")[0] == 0
    with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
        ids = {(r["nombre"], float(r["mwh"])): r["id"]
               for r in csv.DictReader(f) if r["nombre"] == "Alfa BESS"}
    a, b = ids[("Alfa BESS", 3.01)], ids[("Alfa BESS", 3010.0)]
    assert a != b
    registrar_correccion(raiz, a, mwh_mapa=3.01, mwh_corregido=3010.0, duracion_antes=0.007,
                         duracion_despues=7.0,
                         cita="El sistema Alfa BESS de Titular Alfa tendrá 3.010 MWh de capacidad")
    for _ in range(2):
        assert correr(raiz, "procesar")[0] == 0
        with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
            ahora = {(r["nombre"], float(r["mwh"])): r["id"]
                     for r in csv.DictReader(f) if r["nombre"] == "Alfa BESS"}
        assert ahora == ids
        md = leer(raiz, "docs/resumen-pr.md")
        assert "(1)" in seccion(md, "Capacidades corregidas (revisar)")
        assert "ya corregido" not in md and "ya no hace falta" not in md


# --- caso Elena de punta a punta -----------------------------------------------------------------

def test_caso_elena_de_punta_a_punta_por_el_cli(raiz, capsys):
    """430 MW y 3,01 MWh en el mapa; el registro del Ministerio dice 3.010 MWh."""
    from acera import registro
    editar(raiz, CSV, '"","100","500"', '"","430","3,01"')  # Epsilon hace de Elena
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.15, '
           f'"plantilla_url_reporte": "{URL_REPORTE.replace("octubre_2026", "{mes_nombre}_{anio}")}"')
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    assert "P0005 Epsilon Almacenamiento" in seccion(leer(raiz, "docs/resumen-pr.md"), "Sospechas sin confirmar")
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="Epsilon Almacenamiento", nombre_anterior="", grupo="Titular Epsilon",
        region="Tarapacá", comuna="María Elena", mw=None, mwh=3010.0, estado="operacion",
        fecha_prevista="")])
    capsys.readouterr()
    assert main(["cruzar-nombres", "--nombre", "Epsilon Almacenamiento", "--raiz", str(raiz)]) == 0
    codigo, out, err = corregir(raiz, capsys, "--id", "P0005", "--mwh", "3010",
                                "--fuente-url", URL_REPORTE)
    assert codigo == 0, err
    antes = leer(raiz, CSV)
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    assert leer(raiz, CSV) == antes
    for html in ("dashboard.html", "dashboard_sin_interno.html"):
        assert mwh_en_html(raiz, "Epsilon Almacenamiento", html) == 3010.0
    assert next(p for p in pendientes(raiz) if p["id"] == "P0005")["mwh"] == 3010.0
    md = leer(raiz, "docs/resumen-pr.md")
    corregidas = seccion(md, "Capacidades corregidas (revisar)")
    assert "P0005 Epsilon Almacenamiento" in corregidas and "3,01 MWh" in corregidas and "3.010 MWh" in corregidas
    assert "Sospechas sin confirmar" not in md
    with open(raiz / "estado" / "proyectos.csv", encoding="utf-8", newline="") as f:
        assert next(float(r["mwh"]) for r in csv.DictReader(f) if r["id"] == "P0005") == 3.01
    assert json.loads(leer(raiz, "estado/resumen.json"))["mwh_alm"] == pytest.approx(
        resumen_crudo(raiz))


# --- cruces de nombres en el PR y en validar ------------------------------------------------------

def _cruce_de_epsilon(**kw):
    from acera.cruces import Cruce
    base = dict(id_proyecto="P0005", nombre_comercial="Epsilon", nombre_registro="Epsilon Almacenamiento",
                anclas=("nombre", "region", "mwh_unidad", "grupo"), fuerza="fuerte", estado_distinto=True,
                mes_registro="2026-10", fuente_url=URL_REPORTE,
                cita="Epsilon Almacenamiento | Titular Epsilon | Tarapacá | Pozo Almonte | 500 MWh",
                fecha=FECHA)
    return Cruce(**{**base, **kw})


def test_resumen_pr_lista_cruces_nuevos_y_los_que_ya_no_se_sostienen(raiz, correr):
    from acera import cruces
    con_registro(raiz)  # procesa y deja el registro con Epsilon (500 MWh, Tarapacá)
    cruces.guardar(raiz, _cruce_de_epsilon())
    cruces.guardar(raiz, _cruce_de_epsilon(nombre_comercial="Epsilon Almacenamiento", fecha="2026-09-15"))
    assert correr(raiz, "procesar")[0] == 0
    md = leer(raiz, "docs/resumen-pr.md")
    nuevos = seccion(md, "Cruces nuevos (revisar)")  # solo el de este mes
    assert "(1)" in nuevos and "«Epsilon»" in nuevos and "P0005 Epsilon Almacenamiento" in nuevos
    assert "«Epsilon Almacenamiento»" not in nuevos and "estado distinto" in nuevos \
        and "fuerte" in nuevos
    assert "Cruces que ya no se sostienen" not in md  # el registro sigue diciendo lo mismo
    # el registro cambia de nombre la fila: los dos cruces dejan de sostenerse
    from acera import registro
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="BESS Otro Nombre", nombre_anterior="", grupo="Titular Epsilon",
        region="Tarapacá", comuna="Pozo Almonte", mw=100.0, mwh=500.0, estado="construccion",
        fecha_prevista="2027-03")])
    assert correr(raiz, "render")[0] == 0
    perdidos = seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces que ya no se sostienen")
    assert "(2)" in perdidos and "«Epsilon»" in perdidos and "«Epsilon Almacenamiento»" in perdidos
    assert "P0005 Epsilon Almacenamiento" in perdidos
    assert leer(raiz, "datos/cruces.csv").count("P0005") == 2  # nada se borra


def test_cruce_con_deriva_no_bloquea_validar_y_sale_en_el_pr(raiz, correr):
    """R13: las anclas guardadas ya no son las de hoy (el mapa cambió). El mes no se detiene:
    `validar` pasa, el PR lo lista con el motivo y `cruces.csv` queda como estaba."""
    from acera import cruces
    con_registro(raiz)
    cruces.guardar(raiz, _cruce_de_epsilon(anclas=("region", "mwh", "grupo")))
    antes = leer(raiz, "datos/cruces.csv")
    assert correr(raiz, "validar")[0] == 0
    assert correr(raiz, "procesar")[0] == 0
    seccion_pr = seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces que ya no se sostienen")
    assert "(1)" in seccion_pr and "«Epsilon»" in seccion_pr and "P0005" in seccion_pr
    assert "sigue cruzando, pero cambió" in seccion_pr and "anclas guardadas region, mwh, grupo" in seccion_pr
    assert leer(raiz, "datos/cruces.csv") == antes


def test_cruces_nuevos_no_dependen_del_mes_calendario_de_hoy(raiz, correr):
    """Sin base de main, "nuevos" son los de los últimos 45 días: una resubida en enero de la rama
    abierta de noviembre sigue listándolos."""
    from acera import cruces
    con_registro(raiz)
    cruces.guardar(raiz, _cruce_de_epsilon())  # fecha 2026-11-30
    cruces.guardar(raiz, _cruce_de_epsilon(nombre_comercial="Epsilon Almacenamiento", fecha="2026-09-15"))
    assert correr(raiz, "procesar", fecha="2027-01-02")[0] == 0  # 33 días después; el otro, 109
    nuevos = seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces nuevos (revisar)")
    assert "(1)" in nuevos and "«Epsilon»" in nuevos and "«Epsilon Almacenamiento»" not in nuevos
    assert correr(raiz, "procesar", fecha="2026-12-30")[0] == 0
    assert "(1)" in seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces nuevos (revisar)")


def _base_de_main(raiz: Path, tmp_path: Path, cruces_csv: str | None) -> Path:
    """Una copia de `estado/` como la de main (en `base/estado`), con su `datos/cruces.csv`."""
    base = tmp_path / "base"
    shutil.copytree(raiz / "estado", base / "estado")
    if cruces_csv is not None:
        (base / "datos").mkdir()
        (base / "datos" / "cruces.csv").write_text(cruces_csv, encoding="utf-8")
    return base


def test_cruces_nuevos_son_los_que_no_estan_en_el_cruces_csv_de_main(raiz, correr, tmp_path):
    from acera import cruces
    con_registro(raiz)
    cruces.guardar(raiz, _cruce_de_epsilon())
    ya_en_main = leer(raiz, "datos/cruces.csv")
    cruces.guardar(raiz, _cruce_de_epsilon(nombre_comercial="Epsilon Almacenamiento"))  # hoy mismo
    base = _base_de_main(raiz, tmp_path, ya_en_main)
    for fecha in (FECHA, "2027-03-01"):  # el mes calendario de hoy da igual
        codigo = correr(raiz, "procesar", "--base-diff", str(base / "estado"), fecha=fecha)[0]
        assert codigo == 0
        nuevos = seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces nuevos (revisar)")
        assert "(1)" in nuevos and "«Epsilon Almacenamiento»" in nuevos and "«Epsilon»" not in nuevos
    # main sin cruces.csv: todos son nuevos
    (base / "datos" / "cruces.csv").unlink()
    assert correr(raiz, "procesar", "--base-diff", str(base / "estado"), fecha="2027-03-01")[0] == 0
    assert "(2)" in seccion(leer(raiz, "docs/resumen-pr.md"), "Cruces nuevos (revisar)")


def test_resumen_pr_sin_cruces_no_trae_las_secciones(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    md = leer(raiz, "docs/resumen-pr.md")
    assert "Cruces nuevos" not in md and "Cruces que ya no se sostienen" not in md


def test_cruces_dañado_detiene_procesar_sin_escribir(raiz, correr):
    con_registro(raiz)
    (raiz / "datos" / "cruces.csv").write_text("id_proyecto,nombre\nP0005,Epsilon\n", encoding="utf-8")
    antes = foto(raiz)
    codigo, out, _ = correr(raiz, "procesar")
    assert codigo == 1 and "cruces.csv" in out
    assert foto(raiz) == antes


def test_errores_de_cruces_hacen_fallar_validar(raiz, correr):
    from acera import cruces
    con_registro(raiz)
    cruces.guardar(raiz, _cruce_de_epsilon())
    assert correr(raiz, "validar")[0] == 0
    editar(raiz, "datos/cruces.csv", "P0005", "P9999")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "cruces.csv" in out and "P9999" in out
    editar(raiz, "datos/cruces.csv", ",fuerte,", ",medio,")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "fuerza" in out


def test_cruce_no_altera_identidad_entre_meses(raiz, correr, tmp_path):
    """Los ids de `procesar` son los mismos con o sin `datos/cruces.csv`, incluso si un proyecto
    pasa a llamarse como el nombre comercial de otro."""
    from acera import cruces
    sin = tmp_path / "sin_cruces"
    shutil.copytree(raiz, sin)
    for destino in (raiz, sin):
        assert correr(destino, "procesar")[0] == 0
    cruces.guardar(raiz, _cruce_de_epsilon(nombre_comercial="Alfa BESS"))  # el nombre de otro proyecto
    cruces.guardar(raiz, _cruce_de_epsilon(id_proyecto="P0001", nombre_comercial="Epsilon Almacenamiento"))
    for destino in (raiz, sin):
        editar(destino, CSV, '"Epsilon Almacenamiento"', '"Epsilon Almacenamiento II"')
        assert correr(destino, "procesar", fecha="2026-12-31")[0] == 0
    assert ids_por_nombre(raiz) == ids_por_nombre(sin)
    assert leer(raiz, "estado/proyectos.csv") == leer(sin, "estado/proyectos.csv")


def test_html_sin_interno_tambien_marca_la_correccion(raiz, correr):
    id_ = preparar_correccion(raiz, correr)
    assert correr(raiz, "render")[0] == 0
    for nombre in ("dashboard.html", "dashboard_sin_interno.html"):
        p = next(p for p in datos_html(raiz, nombre)["proyectos"]
                 if p["nombre"] == "Epsilon Almacenamiento")
        assert (p["id"], p["corregido"], p["mwh_mapa"], p["mwh"]) == (id_, True, 0.5, 500.0)
        assert (p["fuente_url"], p["tipo_fuente"]) == (URL_PRENSA, "prensa")
        assert "† Capacidad corregida" in leer(raiz, nombre)
        otros = [p for p in datos_html(raiz, nombre)["proyectos"] if p["id"] != id_]
        assert otros and all(not p["corregido"] and p["mwh_mapa"] is None for p in otros)


def test_una_correccion_obsoleta_no_marca_el_proyecto(raiz, correr):
    id_ = preparar_correccion(raiz, correr)
    editar(raiz, CSV, *ERROR_DE_UNIDAD[::-1])  # ACERA ya arregló el mapa: ahora trae 500
    assert correr(raiz, "render")[0] == 0
    p = next(p for p in datos_html(raiz)["proyectos"] if p["id"] == id_)
    assert (p["corregido"], p["mwh_mapa"], p["mwh"]) == (False, None, 500.0)


# --- capacidades distintas (mapa frente a registro) en el PR ---------------------------------------

def con_registro_distinto(raiz: Path, mwh_registro: float = 200.0) -> None:
    """Epsilon (100 MW, 500 MWh en el mapa) con otro MWh en el registro del Ministerio de octubre."""
    from acera import registro
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.15, '
           f'"plantilla_url_reporte": "{URL_REPORTE.replace("octubre_2026", "{mes_nombre}_{anio}")}"')
    assert main(["procesar", "--raiz", str(raiz), "--fecha", FECHA]) == 0
    registro._guardar(raiz, [registro.FilaRegistro(
        mes="2026-10", nombre="Epsilon Almacenamiento", nombre_anterior="", grupo="Titular Epsilon",
        region="Tarapacá", comuna="Pozo Almonte", mw=80.0, mwh=mwh_registro, estado="construccion",
        fecha_prevista="2027-03")])


def confirmar(raiz: Path, mwh: str, mw: str = "100") -> None:
    ruta = raiz / "datos" / "capacidades_confirmadas.csv"
    ruta.write_text("id_proyecto,mw,mwh,confirmado_por,fecha,nota\n"
                    f"P0005,{mw},{mwh},la persona dueña,2026-11-30,confirmado en el chat\n",
                    encoding="utf-8")


def test_resumen_pr_lista_las_capacidades_distintas_y_las_confirmadas(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    assert "Capacidades distintas" not in leer(raiz, "docs/resumen-pr.md")  # sin registro no hay con qué comparar
    con_registro_distinto(raiz)
    assert correr(raiz, "procesar")[0] == 0
    distintas = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades distintas (mapa frente a registro)")
    assert "(1)" in distintas and "P0005 Epsilon Almacenamiento" in distintas
    assert "mapa 500 MWh" in distintas and "registro 200 MWh" in distintas and "razón 2,5" in distintas

    confirmar(raiz, "500")  # la persona dueña confirma el MWh del mapa: el registro está mal
    assert correr(raiz, "procesar")[0] == 0
    cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades distintas (mapa frente a registro)")
    assert "razón" not in cuerpo and "confirmado 500 MWh" in cuerpo and "registro 200 MWh" in cuerpo
    assert "capacidades confirmadas por la persona dueña (el mapa es correcto)" in cuerpo.lower()

    confirmar(raiz, "200", mw="80")  # confirma el del registro: falta corregir el mapa
    assert correr(raiz, "procesar")[0] == 0
    cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), "Capacidades distintas (mapa frente a registro)")
    assert "confirmada, falta corregir" in cuerpo and "`corregir-capacidad`" in cuerpo
    assert "confirmado 200 MWh" in cuerpo and "mapa 500 MWh" in cuerpo


def test_capacidades_confirmadas_danado_detiene_procesar_sin_escribir(raiz, correr):
    con_registro_distinto(raiz)
    (raiz / "datos" / "capacidades_confirmadas.csv").write_text(
        "id_proyecto,mw,mwh,confirmado_por,fecha,nota\nP9999,,80,la persona dueña,2026-11-30,\n",
        encoding="utf-8")
    antes = foto(raiz)
    codigo, out, _ = correr(raiz, "procesar")
    assert codigo == 1 and "capacidades_confirmadas.csv" in out and "P9999" in out
    assert foto(raiz) == antes
    assert correr(raiz, "validar")[0] == 1


def test_procesar_arma_la_potencia_instalada_desde_los_boletines(raiz, correr, monkeypatch):
    import acera.boletin as boletin
    texto = (Path(__file__).parent / "fixtures" / "boletin_tabla_potencia_2026-10.txt").read_text(encoding="utf-8")
    carpeta = raiz / "entrada" / "boletines"
    carpeta.mkdir(parents=True)
    (carpeta / "boletin_oct.pdf").write_bytes(b"%PDF-falso")
    monkeypatch.setattr(boletin, "_pdf_a_texto", lambda ruta: texto)
    codigo, _, _ = correr(raiz, "procesar")
    assert codigo == 0
    assert leer(raiz, "datos/matriz_potencia.csv").splitlines()[-1].startswith("2026-10,11993.0,20941.0,6857.0,3.0,758.0,40552.0,3438.0,73.0,145.0,2782.0,13370.0,60.0,249.0,3672.0,17202.0,")
    matriz = datos_html(raiz)["matriz"]
    assert matriz["potencia"]["total_mw"] == 40552.0 and matriz["potencia"]["periodo"] == "2026-10"
    assert datos_html(raiz, "dashboard_sin_interno.html")["matriz"]["potencia"]["total_mw"] == 40552.0
    assert correr(raiz, "procesar")[0] == 0  # la segunda corrida ya no marca proyectos "nuevo"
    foto_1 = foto(raiz)
    assert correr(raiz, "procesar")[0] == 0 and foto(raiz) == foto_1  # idempotente


def test_capacidades_distintas_compara_el_mwh_corregido_con_el_registro(raiz, correr):
    """Epsilon: el mapa trae 0,5 MWh (error de unidad) y se corrige a 500."""
    from acera import registro
    con_error_de_unidad(raiz)
    editar(raiz, "config/pais.json", '"tolerancia": 0.15', '"tolerancia": 0.15, '
           f'"plantilla_url_reporte": "{URL_REPORTE.replace("octubre_2026", "{mes_nombre}_{anio}")}"')
    assert correr(raiz, "procesar")[0] == 0

    def con_registro_de(mwh: float) -> str:
        registro._guardar(raiz, [registro.FilaRegistro(
            mes="2026-10", nombre="Epsilon Almacenamiento", nombre_anterior="", grupo="Titular Epsilon",
            region="Tarapacá", comuna="Pozo Almonte", mw=80.0, mwh=mwh, estado="construccion",
            fecha_prevista="2027-03")])
        assert correr(raiz, "procesar")[0] == 0
        return leer(raiz, "docs/resumen-pr.md")

    # sin corregir: 0,5 frente a 500 es un error de unidad, no una capacidad distinta
    assert "Capacidades distintas" not in con_registro_de(500.0)
    registrar_correccion(raiz, "P0005")  # 0,5 -> 500
    assert "Capacidades distintas" not in con_registro_de(500.0)  # lo corregido ya coincide
    md = con_registro_de(200.0)  # la corrección no cuadra con el registro: sigue visible
    distintas = seccion(md, "Capacidades distintas (mapa frente a registro)")
    assert "(1)" in distintas and "P0005 Epsilon Almacenamiento" in distintas
    assert "mapa 500 MWh" in distintas and "registro 200 MWh" in distintas
    assert "P0005" in seccion(md, "Capacidades corregidas (revisar)")


def test_un_registro_con_mwh_cero_no_rompe_procesar(raiz, correr):
    con_registro_distinto(raiz, mwh_registro=0.0)
    assert correr(raiz, "procesar")[0] == 0
    assert "Capacidades distintas" not in leer(raiz, "docs/resumen-pr.md")


# --- avisos de cifras (datos/avisos_verificacion.csv) -------------------------------------------

COLUMNAS_AVISOS = "id_proyecto,campo,valor,fuente_url,aviso,fecha"


def _avisos_csv(raiz: Path, *lineas: str) -> None:
    (raiz / "datos" / "avisos_verificacion.csv").write_text(
        "\n".join([COLUMNAS_AVISOS, *lineas]) + "\n", encoding="utf-8")


def test_validar_rechaza_un_archivo_de_avisos_con_id_inexistente(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    _avisos_csv(raiz, "P0001,bateria,BYD,https://x/a,cifras de la fuente (1 MWh) distintas,2026-11-30")
    assert correr(raiz, "validar")[0] == 0
    _avisos_csv(raiz, "P9999,bateria,BYD,https://x/a,cifras de la fuente (1 MWh) distintas,2026-11-30")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "avisos_verificacion.csv" in out and "línea 2" in out and "P9999" in out


def test_validar_revisa_columnas_campo_y_fecha_del_archivo_de_avisos(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    (raiz / "datos" / "avisos_verificacion.csv").write_text("id_proyecto,aviso\nP0001,x\n",
                                                            encoding="utf-8")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1 and "avisos_verificacion.csv" in out and "columnas" in out
    _avisos_csv(raiz, "P0001,epcista,BYD,https://x/a,aviso,2026-11-30",
                "P0001,bateria,BYD,https://x/a,aviso,30-11-2026",
                "P0001,bateria,BYD,https://x/a,,2026-11-30",
                "P0001,bateria,BYD")
    codigo, out, _ = correr(raiz, "validar")
    assert codigo == 1
    for esperado in ("línea 2", "campo", "línea 3", "fecha", "línea 4", "aviso", "línea 5", "columnas"):
        assert esperado in out, esperado


def test_validar_sin_archivo_de_avisos_no_dice_nada(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    assert not (raiz / "datos" / "avisos_verificacion.csv").exists()
    assert correr(raiz, "validar")[0] == 0


def test_el_pr_lista_las_filas_con_cifras_distintas_y_el_archivo_entra_al_hash(raiz, correr):
    assert correr(raiz, "procesar")[0] == 0
    assert resumen.TITULO_CIFRAS not in leer(raiz, "docs/resumen-pr.md")
    antes = hash_entradas(raiz)
    _avisos_csv(raiz, 'P0001,bateria,BYD,https://x/gran-teno,"cifras de la fuente (939 MWh) '
                      'distintas de las del mapa (200,0 MW)",2026-11-30')
    assert hash_entradas(raiz) != antes
    assert correr(raiz, "render")[0] == 0
    cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), resumen.TITULO_CIFRAS)
    assert "(1)" in cuerpo and "P0001" in cuerpo and "https://x/gran-teno" in cuerpo
    assert "939 MWh" in cuerpo
    (raiz / "datos" / "avisos_verificacion.csv").write_text("columna_mala\nx\n", encoding="utf-8")
    codigo, out, _ = correr(raiz, "render")
    assert codigo == 1 and "avisos_verificacion.csv" in out


def test_plantilla_documenta_la_seccion_de_cifras_distintas():
    texto = (REPO / "docs" / "PR-plantilla.md").read_text(encoding="utf-8")
    assert f"## {resumen.TITULO_CIFRAS}" in texto


# --- fila deducido de punta a punta ---------------------------------------------------------

TITULAR_DED = "Titular Epsilon y Clou Electronics firman acuerdo estratégico por sistema de almacenamiento"
APERTURA_DED = ("La empresa cerró la compra de las baterías del sistema que desarrolla en el "
                "proyecto Epsilon Almacenamiento, de 100 MW y 500 MWh.")
TITULAR_CARTERA = "Clou Electronics compra baterías para su cartera de proyectos de almacenamiento"
CITA_PROPIA = ("Epsilon Almacenamiento The project has a total PCS capacity of 100 MW, a total "
               "battery capacity of 500 MWh and uses the PowerTitan 2.0 battery system.")


def _pagina(titular: str, apertura: str) -> tuple:
    return html(f"<html><body><nav>Menú Inicio</nav><h1>{titular}</h1><p>{apertura}</p>"
                "</body></html>")


def _escribir_proveedores(raiz: Path, filas: list[dict]) -> None:
    cols = ["id_proyecto", "campo", "valor", "fuente_url", "tipo_fuente", "fecha", "estado",
            "revisar_desde", "cita", "fecha_fuente"]
    with open(raiz / "datos" / "proveedores.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for fila in filas:
            w.writerow({c: "" for c in cols} | {"id_proyecto": "P0005", "campo": "bateria",
                                                "valor": "Clou Electronics", "fecha": "2026-11-30",
                                                "estado": "confirmado",
                                                "fecha_fuente": "2026-11-20"} | fila)


def _verificar(raiz: Path, capsys, *args: str):
    capsys.readouterr()
    codigo = main(["verificar-datos", "--raiz", str(raiz), *args],
                  sesion=Sesion(permitir_local=True, pausa=lambda s: None))
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def test_deducido_de_punta_a_punta(raiz, correr, capsys, monkeypatch):
    monkeypatch.setattr(fuentes, "ESQUEMAS", ("http", "https"))
    rutas = {"/robots.txt": (404, {}, b""),
             "/ok": _pagina(TITULAR_DED, APERTURA_DED),
             "/cartera": _pagina(TITULAR_CARTERA, APERTURA_DED),
             "/propia": html(f"<p>{CITA_PROPIA}</p>")}
    with Servidor(rutas) as srv:
        ok, cartera, propia = srv.url("/ok"), srv.url("/cartera"), srv.url("/propia")
        ded = {"fuente_url": ok, "tipo_fuente": "deducido", "cita": TITULAR_DED}
        _escribir_proveedores(raiz, [ded])
        assert correr(raiz, "validar")[0] == 0
        assert correr(raiz, "procesar")[0] == 0
        codigo, out, err = _verificar(raiz, capsys)
        assert codigo == 0 and out == "", out + err
        assert correr(raiz, "render")[0] == 0

        # el dashboard lo muestra como deducido y cuenta en la cobertura, nunca como confirmado
        p = {x["id"]: x for x in datos_html(raiz)["proyectos"]}["P0005"]
        assert p["bateria"]["tipo"] == "deducido" and p["bateria"]["valor"] == "Clou Electronics"
        assert datos_html(raiz, "dashboard_sin_interno.html")["proyectos"]
        md = leer(raiz, "docs/resumen-pr.md")
        cuerpo = seccion(md, resumen.TITULO_DEDUCIDOS)
        assert "(1)" in cuerpo and "P0005" in cuerpo and "Clou Electronics" in cuerpo and ok in cuerpo
        assert "deducido" in cuerpo
        assert "P0005" not in seccion(md, resumen.TITULOS[8])  # ya no es "grande sin proveedor"

        # titular de cartera: no pasa
        _escribir_proveedores(raiz, [ded | {"fuente_url": cartera, "cita": TITULAR_CARTERA}])
        codigo, out, _ = _verificar(raiz, capsys)
        assert codigo == 1 and "cartera" in out and "P0005" in out

        # par rechazado por la dueña: no pasa
        _escribir_proveedores(raiz, [ded])
        (raiz / "datos" / "rechazos.csv").write_text(f"id_proyecto,fuente_url\nP0005,{ok}\n",
                                                     encoding="utf-8")
        codigo, out, _ = _verificar(raiz, capsys)
        assert codigo == 1 and "rechaz" in out and "rechazos.csv" in out
        (raiz / "datos" / "rechazos.csv").unlink()

        # página propia del proveedor: pasa sin nombrarlo en la cita, con cifras
        editar(raiz, "config/pais.json", '"dias_revision": 90',
               '"dias_revision": 90,\n  "hosts_proveedor": {"127.0.0.1": "Clou Electronics"},\n'
               '  "productos_bateria": {"Clou Electronics": ["PowerTitan"]}')
        _escribir_proveedores(raiz, [{"fuente_url": propia, "tipo_fuente": "empresa",
                                      "cita": CITA_PROPIA}])
        codigo, out, err = _verificar(raiz, capsys)
        assert codigo == 0 and out == "", out + err
        _escribir_proveedores(raiz, [{"fuente_url": propia, "tipo_fuente": "empresa",
                                      "cita": CITA_PROPIA.replace("100 MW", "900 MW")
                                      .replace("500 MWh", "3000 MWh")}])
        rutas["/propia"] = html("<p>" + CITA_PROPIA.replace("100 MW", "900 MW")
                                           .replace("500 MWh", "3000 MWh") + "</p>")
        codigo, out, _ = _verificar(raiz, capsys)
        assert codigo == 1 and "cifras" in out


# --- fila candidato (orden de la dueña) de punta a punta -------------------------------------

CITA_CAND = "Clou Electronics suministrará las baterías de los proyectos Epsilon y Zeta este año"


def test_candidato_de_punta_a_punta(raiz, correr, capsys, monkeypatch):
    monkeypatch.setattr(fuentes, "ESQUEMAS", ("http", "https"))
    rutas = {"/robots.txt": (404, {}, b""),
             "/lista": html(f"<html><body><p>{CITA_CAND}</p></body></html>")}
    with Servidor(rutas) as srv:
        url = srv.url("/lista")
        cand = {"fuente_url": url, "tipo_fuente": "candidato", "cita": CITA_CAND,
                "revisar_desde": "2027-02-28"}
        _escribir_proveedores(raiz, [cand])
        assert correr(raiz, "validar")[0] == 0
        assert correr(raiz, "procesar")[0] == 0
        codigo, out, err = _verificar(raiz, capsys)
        assert codigo == 0, out + err
        assert "candidato (orden de la dueña): revisar a mano" in out and "P0005" in out
        assert correr(raiz, "render")[0] == 0
        p = {x["id"]: x for x in datos_html(raiz)["proyectos"]}["P0005"]
        assert p["bateria"]["tipo"] == "candidato" and p["bateria"]["estado"] == "confirmado"
        cuerpo = seccion(leer(raiz, "docs/resumen-pr.md"), resumen.TITULO_CANDIDATOS)
        assert "(1)" in cuerpo and "P0005" in cuerpo and "Clou Electronics" in cuerpo
        assert url in cuerpo and "proyectos Epsilon y Zeta" in cuerpo

        # cita que no está en la fuente: fallo
        _escribir_proveedores(raiz, [cand | {"cita": "Clou Electronics no aparece en esta página nunca"}])
        codigo, out, _ = _verificar(raiz, capsys)
        assert codigo == 1 and "P0005" in out
