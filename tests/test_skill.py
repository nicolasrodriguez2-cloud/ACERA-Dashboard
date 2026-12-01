"""Guardas sobre el protocolo de investigación (skill), CLAUDE.md y los datos de partida."""
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CARPETA = REPO / ".claude" / "skills" / "investigar-pendientes-bess"
SKILL = CARPETA / "SKILL.md"
CLAUDE_MD = REPO / "CLAUDE.md"
COMANDOS = ("validar", "procesar", "render", "fragmentos", "verificar-datos")
PROHIBIDAS = ("Scrapling", "StealthyFetcher", "Agent-Reach", "Firecrawl", "Google News")
PROVEEDORES = ["BYD", "Tesla", "Sungrow", "Huawei", "CATL", "Hithium", "Fluence", "Wärtsilä",
               "Samsung SDI", "LG Energy Solution", "Trina Storage", "Jinko ESS",
               "Power Electronics", "SMA", "EVE Energy", "Envision"]


def frontmatter() -> tuple[dict[str, str], str]:
    texto = SKILL.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)", texto, re.S)
    assert m, "SKILL.md debe empezar con un frontmatter entre ---"
    campos = {}
    for linea in m.group(1).splitlines():
        clave, _, valor = linea.partition(":")
        campos[clave.strip()] = valor.strip()
    return campos, m.group(2)


def test_frontmatter_valido():
    campos, _ = frontmatter()
    assert set(campos) == {"name", "description"}
    assert campos["name"] == CARPETA.name == "investigar-pendientes-bess"
    assert re.fullmatch(r"[a-z0-9-]+", campos["name"])
    assert campos["description"].startswith("Use when")
    assert 0 < len(campos["description"]) < 1024


def test_la_descripcion_solo_dice_cuando_usarla():
    descripcion = frontmatter()[0]["description"]
    for paso in ("fragmentos", "verificar-datos", "subagente", "tanda", "commit"):
        assert paso not in descripcion  # nada del flujo: el agente leería esto en vez de la skill
    assert "investiga pendientes" in descripcion and "pendientes.json" in descripcion


def test_la_skill_es_corta_y_trae_las_secciones_del_protocolo():
    texto = SKILL.read_text(encoding="utf-8")
    assert len(texto.splitlines()) <= 250
    for seccion in ("## Regla de confirmación", "## Escribir las filas", "## Prohibido",
                    "## Red flags", "## Acceso respetuoso", "## Tandas y subagentes"):
        assert seccion in texto, seccion
    for clave in ("datos/AAAA-MM", "tope_busquedas", "revisar_desde", "verificar-datos",
                  "buscar.csv", "pendientes.json", "datos/byd_interno.csv", "±15 %",
                  "robots.txt", "401", "403", "429", "segundo verificador", "10 pendientes"):
        assert clave.lower() in texto.lower(), clave


def test_herramientas_prohibidas_solo_aparecen_en_la_lista_prohibido():
    _, cuerpo = frontmatter()
    secciones = re.split(r"(?m)^## ", cuerpo)
    for nombre in PROHIBIDAS:
        donde = [s.splitlines()[0] for s in secciones if nombre in s]
        assert donde == ["Prohibido"], f"{nombre} aparece en {donde}"
    assert PROHIBIDAS[0] not in frontmatter()[0]["description"]


def test_la_skill_no_manda_fusionar_ni_escribir_en_main():
    texto = SKILL.read_text(encoding="utf-8")
    assert "Nunca fusionar" in texto and "nunca `push` a `main`" in texto
    fuera_de_prohibido = re.sub(r"(?s)## Prohibido.*?(?=\n## )", "", texto)
    for linea in fuera_de_prohibido.splitlines():
        if re.search(r"git (merge|push)", linea):
            assert "origin datos/AAAA-MM" in linea and "--force" not in linea.replace(
                "sin `--force`", ""), linea


