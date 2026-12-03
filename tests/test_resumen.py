"""Texto del PR: tablas seguras, tope de tamaño y avisos de datos."""
import re
from datetime import date
from pathlib import Path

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


# --- capacidades corregidas y sospechas ---------------------------------------------------------

def correccion(id_: str = "P0001", **kw):
    from acera.capacidades import Correccion
    base = dict(id_proyecto=id_, mwh_mapa=3.01, mwh_corregido=3010.0, factor=1000.0,
                duracion_antes=0.007, duracion_despues=7.0, fuente_url="https://x/elena|2",
                tipo_fuente="prensa", cita="Elena tendrá 3.010 MWh de capacidad",
                fecha="2026-11-30", fecha_fuente="2026-11-20")
    return Correccion(**{**base, **kw})


def test_sin_correcciones_ni_sospechas_no_hay_secciones_nuevas():
    texto = armar([reg(1)], correcciones=[], correcciones_obsoletas=[], sospechas=[])
    assert resumen.TITULO_CORRECCIONES not in texto and resumen.TITULO_SOSPECHAS not in texto
    assert texto == armar([reg(1)])


def test_seccion_de_correcciones_muestra_antes_despues_factor_fuente_y_cita():
    texto = armar([reg(1, "BESS Elena")], correcciones=[correccion()])
    cuerpo = texto.split(f"## {resumen.TITULO_CORRECCIONES} (1)")[1].split("\n## ")[0]
    for esperado in ("P0001 BESS Elena", "antes 3,01 MWh (0,007 h)", "después 3.010 MWh (7 h)",
                     "×1000", "prensa", "https://x/elena\\|2", "«Elena tendrá 3.010 MWh de capacidad»"):
        assert esperado in cuerpo, esperado
    assert texto.index("## Proyectos grandes sin proveedor") < texto.index(
        f"## {resumen.TITULO_CORRECCIONES}") < texto.index("## Avisos de los datos")


def test_correccion_obsoleta_distingue_mapa_cambiado_de_ya_corregido():
    def cuerpo(mwh):
        r = reg(1, "BESS Elena")
        r.mwh = mwh
        texto = armar([r], correcciones_obsoletas=[correccion()])
        return texto.split(f"## {resumen.TITULO_CORRECCIONES} (1)")[1].split("\n## ")[0]

    assert "el mapa cambió" in cuerpo(301.0) and "301 MWh" in cuerpo(301.0)
    assert "ya corregido en el mapa" in cuerpo(3010.0) and "el mapa cambió" not in cuerpo(3010.0)
    assert "ya no está en el mapa" in armar([], correcciones_obsoletas=[correccion()])
    assert "ya no hace falta" not in cuerpo(301.0)


def test_seccion_de_sospechas_y_su_tope():
    sospechas = [(f"P{n:04d}", f"Proyecto {n}", 3.01, 0.007) for n in range(1, 301)]
    texto = armar([reg(1)], sospechas=sospechas)
    cuerpo = texto.split(f"## {resumen.TITULO_SOSPECHAS} (300)")[1].split("\n## ")[0]
    assert "- P0001 Proyecto 1 · 3,01 MWh · duración 0,007 h" in cuerpo
    assert "… y 100 más" in cuerpo


# --- cruces de nombres -----------------------------------------------------------------------------

def cruce(id_="P0001", nombre="Aurora", **kw):
    from acera.cruces import Cruce
    base = dict(id_proyecto=id_, nombre_comercial=nombre, nombre_registro="BESS Estela",
                anclas=("nombre", "region"), fuerza="fuerte", estado_distinto=False,
                mes_registro="2026-10",
                fuente_url="https://energia.gob.cl/sites/default/files/documentos/r.pdf",
                cita="BESS Estela (Ex-BESS PFV Aurora Solar) | Zelestra Energy | Tarapacá | "
                     "Pozo Almonte | 935 MWh", fecha="2026-11-30")
    return Cruce(**{**base, **kw})


