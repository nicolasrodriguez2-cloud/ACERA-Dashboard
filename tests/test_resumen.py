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


# --- fuentes archivadas (revisar a mano) -----------------------------------------------------

TITULO_COPIAS = "Fuentes archivadas (revisar a mano)"


def test_sin_copias_la_seccion_no_se_imprime():
    assert TITULO_COPIAS not in armar([reg(1)])
    assert TITULO_COPIAS not in armar([reg(1)], copiadas={})
    assert TITULO_COPIAS not in armar([reg(1)], copiadas=None)


def test_con_copias_lista_url_e_ids_de_proyecto_entre_los_avisos_y_la_muestra():
    copiadas = {
        "https://energy-storage.news/a": [dato("P0001", url="https://energy-storage.news/a"),
                                          dato("P0002", url="https://energy-storage.news/a",
                                               campo="epc")],
        "https://otro.example/b_c": [dato("P0003", url="https://otro.example/b_c")],
    }
    texto = armar([reg(1), reg(2), reg(3)], publicos=[dato("P0001")], copiadas=copiadas)
    assert f"## {TITULO_COPIAS}\n" in texto
    seccion = texto.split(f"## {TITULO_COPIAS}")[1].split("\n## ")[0]
    assert "https://energy-storage.news/a" in seccion
    assert "P0001" in seccion and "P0002" in seccion and "epc" in seccion
    assert "https://otro.example/b_c" in seccion and "P0003" in seccion  # la URL no se escapa
    assert "3 fila(s) en 2 fuente(s) tienen copia archivada" in seccion
    assert texto.index("## Avisos del boletín") < texto.index(f"## {TITULO_COPIAS}") \
        < texto.index("## Muestra para auditar")
    assert texto.rstrip().endswith("0 pendientes por investigar")


def test_la_seccion_de_copias_nombra_el_control_que_hace_la_duena():
    texto = armar([reg(1)], copiadas={"https://x/a": [dato("P0001", url="https://x/a")]})
    seccion = texto.split(f"## {TITULO_COPIAS}")[1].split("\n## ")[0]
    assert "transcribió Claude" in seccion and "compara" in seccion


def test_las_copias_no_hacen_pasar_el_tope_de_tamano_y_se_listan_todas():
    copiadas = {f"https://x/{i}": [dato(f"P{i:04d}", url=f"https://x/{i}")]
                for i in range(1, 400)}
    regs = [reg(i) for i in range(1, 400)]
    texto = armar(regs, copiadas=copiadas)
    assert len(texto) < resumen.MAX_CARACTERES
    seccion = texto.split(f"## {TITULO_COPIAS}")[1].split("\n## ")[0]
    assert all(f"https://x/{i} ·" in seccion for i in range(1, 400))  # todas, la dueña revisa todas
    assert "… y " not in seccion and "más" not in seccion


def test_la_seccion_no_promete_que_la_web_no_baje():
    texto = armar([reg(1)], copiadas={"https://x/a": [dato("P0001", url="https://x/a")]})
    seccion = " ".join(texto.split(f"## {TITULO_COPIAS}")[1].split("\n## ")[0].split())
    assert "tienen copia archivada" in seccion
    assert "no se pueden descargar" not in seccion and "solo se verific" not in seccion


def test_las_copias_invalidas_se_listan_con_alerta():
    alteradas = {"https://x/mala": ([dato("P0002", url="https://x/mala", campo="epc")],
                                    "abc.txt: el texto no coincide con sha256_texto")}
    texto = armar([reg(1), reg(2)], copiadas={"https://x/a": [dato("P0001", url="https://x/a")]},
                  copias_alteradas=alteradas)
    seccion = texto.split(f"## {TITULO_COPIAS}")[1].split("\n## ")[0]
    linea = next(l for l in seccion.splitlines() if "https://x/mala" in l)
    assert "P0002" in linea and "epc" in linea and "copia alterada: no verificable" in linea
    assert "sha256" in linea
    assert "2 fila(s) en 2 fuente(s)" in seccion
    solo = armar([reg(2)], copias_alteradas=alteradas)  # sin copias válidas la sección sale igual
    assert f"## {TITULO_COPIAS}" in solo and "copia alterada: no verificable" in solo