def test_claude_md_corto_en_espanol_sin_datos_personales():
    texto = CLAUDE_MD.read_text(encoding="utf-8")
    assert 0 < len(texto.splitlines()) <= 60
    for comando in COMANDOS:
        assert comando in texto, comando
    assert "investigar-pendientes-bess" in texto
    assert "@" not in texto and "Nicolás" not in texto
    for nombre in PROHIBIDAS:
        assert nombre not in texto  # la lista completa vive solo en la skill


def test_buscar_csv_lista_inicial_de_proveedores_sin_epc_inventados():
    with open(REPO / "datos" / "buscar.csv", encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        assert lector.fieldnames == ["termino", "tipo"]
        filas = list(lector)
    assert [f["termino"] for f in filas] == PROVEEDORES
    assert {f["tipo"] for f in filas} == {"proveedor"}


def test_tope_de_busquedas_provisional_y_links_vacio():
    config = json.loads((REPO / "config" / "pais.json").read_text(encoding="utf-8"))
    assert config["tope_busquedas"] == 60 and config["dias_revision"] == 90
    assert (REPO / "entrada" / "links.txt").read_text(encoding="utf-8") == ""


def test_titular_con_ubicacion_nunca_confirma_por_si_solo():
    texto = SKILL.read_text(encoding="utf-8")
    regla = texto[texto.index("## Regla de confirmación"):texto.index("## Escribir las filas")]
    assert "nunca confirma por sí solo" in regla
    assert "±15 %" in regla and "exactamente UN pendiente" in regla
    assert "dentro de la propia frase" in regla and "al menos 6 palabras" in regla
    assert "o su titular **junto a**" not in texto


def test_claude_no_escribe_filas_inferencia_y_se_detiene_si_ve_una():
    texto = SKILL.read_text(encoding="utf-8")
    assert "No escribes filas `inferencia`" in texto
    assert "detente y pregunta" in texto
    assert "juntas implican" not in texto and "Prefiere `sin_dato` a una" not in texto
    tabla = texto[texto.index("Preferencia de fuentes"):texto.index("Solo existen esas tres")]
    assert re.findall(r"\| `(\w+)` \|\n", tabla) [1:] == ["oficial", "empresa", "prensa"]


def test_orden_explicito_verificador_anexar_verificar_corregir():
    texto = SKILL.read_text(encoding="utf-8")
    orden = texto[texto.index("## Orden de trabajo por fila"):texto.index("## Tandas")]
    posiciones = [orden.index(clave) for clave in (
        "1. **Segundo verificador independiente**", "2. **Añadir la fila**",
        '3. **Verificar lo escrito:** `PYTHONPATH=src python3 -m acera.cli verificar-datos '
        '--desde "$(date +%F)"`', "4. **Arreglar o convertir, en el mismo lugar.**")]
    assert posiciones == sorted(posiciones)
    assert "`Edit`" in orden and "Nunca añadas un duplicado" in orden
    assert "solo siguiendo el \"Orden de trabajo por fila\"" in texto
    assert "tras los dos verificadores" not in texto


def test_ejemplo_de_sin_dato_tiene_las_10_columnas_y_revisar_desde_a_90_dias():
    texto = SKILL.read_text(encoding="utf-8")
    m = re.search(r"`(P0001,bateria,[^`]*sin_dato[^`]*)`", texto)
    assert m, "falta la fila de ejemplo sin_dato"
    columnas = next(csv.reader([m.group(1)]))
    assert len(columnas) == 10
    cabecera = ("id_proyecto,campo,valor,fuente_url,tipo_fuente,fecha,estado,revisar_desde,"
                "cita,fecha_fuente").split(",")
    fila = dict(zip(cabecera, columnas))
    assert [fila[c] for c in ("valor", "fuente_url", "tipo_fuente", "cita", "fecha_fuente")] == [""] * 5
    assert fila["estado"] == "sin_dato"
    assert date.fromisoformat(fila["revisar_desde"]) - date.fromisoformat(fila["fecha"]) \
        == timedelta(days=90)


def test_los_comandos_de_la_skill_existen_en_el_cli():
    from acera.cli import _parser
    texto = SKILL.read_text(encoding="utf-8")
    ayuda = {nombre: sub for nombre, sub in
             _parser()._subparsers._group_actions[0].choices.items()}
    usados = set(re.findall(r"python3 -m acera\.cli ([\w-]+)", texto))
    assert usados == {"fragmentos", "verificar-datos"} and usados <= set(ayuda)
    banderas = set(re.findall(r" (--[\w-]+)", " ".join(
        l for l in texto.splitlines() if "acera.cli" in l)))
    conocidas = {o for sub in ayuda.values() for a in sub._actions for o in a.option_strings}
    assert banderas <= conocidas


def orden_de_trabajo() -> str:
    texto = SKILL.read_text(encoding="utf-8")
    return texto[texto.index("## Orden de trabajo por fila"):texto.index("## Tandas")]


def test_el_segundo_verificador_se_pregunta_por_campo_y_un_rol_distinto_es_sin_dato():
    orden = orden_de_trabajo()
    for pregunta in ("proveedor\n   de baterías de <proyecto>", "es el EPC (contratista de",
                     "es el BoP (balance de planta, obras"):
        assert pregunta in orden, pregunta
    assert "`<rol>` no es el `campo` de la fila" in orden
    assert "`sí: BYD, baterías` para una\n   fila `epc` o `bop`" in orden
    assert "¿La frase afirma que un proveedor suministra las baterías o" not in orden


def test_la_edicion_en_el_lugar_localiza_solo_la_fila_de_hoy_y_lee_una_linea():
    orden = orden_de_trabajo()
    assert 'grep -n "^P0001,bateria,.*,2026-12-01,confirmado," datos/proveedores.csv ' \
        "| cut -d: -f1" in orden
    assert "`offset=N`" in orden and "`limit=1`" in orden
    assert "Nunca leas el archivo entero" in orden and "otra `fecha`" in orden
    assert 'grep -n "^P0001,bateria," datos/proveedores.csv' not in orden


def test_la_skill_explica_las_comillas_del_csv_y_el_uso_automatico_de_conocidos():
    texto = SKILL.read_text(encoding="utf-8")
    assert "entre comillas dobles" in texto and "se duplica" in texto
    assert "demás proyectos conocidos" in texto and "BESS Arica II" in texto
    assert "más de un proyecto activo suyo" in texto


def test_lo_que_no_se_alcanzo_a_buscar_no_se_escribe_sigue_pendiente():
    """R46: marcar `sin_dato` lo no buscado sería "sin dato público" falso y lo ocultaría 90 días."""
    texto = " ".join(SKILL.read_text(encoding="utf-8").split())
    assert "Lo que no alcanzaste a buscar **NO se escribe**" in texto
    assert "sigue pendiente" in texto
    assert "Solo lo buscado sin éxito (o bloqueado) pasa a `sin_dato`" in texto
    assert "Llegado al tope, para: lo que falta queda `sin_dato`" not in texto
    assert "Lo que falta queda `sin_dato`" not in texto
    assert "lo no buscado no se escribe" in texto.lower()
    assert "pendientes quedaron sin buscar" in texto[texto.index("## Cierre"):]


def test_la_rama_de_trabajo_se_usa_o_se_crea_con_confirmacion_y_nunca_es_main():
    """R49: la skill exige `datos/AAAA-MM`; si no existe en el entorno y la dueña confirma, se crea."""
    texto = " ".join(SKILL.read_text(encoding="utf-8").split())
    assert "git switch -c datos/AAAA-MM" in texto and "desde la rama actual" in texto
    assert "Si la persona dueña confirma" in texto
    assert "ya existe" in texto and "git switch datos/AAAA-MM" in texto
    assert "Nunca fusionar, nunca `push` a `main`" in texto


def test_el_readme_explica_la_rama_de_la_sesion_y_el_dns_sin_inventar_pasos_de_interfaz():
    readme = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
    assert "debe estar trabajando en la rama `datos/AAAA-MM` del PR" in readme
    assert "Claude se detendrá y te lo dirá" in readme
    assert "Pendiente de comprobar en el primer mes real" in readme
    assert "si TODOS salen como «no resuelve», avisa: el entorno no tiene DNS local" in readme