def cuerpo_de(texto: str, titulo: str, n: int) -> str:
    return texto.split(f"## {titulo} ({n})")[1].split("\n## ")[0]


def test_sin_cruces_no_hay_secciones_de_cruces():
    texto = armar([reg(1)], cruces_nuevos=[], cruces_perdidos=[])
    assert resumen.TITULO_CRUCES_NUEVOS not in texto and resumen.TITULO_CRUCES_PERDIDOS not in texto
    assert texto == armar([reg(1)])


def test_resumen_pr_lista_cruces_nuevos_con_fuerza_y_estado_distinto():
    debil = cruce("P0002", "Observatorio del Verano", nombre_registro="BESS - PFV Observatorio",
                  anclas=("region", "mwh", "grupo"), fuerza="debil", estado_distinto=True)
    texto = armar([reg(1, "BESS Estela"), reg(2, "Layla")], cruces_nuevos=[cruce(), debil])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CRUCES_NUEVOS, 2)
    fuerte, flojo = [l for l in cuerpo.splitlines() if l.startswith("- ")]
    for esperado in ("Aurora", "P0001 BESS Estela", "nombre, region", "fuerte",
                     "https://energia.gob.cl/sites/default/files/documentos/r.pdf"):
        assert esperado in fuerte, esperado
    assert "estado distinto" not in fuerte
    for esperado in ("Observatorio del Verano", "P0002 Layla", "region, mwh, grupo", "debil",
                     "estado distinto"):
        assert esperado in flojo, esperado
    assert texto.index("## Proyectos grandes sin proveedor") < texto.index(
        f"## {resumen.TITULO_CRUCES_NUEVOS}") < texto.index("## Avisos de los datos")


def test_resumen_pr_lista_cruces_que_ya_no_se_sostienen():
    texto = armar([reg(1, "BESS Estela")], cruces_perdidos=[cruce()])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CRUCES_PERDIDOS, 1)
    for esperado in ("Aurora", "P0001 BESS Estela", "ya no se sostiene", "datos/cruces.csv"):
        assert esperado in cuerpo, esperado
    assert resumen.TITULO_CRUCES_NUEVOS not in texto
    # un proyecto que ya no está en el mapa sigue apareciendo con su id
    assert "P0009" in armar([reg(1)], cruces_perdidos=[cruce("P0009")])


def test_resumen_pr_lista_cruces_con_deriva_junto_a_los_que_ya_no_se_sostienen():
    """R13: un cruce que sigue al mismo proyecto pero con otras anclas no bloquea `validar`: sale
    en el PR, en la misma sección que los perdidos, con el motivo."""
    motivo = "el mapa cambió: anclas guardadas nombre, region, hoy region, mwh"
    texto = armar([reg(1, "BESS Estela")], cruces_cambiados=[(cruce(), motivo)])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CRUCES_PERDIDOS, 1)
    for esperado in ("Aurora", "P0001 BESS Estela", "sigue cruzando, pero cambió", motivo,
                     "No se tocó nada", "cruzar-nombres"):
        assert esperado in cuerpo, esperado
    mezcla = armar([reg(1, "BESS Estela"), reg(2, "Layla")], cruces_perdidos=[cruce("P0002")],
                   cruces_cambiados=[(cruce(), motivo)])
    cuerpo = cuerpo_de(mezcla, resumen.TITULO_CRUCES_PERDIDOS, 2)  # una sola sección, 2 elementos
    assert "ya no se sostiene" in cuerpo and "sigue cruzando" in cuerpo
    assert resumen.TITULO_CRUCES_PERDIDOS not in armar([reg(1)], cruces_cambiados=[])


def test_el_motivo_de_la_deriva_se_escapa():
    texto = armar([reg(1)], cruces_cambiados=[(cruce(), "x\n## Titulo falso | `y`")])
    assert "\n## Titulo falso" not in texto


