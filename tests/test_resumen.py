"""Texto del PR: tablas seguras, tope de tamaño y avisos de datos."""
from datetime import date

from acera import resumen
from acera.datos import Dato
from acera.identidad import Registro

HOY = date(2026, 11, 30)
SIN_CAMBIOS = {"nuevos": [], "retirados": [], "cambios_estado": [], "posibles_renombres": []}


def reg(n: int, nombre: str | None = None) -> Registro:
    id_ = f"P{n:04d}"
    nombre = nombre or f"Proyecto {n} con un nombre bastante largo para ocupar espacio"
    return Registro(id=id_, clave_url="", nombre=nombre, titular="Titular Largo del Norte SpA",
                    nombre_norm=nombre.lower(), titular_norm="titular", region="Antofagasta",
                    tecnologia="BESS", estado="Aprobado", mw_alm=10.0, mwh=300.0 + n,
                    retirado=False, posible_renombre_de="")


def dato(id_: str = "P0001", url: str = "https://x/a", cita: str = "una cita de prueba larga",
         valor: str = "CATL", tipo: str = "prensa", campo: str = "bateria") -> Dato:
    return Dato(id_proyecto=id_, campo=campo, valor=valor, fuente_url=url, tipo_fuente=tipo,
                fecha="2026-11-30", estado="confirmado", revisar_desde="", cita=cita,
                fecha_fuente="")


def armar(regs, cmp=None, publicos=(), pendientes=(), avisos_datos=None, **kw) -> str:
    return resumen.resumen_pr(
        HOY, regs=list(regs), cmp=cmp or SIN_CAMBIOS, revividos=[], sin_asociar=[],
        discrepancias=[], pendientes=list(pendientes), avisos=[], publicos=list(publicos),
        totales={"proyectos": len(regs), "mwh_alm": 1.0}, umbral_mwh=100,
        avisos_datos=avisos_datos, **kw)


def test_la_barra_vertical_de_la_url_y_de_los_campos_no_parte_la_fila_de_la_muestra():
    d = dato(url="https://x/a|b?c=d|e", cita="dijo a | b", valor="Sun|grow")
    texto = armar([reg(1)], publicos=[d])
    fila = next(linea for linea in texto.splitlines() if linea.startswith("| P0001"))
    sin_escapadas = fila.replace("\\|", "")
    assert sin_escapadas.count("|") == 7  # 6 columnas: 7 separadores
    assert "https://x/a\\|b?c=d\\|e" in fila and "Sun\\|grow" in fila and "dijo a \\| b" in fila


def test_una_cita_muy_larga_se_acorta_en_la_tabla():
    texto = armar([reg(1)], publicos=[dato(cita="palabra " * 500)])
    fila = next(linea for linea in texto.splitlines() if linea.startswith("| P0001"))
    assert len(fila) < 800 and "…" in fila


def test_el_cuerpo_del_pr_nunca_pasa_de_60000_caracteres():
    n = 3000  # el primer mes todos son nuevos, con nombres largos
    regs = [reg(i) for i in range(1, n + 1)]
    cmp = {**SIN_CAMBIOS, "nuevos": [r.id for r in regs],
           "cambios_estado": [{"id": r.id, "de": "x" * 60, "a": "y" * 60} for r in regs],
           "retirados": [r.id for r in regs]}
    pendientes = [{"id": r.id, "nombre": r.nombre, "titular": r.titular, "mwh": r.mwh,
                   "region": r.region, "motivo": "nuevo"} for r in regs]
    publicos = [dato(f"P{i:04d}", cita="c" * 900, url="https://x/" + "u" * 300)
                for i in range(1, 30)]
    texto = armar(regs, cmp, publicos, pendientes,
                  avisos_datos=[f"aviso {i} " + "z" * 200 for i in range(2000)])
    assert len(texto) < resumen.MAX_CARACTERES
    assert "… y " in texto and " más" in texto
    for titulo in resumen.TITULOS:
        assert f"## {titulo}" in texto
    assert texto.rstrip().endswith(f"{n} pendientes por investigar")


def test_un_resumen_corto_no_se_recorta():
    regs = [reg(i) for i in range(1, 6)]
    texto = armar(regs, {**SIN_CAMBIOS, "nuevos": [r.id for r in regs]})
    assert "más" not in texto.split("## Proyectos retirados")[0]
    assert "## Proyectos nuevos (5)" in texto


def test_avisos_de_los_datos_van_en_su_seccion():
    texto = armar([reg(1)], avisos_datos=["algo pasa", "otra cosa"])
    seccion = texto.split("## Avisos de los datos (2)")[1].split("## Avisos del boletín")[0]
    assert "- algo pasa" in seccion and "- otra cosa" in seccion
    assert "## Avisos de los datos (0)" in armar([reg(1)])