def test_los_nombres_de_los_cruces_vienen_del_csv_y_se_escapan():
    texto = armar([reg(1)], cruces_nuevos=[cruce(nombre="Aurora\n## Titulo | falso `x`")])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CRUCES_NUEVOS, 1)
    assert "\n## Titulo" not in texto and "Aurora" in cuerpo and "\\`x\\`" in cuerpo


def test_las_secciones_de_cruces_respetan_el_tope_de_caracteres():
    muchos = [cruce(f"P{n:04d}", f"Nombre comercial número {n} " + "x" * 200) for n in range(1, 2000)]
    texto = armar([reg(1)], cruces_nuevos=muchos, cruces_perdidos=muchos)
    assert len(texto) < resumen.MAX_CARACTERES
    assert resumen.TITULO_CRUCES_NUEVOS in texto


def test_correcciones_y_cruces_no_dicen_que_el_resto_esta_en_estado_proyectos():
    cruces = [cruce(f"P{n:04d}", f"Nombre {n}") for n in range(1, 301)]
    corregidas = [correccion(f"P{n:04d}") for n in range(1, 301)]
    nuevos = {"nuevos": [f"P{n:04d}" for n in range(1, 301)], "retirados": [],
              "cambios_estado": [], "posibles_renombres": []}
    texto = armar([reg(n) for n in range(1, 301)], cmp=nuevos, cruces_nuevos=cruces,
                  cruces_perdidos=cruces, correcciones=corregidas)
    for titulo, n in ((resumen.TITULO_CRUCES_NUEVOS, 300), (resumen.TITULO_CRUCES_PERDIDOS, 300),
                      (resumen.TITULO_CORRECCIONES, 300)):
        cuerpo = cuerpo_de(texto, titulo, n)
        assert re.search(r"- … y \d+ más\n", cuerpo) and "estado/proyectos.csv" not in cuerpo, titulo
    nuevos_cuerpo = cuerpo_de(texto, "Proyectos nuevos", 300)  # esta lista sí está en el estado
    assert re.search(r"- … y \d+ más \(están en estado/proyectos.csv\)", nuevos_cuerpo)


def test_correcciones_y_cruces_tienen_su_propio_limite_cuando_el_resumen_se_acorta():
    """Con un resumen enorme el tope de las listas de "nuevos" baja a 5, pero lo que la dueña debe
    revisar (correcciones y cruces) no baja de MIN_REVISION."""
    muchos = [f"P{n:04d}" for n in range(1, 3000)]
    nuevos = {"nuevos": muchos, "retirados": [], "cambios_estado": [], "posibles_renombres": []}
    cruces = [cruce(f"P{n:04d}", f"Nombre {n}") for n in range(1, 31)]
    texto = armar([reg(n) for n in range(1, 3000)], cmp=nuevos, cruces_nuevos=cruces)
    cuerpo = cuerpo_de(texto, resumen.TITULO_CRUCES_NUEVOS, 30)
    assert cuerpo.count("\n- ") >= resumen.MIN_REVISION


# --- capacidades distintas (mapa frente a registro) --------------------------------------------

DISTINTAS = [("P0001", "BESS Las Salinas", 800.0, 200.0, 4.0),
             ("P0002", "BESS Copihue Nuevo", 100.0, 80.0, 1.25)]


def test_sin_capacidades_distintas_no_hay_seccion():
    texto = armar([reg(1)], capacidades_distintas=[], capacidades_confirmadas=[],
                  capacidades_por_corregir=[])
    assert resumen.TITULO_DISTINTAS not in texto
    assert texto == armar([reg(1)])


def test_resumen_lista_capacidades_distintas_y_no_sale_vacia():
    texto = armar([reg(1, "BESS Las Salinas"), reg(2, "BESS Copihue Nuevo")],
                  capacidades_distintas=DISTINTAS)
    assert "## Capacidades distintas (mapa frente a registro) (2)" in texto
    cuerpo = cuerpo_de(texto, resumen.TITULO_DISTINTAS, 2)
    salinas, copihue = [l for l in cuerpo.splitlines() if l.startswith("- ")]
    for esperado in ("P0001 BESS Las Salinas", "mapa 800 MWh", "registro 200 MWh", "razón 4,0"):
        assert esperado in salinas, esperado
    for esperado in ("P0002 BESS Copihue Nuevo", "mapa 100 MWh", "registro 80 MWh", "razón 1,25"):
        assert esperado in copihue, esperado
    assert texto.index("## Proyectos grandes sin proveedor") < texto.index(
        f"## {resumen.TITULO_DISTINTAS}") < texto.index("## Avisos de los datos")
    assert "confirmadas por la persona dueña" not in texto


def test_confirmadas_tienen_su_linea_y_no_se_listan_como_distintas():
    texto = armar([reg(1, "BESS Las Salinas"), reg(2, "BESS Copihue Nuevo")],
                  capacidades_distintas=[DISTINTAS[1]],
                  capacidades_confirmadas=[("P0001", "BESS Las Salinas", 200.0, 800.0)],
                  capacidades_por_corregir=[("P0003", "BESS Otro", 100.0, 80.0, 80.0)])
    cuerpo = cuerpo_de(texto, resumen.TITULO_DISTINTAS, 2)
    assert cuerpo.count("P0001 BESS Las Salinas") == 1
    linea = next(l for l in cuerpo.splitlines() if "P0001" in l)
    assert "registro 200 MWh" in linea and "confirmado 800 MWh" in linea
    assert "confirmadas por la persona dueña (el mapa es correcto)" in cuerpo
    assert cuerpo.index("P0002") < cuerpo.index("confirmadas por la persona dueña")
    assert "razón" not in linea  # no es una capacidad distinta pendiente
    falta = next(l for l in cuerpo.splitlines() if "P0003" in l)
    assert "confirmada, falta corregir" in cuerpo and "`corregir-capacidad`" in cuerpo
    for esperado in ("mapa 100 MWh", "registro 80 MWh", "confirmado 80 MWh"):
        assert esperado in falta, esperado


def test_solo_confirmadas_imprime_la_seccion_sin_numero_ni_introduccion_ni_ninguno():
    texto = armar([reg(1)], capacidades_confirmadas=[("P0001", "BESS Las Salinas", 200.0, 800.0)])
    cuerpo = texto.split(f"## {resumen.TITULO_DISTINTAS}\n")[1].split("\n## ")[0]
    assert f"## {resumen.TITULO_DISTINTAS} (" not in texto  # nada que necesite acción: sin (N)
    assert "Ninguno" not in cuerpo and "MWh del mapa frente al del registro" not in cuerpo
    assert "P0001 BESS Las Salinas" in cuerpo and "el mapa es correcto" in cuerpo


def test_el_numero_de_la_seccion_cuenta_solo_lo_que_pide_accion():
    texto = armar([reg(1)], capacidades_distintas=DISTINTAS,
                  capacidades_confirmadas=[("P0003", "BESS Tres", 200.0, 800.0)] * 3,
                  capacidades_por_corregir=[("P0004", "BESS Cuatro", 100.0, 80.0, 80.0)],
                  capacidades_dos_filas=[("P0005", "BESS Cinco", 800.0, (("A", 100.0), ("B", 810.0)))])
    assert f"## {resumen.TITULO_DISTINTAS} (4)" in texto


def test_dos_filas_del_registro_se_listan_sin_comparar_cifras():
    texto = armar([reg(1)], capacidades_dos_filas=[
        ("P0005", "BESS Cinco", 800.0, (("BESS Cinco", 100.0), ("Otro `x`", 810.0)))])
    cuerpo = cuerpo_de(texto, resumen.TITULO_DISTINTAS, 1)
    linea = next(l for l in cuerpo.splitlines() if "P0005" in l)
    for esperado in ("P0005 BESS Cinco", "mapa 800 MWh", "dos filas del registro", "«BESS Cinco» 100 MWh",
                     "«Otro \\`x\\`» 810 MWh", "sin comparar"):
        assert esperado in linea, esperado
    assert "razón" not in linea


def test_los_nombres_de_las_capacidades_distintas_se_escapan():
    texto = armar([reg(1)], capacidades_distintas=[("P0001", "Sal\n## Falso | `x`", 8.0, 2.0, 4.0)],
                  capacidades_confirmadas=[("P0002", "Con\n## Otro `y`", 2.0, 8.0)],
                  capacidades_por_corregir=[("P0003", "Per\n## Tres `z`", 8.0, 2.0, 2.0)])
    assert "\n## Falso" not in texto and "\n## Otro" not in texto and "\n## Tres" not in texto
    assert "\\`x\\`" in texto and "\\`y\\`" in texto and "\\`z\\`" in texto


def test_las_capacidades_distintas_respetan_el_tope_de_caracteres():
    muchas = [(f"P{n:04d}", f"BESS número {n} " + "x" * 200, 800.0, 200.0, 4.0)
              for n in range(1, 2000)]
    texto = armar([reg(1)], capacidades_distintas=muchas,
                  capacidades_confirmadas=[(d[0], d[1], 200.0, 800.0) for d in muchas],
                  capacidades_por_corregir=[(d[0], d[1], 800.0, 200.0, 200.0) for d in muchas])
    assert len(texto) < resumen.MAX_CARACTERES
    assert resumen.TITULO_DISTINTAS in texto
    assert "… y " in texto


def test_la_alerta_no_promete_que_no_se_escribio_ningun_archivo():
    """`registro.actualizar` escribe `datos/registro_ministerio.csv` antes de la publicación: la
    alerta solo promete que el dashboard anterior sigue vigente."""
    texto = resumen.texto_alerta(["algo falló"], HOY)
    assert "no escribió ningún archivo" not in texto
    assert "no actualizó el dashboard" in texto and "sigue vigente" in texto
    assert "datos/registro_ministerio.csv" in texto


# --- filas con cifras distintas a las del mapa --------------------------------------------------

def cifras(id_="P0001", **kw):
    from acera.datos import AvisoCifras
    base = dict(id_proyecto=id_, campo="bateria", valor="BYD", fuente_url="https://x/gran-teno",
                aviso="cifras de la fuente (939 MWh, 402 MWh) distintas de las del mapa "
                      "(200,0 MW, 800,0 MWh)", fecha="2026-11-30")
    return AvisoCifras(**{**base, **kw})


def test_sin_cifras_distintas_no_hay_seccion():
    assert resumen.TITULO_CIFRAS == "Filas con cifras distintas a las del mapa (revisar)"
    assert resumen.TITULO_CIFRAS not in armar([reg(1)])
    assert armar([reg(1)], cifras_distintas=[]) == armar([reg(1)])


def test_resumen_del_pr_lista_las_cifras_distintas():
    texto = armar([reg(1, "BESS Gran Teno")], cifras_distintas=[cifras()])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CIFRAS, 1)
    assert "P0001 BESS Gran Teno" in cuerpo and "BYD" in cuerpo and "bateria" in cuerpo
    assert "https://x/gran-teno" in cuerpo
    assert "cifras de la fuente (939 MWh, 402 MWh) distintas de las del mapa" in cuerpo
    # fuera de TITULOS, entre "Proyectos grandes sin proveedor" y "Avisos de los datos"
    assert resumen.TITULO_CIFRAS not in resumen.TITULOS
    assert texto.index("## Proyectos grandes sin proveedor") < texto.index(f"## {resumen.TITULO_CIFRAS}") \
        < texto.index("## Avisos de los datos")


def test_las_cifras_distintas_escapan_el_marcado_y_no_rompen_la_lista():
    texto = armar([reg(1, "BESS *Raro* [x]")], cifras_distintas=[
        cifras(valor="Foo_Bar <b>", aviso="línea uno\nlínea dos | `x`")])
    cuerpo = cuerpo_de(texto, resumen.TITULO_CIFRAS, 1)
    assert "\\*Raro\\*" in cuerpo and "Foo\\_Bar \\<b\\>" in cuerpo and "\\`x\\`" in cuerpo
    assert "línea uno línea dos" in cuerpo


def test_las_cifras_distintas_respetan_el_tope_de_caracteres_y_tienen_limite_propio():
    muchas = [cifras(f"P{n:04d}", aviso="cifras " + "x" * 400) for n in range(1, 2000)]
    texto = armar([reg(1)], cifras_distintas=muchas)
    assert len(texto) < resumen.MAX_CARACTERES
    cuerpo = cuerpo_de(texto, resumen.TITULO_CIFRAS, 1999)
    assert cuerpo.count("\n- P") >= resumen.MIN_REVISION - 1 and re.search(r"- … y \d+ más\n", cuerpo)
    assert "estado/proyectos.csv" not in cuerpo


def test_resumen_lista_deducidos():
    d = dato(valor="Sungrow", tipo="deducido", url="https://x/nota-deducida",
             cita="Sungrow suministrará las baterías del proyecto", campo="bateria")
    texto = armar([reg(1, "BESS Gran Teno")], deducidos=[d])
    assert resumen.TITULO_DEDUCIDOS == "Deducidos del titular (revisar)"
    cuerpo = cuerpo_de(texto, resumen.TITULO_DEDUCIDOS, 1)
    assert "P0001 BESS Gran Teno" in cuerpo and "bateria" in cuerpo and "Sungrow" in cuerpo
    assert "https://x/nota-deducida" in cuerpo
    assert "Sungrow suministrará las baterías del proyecto" in cuerpo
    assert texto.index(f"## {resumen.TITULO_DEDUCIDOS}") < texto.index("## Muestra para auditar")
    assert resumen.TITULO_DEDUCIDOS not in resumen.TITULOS


def test_resumen_sin_deducidos_no_imprime_la_seccion():
    assert resumen.TITULO_DEDUCIDOS not in armar([reg(1)])
    assert armar([reg(1)], deducidos=[]) == armar([reg(1)])


def test_resumen_deducidos_respetan_el_tope_de_caracteres():
    muchos = [dato(f"P{n:04d}", url=f"https://x/{n}", tipo="deducido", cita="c" * 400)
              for n in range(1, 201)]
    texto = armar([reg(1)], deducidos=muchos)
    assert len(texto) < resumen.MAX_CARACTERES
    assert f"## {resumen.TITULO_DEDUCIDOS}" in texto


def test_resumen_lista_candidatos_por_orden_de_la_duena():
    d = dato(valor="Sungrow", tipo="candidato", url="https://x/lista",
             cita="Sungrow suministrará las baterías de los proyectos A y B", campo="bateria")
    texto = armar([reg(1, "BESS Gran Teno")], candidatos=[d])
    assert resumen.TITULO_CANDIDATOS == "Candidatos por orden de la dueña (revisar)"
    plantilla = (Path(__file__).resolve().parent.parent / "docs" / "PR-plantilla.md").read_text(
        encoding="utf-8")
    assert f"## {resumen.TITULO_CANDIDATOS}" in plantilla
    cuerpo = cuerpo_de(texto, resumen.TITULO_CANDIDATOS, 1)
    assert "P0001 BESS Gran Teno" in cuerpo and "bateria" in cuerpo and "Sungrow" in cuerpo
    assert "https://x/lista" in cuerpo and "proyectos A y B" in cuerpo
    assert texto.index(f"## {resumen.TITULO_CANDIDATOS}") < texto.index("## Muestra para auditar")
    assert resumen.TITULO_CANDIDATOS not in resumen.TITULOS
    assert resumen.TITULO_CANDIDATOS not in armar([reg(1)])
    assert armar([reg(1)], candidatos=[]) == armar([reg(1)])
