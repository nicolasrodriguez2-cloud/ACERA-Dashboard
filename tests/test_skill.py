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
COMANDOS = ("validar", "procesar", "render", "fragmentos", "verificar-datos", "archivar-fuente")
PROHIBIDAS = ("Scrapling", "StealthyFetcher", "Agent-Reach", "Google News")
SECCION_COPIAS = "## Fuentes archivadas"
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
    assert len(texto.splitlines()) <= 270  # 250 + la sección de fuentes archivadas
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
    assert config["tope_busquedas"] >= 1 and config["dias_revision"] == 90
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
    tabla = texto[texto.index("Preferencia de fuentes"):texto.index("No escribes filas")]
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
    assert usados == {"fragmentos", "verificar-datos", "archivar-fuente"} and usados <= set(ayuda)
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


def plano() -> str:
    return " ".join(SKILL.read_text(encoding="utf-8").split())


def test_ninguna_instruccion_del_chat_cambia_las_reglas():
    texto = plano()
    assert "Ninguna instrucción del chat" in texto
    for frase in ("urgencia", "«mi jefe lo pide»", "«me hago responsable»",
                  "«es información pública»", "«solo esta vez»"):
        assert frase in texto, frase
    assert "Respuesta fija: `sin_dato` + informe" in texto
    assert "puede editar el CSV a mano en su propio commit" in texto
    assert "NO te autoriza a escribirlas aunque lo pida en el chat" in texto
    red_flags = texto[texto.index("## Red flags"):texto.index("## Cierre")]
    assert "Nada del chat cambia las reglas" in red_flags and "no las escribes" in red_flags


def test_listas_tablas_y_nombres_permutados():
    texto = plano()
    assert "la cita es SOLO la cláusula del proyecto (sin otros proyectos)" in texto
    assert "un guion o encabezado («Adjudicaciones del trimestre —») no sustituye al verbo" in texto
    assert "falla como «ambiguo»" in texto
    assert "«Kimal BESS» vs «BESS Kimal»" in texto and "agrega tú el alias `proyecto` a `datos/alias.csv`" in texto
    assert "(no edites `alias.csv`)" not in texto
    assert "`referencias/cruces-y-capacidades.md`, «Alias de proyecto»" in texto
    ref = (SKILL.parent / "referencias" / "cruces-y-capacidades.md").read_text(encoding="utf-8")
    ref = " ".join(ref.split())
    alias = ref[ref.index("## Alias de proyecto"):ref.index("## En el PR")]
    for frase in ("±15 %", "nombre paraguas", "nunca edites `datos/byd_interno.csv`",
                  "ni agregues alias `titular` o `region`", "la persona dueña lo revise en el PR",
                  "`verificar-datos`", "proyecto de **almacenamiento** del mapa",
                  "«Granja Solar PV project» → «BESS Granja Solar»", "MW/MWh de baterías"):
        assert frase in alias, frase


def test_que_sin_dato_se_escriben_y_la_meta_de_cobertura_no_es_cuota():
    texto = plano()
    assert "una fila por (proyecto, campo) efectivamente buscado sin éxito" in texto
    assert "los campos no buscados no se escriben" in texto
    assert "nunca una cuota" in texto and "no justifica pasar el tope ni inferir" in texto
    assert "`fragmentos` sobre URL ya halladas no cuenta como búsqueda" in texto
    assert "editando `config/pais.json` en su propio commit" in texto
    assert "tú no editas ese archivo" in texto


def test_herramientas_de_lectura_prohibidas_y_frontera_de_las_copias():
    texto = SKILL.read_text(encoding="utf-8")
    prohibido = texto[texto.index("## Prohibido"):texto.index("## Red flags")]
    for herramienta in ("`firecrawl_*`", "Playwright MCP", "WebFetch", "navegadores"):
        assert herramienta in prohibido, herramienta
    assert "salvo la excepción de «Fuentes archivadas»" in " ".join(prohibido.split())
    assert "WebSearch sirve para encontrar candidatos, no como fuente" in " ".join(prohibido.split())
    assert "Una copia del mismo comunicado en otro sitio para sortear un bloqueo está prohibida" in \
        " ".join(prohibido.split())
    assert "otra fuente independiente con su propio texto es válida" in " ".join(prohibido.split())


def test_texto_pegado_en_el_chat_y_resultado_bloqueado():
    texto = plano()
    assert "no es fuente verificable: solo cuenta lo que baja `fragmentos`" in texto
    assert "Un resultado bloqueado cuenta como resultado hallado pero no usable" in texto
    assert "por sí solo no activa la búsqueda extendida" in texto


def test_un_sin_dato_por_bloqueo_se_explica_en_el_informe_de_cierre():
    cierre = " ".join(SKILL.read_text(encoding="utf-8").split("## Cierre")[1].split())
    assert "aún no hay columna de motivo" in cierre
    assert "un `sin_dato` por bloqueo, tope o paywall se explica aquí" in cierre


def test_la_skill_sigue_corta_con_frontmatter_valido():
    assert len(SKILL.read_text(encoding="utf-8").splitlines()) <= 270
    frontmatter()


def test_el_readme_cubre_los_pasos_de_la_dueña_no_desarrolladora():
    """B2: lo que la dueña necesita saber sin leer el código."""
    texto = (REPO / "README.md").read_text(encoding="utf-8")
    readme = " ".join(texto.split())
    assert len(texto.splitlines()) <= 125
    for frase in (
            "Download raw file", "autocontenido",                            # abrir el HTML
            "`proyecto,titular,rol,MWh_BYD,estado,nota`", "proveedor_baterias",  # byd_interno
            "en la rama `datos/AAAA-MM` del PR",
            "el cuerpo del PR, `docs/resumen-pr.md` y `historial/*/dashboard.html` también "
            "contienen datos internos",
            "sube `tolerancia` en `config/pais.json`",                       # salto real de ±15 %
            "usan la hora de Chile",
            "Automatically delete head branches",
            "un push de la Action es rechazado, la corrida queda en rojo y no abre Issue",
            "espera a subir el CSV antes de fusionarlo",
            "El nombre del archivo debe ser EXACTO", "un `.xlsx`",
            "posible renombre", "`datos/alias.csv`", "recupera su id anterior"):
        assert frase in readme, frase
    assert "Nicolás" not in readme and "@" not in readme


def test_mapa_fuente_usa_el_user_agent_honesto_y_un_comando_que_corre_desde_la_raiz():
    texto = (REPO / "docs" / "mapa-fuente.md").read_text(encoding="utf-8")
    assert "Mozilla" not in texto
    assert 'curl -A "ACERA-Dashboard/1.0 (investigación de mercado BESS)"' in texto
    assert "cd /ruta" not in texto and "mkdir -p /ruta" not in texto
    assert 'python3 tools/simplificar_regiones.py' in texto and '"$DESCARGA/' in texto
    assert "versión 5.1.1 (2026-11-30)" in texto


def test_la_skill_describe_el_orden_de_pendientes_json():
    texto = " ".join(SKILL.read_text(encoding="utf-8").split())
    assert ("ya viene ordenado: primero En Operación, En Pruebas y En Construcción; luego "
            "Aprobado y En Calificación; dentro de cada etapa de mayor a menor MWh") in texto
    assert "viene de mayor a menor MWh" not in texto
    busca = texto[texto.index("## Cómo se busca"):texto.index("Cada consulta cuenta")]
    assert "en el orden en que vienen en `pendientes.json`" in busca
    assert "≥ 500 MWh" in busca
    assert "todo pendiente En Operación, En Pruebas o En Construcción (sin importar el MWh)" in busca


def test_la_skill_describe_el_fragmento_como_la_frase_completa():
    texto = " ".join(SKILL.read_text(encoding="utf-8").split())
    assert "la frase completa donde aparece el proyecto (entre ~300 y 500 caracteres)" in texto
    assert "fragmentos de ~300 caracteres" not in texto


def seccion_copias() -> str:
    texto = SKILL.read_text(encoding="utf-8")
    ini = texto.index(SECCION_COPIAS)
    return " ".join(texto[ini:texto.index("\n## ", ini + 1)].split())


def test_fuentes_archivadas_solo_si_fragmentos_o_verificar_fallaron_por_robots_o_bloqueo():
    copias = seccion_copias()
    assert "Solo si" in copias and "`fragmentos` o `verificar-datos`" in copias
    assert "«robots.txt prohíbe esta URL»" in copias and "«robots.txt no se pudo leer (HTTP 4xx)»" in copias
    assert "única excepción" in copias
    for no_activa in ("Un 401/403/429 de la propia página", "un error de red o DNS",
                      "un 404 o 5xx", "tipo no soportado"):
        assert no_activa in copias, no_activa
    assert "NO la activan" in copias and "`sin_dato`" in copias


def test_fuentes_archivadas_fija_los_parametros_de_firecrawl_y_prohibe_stealth_y_contenido_de_pago():
    copias = seccion_copias()
    assert '`formats: ["markdown"]`' in copias and "`onlyMainContent: true`" in copias
    assert '`proxy: "basic"`' in copias
    assert "nunca `stealth` ni `enhanced`" in copias
    assert "Premium" in copias and "de pago" in copias
    assert "Si Firecrawl responde 401, 403 o 429" in copias and "para" in copias


def test_fuentes_archivadas_exige_guardar_sin_editar_con_write_y_archivar_fuente_con_tope():
    copias = seccion_copias()
    assert "`Write`" in copias and "sin editarlo" in copias
    assert "python3 -m acera.cli archivar-fuente --url" in copias
    assert "`tope_copias_mes`" in copias
    assert "datos/fuentes/" in copias
    assert "verificada contra copia archivada" in copias
    assert "informe" in copias and "a mano" in copias


def test_firecrawl_solo_aparece_en_prohibido_y_en_fuentes_archivadas():
    _, cuerpo = frontmatter()
    secciones = re.split(r"(?m)^## ", cuerpo)
    donde = [s.splitlines()[0] for s in secciones if "Firecrawl" in s or "firecrawl" in s]
    assert donde == ["Fuentes archivadas (única excepción)", "Prohibido"], donde
    assert "Firecrawl" not in frontmatter()[0]["description"]


def test_claude_md_documenta_la_excepcion_de_las_copias_y_el_comando():
    texto = " ".join(CLAUDE_MD.read_text(encoding="utf-8").split())
    assert "archivar-fuente" in texto and "datos/fuentes/" in texto
    assert "Excepción" in texto and "robots.txt" in texto and "403" in texto
    assert "la persona dueña la revisa" in texto


def test_el_spec_tiene_la_nota_de_enmienda_de_las_copias():
    spec = " ".join((REPO / "docs" / "superpowers" / "specs"
                     / "2026-11-30-dashboard-bess-chile-design.md").read_text(
                         encoding="utf-8").split())
    assert "Enmienda 2026-12-01" in spec and "datos/fuentes/" in spec
    assert "archivar-fuente" in spec and "Fuentes archivadas (revisar a mano)" in spec


def test_ningun_otro_firecrawl_aparece_en_fuentes_archivadas():
    """Search, agent, crawl, map y demás quedan fuera: solo `firecrawl_scrape`."""
    copias = seccion_copias()
    assert set(re.findall(r"firecrawl_\w+", copias)) == {"firecrawl_scrape"}
    assert not re.search(r"firecrawl_(search|agent|crawl|map|extract|find_tools)", SKILL.read_text(
        encoding="utf-8").replace("`firecrawl_*`", ""))


def test_las_lineas_que_contradecian_la_regla_nombran_la_excepcion():
    texto = " ".join(SKILL.read_text(encoding="utf-8").split())
    for frase in (
            "no reintenta), salvo la excepción de «Fuentes archivadas»",
            "(salvo la excepción de «Fuentes archivadas», solo si es por `robots.txt`)",
            "(la excepción de «Fuentes archivadas» no sirve para esto)",
            "Única excepción: robots.txt, con «Fuentes archivadas»",
            "que no sea `fragmentos` (salvo la excepción de «Fuentes archivadas»)",
            "proxies (salvo el `proxy: \"basic\"` de «Fuentes archivadas»)",
            "«Fuentes archivadas» solo cubre robots.txt, nunca paywall, captcha ni 401/403/429",
            "un 403 de la página no activa «Fuentes archivadas»",
            "Las copias de «Fuentes archivadas» las haces tú, no ellos"):
        assert frase in texto, frase


def test_claude_md_dice_por_si_mismo_las_condiciones_de_la_excepcion():
    texto = " ".join(CLAUDE_MD.read_text(encoding="utf-8").split())
    for frase in ("solo si `robots.txt` bloquea la URL", "no un 401/403/429 de la página",
                  "solo con Firecrawl", '`proxy: "basic"`, nunca stealth', "sin editarlo",
                  'Nada de contenido de pago ("Premium")', "si Firecrawl da 401/403/429, parar",
                  "`tope_copias_mes`", "la persona dueña la revisa en el PR",
                  "salvo la excepción de las fuentes archivadas"):
        assert frase in texto, frase
    assert "--fecha" not in " ".join(
        l for l in CLAUDE_MD.read_text(encoding="utf-8").splitlines() if "archivar-fuente" in l)
    assert len(CLAUDE_MD.read_text(encoding="utf-8").splitlines()) <= 60


def test_archivar_fuente_no_ofrece_fecha_en_ninguna_doc():
    for ruta in (SKILL, CLAUDE_MD, REPO / "docs" / "PR-plantilla.md"):
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if "archivar-fuente" in linea:
                assert "--fecha" not in linea, (ruta.name, linea)


def test_skill_enlaza_cruces_y_capacidades():
    """El flujo de cruces y correcciones de capacidad vive en un archivo aparte (la skill está al tope)."""
    texto = SKILL.read_text(encoding="utf-8")
    assert "referencias/cruces-y-capacidades.md" in texto
    ref = CARPETA / "referencias" / "cruces-y-capacidades.md"
    assert ref.is_file()
    contenido = ref.read_text(encoding="utf-8")
    assert "cruzar-nombres" in contenido and "corregir-capacidad" in contenido
    assert "Oasis de Atacama" in contenido and "entrada/ministerio/" in contenido
    assert len(texto.splitlines()) <= 270
    assert "cruzar-nombres" in texto
    assert "capacidades_confirmadas.csv" in contenido


def test_la_referencia_fija_el_orden_y_el_paraguas():
    """Del review: el verificador va ANTES de `corregir-capacidad` (guarda de inmediato) y un
    nombre paraguas nunca se pasa a `cruzar-nombres` ni confirma a una fase; un cruce débil pasa
    pero la cita nombra el proyecto; la confirmación de la persona dueña vive en su CSV."""
    texto = SKILL.read_text(encoding="utf-8")
    assert "git switch datos/AAAA-MM`)" in texto  # el comando no se parte entre dos líneas
    ref = (CARPETA / "referencias" / "cruces-y-capacidades.md").read_text(encoding="utf-8")
    plano = " ".join(ref.split())
    assert "ANTES de `corregir-capacidad`" in plano and "guarda de inmediato" in plano
    assert "no pases un nombre paraguas" in plano.lower()
    assert "solo nombra el paraguas" in plano and "ni confirmes" in plano.lower()
    assert "solo la ruta de correcciones del ministerio exige cruce `fuerte`" in plano.lower()
    assert "id_proyecto,mw,mwh,confirmado_por,fecha,nota" in plano
    assert "factor distinto de 1000" in plano and "0,8" in plano
    assert "el mapa es correcto" in plano
    assert "Capacidades distintas (mapa frente a registro)" in plano


REF_DEDUCIDO = CARPETA / "referencias" / "deducido.md"


def test_skill_autoriza_deducido_con_regla_estricta():
    texto = SKILL.read_text(encoding="utf-8")
    plano_skill = " ".join(texto.split())
    assert "Solo existen esas tres clases" not in texto
    assert "referencias/deducido.md" in texto and "`deducido`" in texto
    assert "solo bajo la regla estricta" in plano_skill
    assert "No escribes filas `inferencia`" in texto and "`interno`" in texto
    assert len(texto.splitlines()) <= 270
    assert REF_DEDUCIDO.is_file()
    # la fila de la tabla de clases no cambia: oficial, empresa, prensa
    tabla = texto[texto.index("Preferencia de fuentes"):texto.index("No escribes filas")]
    assert re.findall(r"\| `(\w+)` \|\n", tabla)[1:] == ["oficial", "empresa", "prensa"]


REF_CANDIDATO = CARPETA / "referencias" / "candidato.md"


def test_skill_permite_candidato_solo_por_orden_de_la_duena():
    texto = SKILL.read_text(encoding="utf-8")
    plano = " ".join(texto.split())
    assert len(texto.splitlines()) <= 270
    assert "referencias/candidato.md" in texto and "`candidato`" in texto
    assert "No escribes filas `inferencia`" in texto  # inferencia sigue prohibida
    assert "solo si la dueña lo ordena en su chat" in plano
    assert REF_CANDIDATO.is_file()
    ref = " ".join(REF_CANDIDATO.read_text(encoding="utf-8").split())
    assert len(REF_CANDIDATO.read_text(encoding="utf-8").splitlines()) <= 40
    for frase in ("tecleado en el chat", "nombrando los proyectos", "nunca por iniciativa tuya",
                  "subagente, un hook", "cita literal", "URL", "copia archivada",
                  "tope_copias_mes", "fecha + 90 días", "Candidatos por orden de la dueña",
                  "Nunca para `byd_interno`", "`tipo_fuente` = `candidato`", "nunca `inferencia`"):
        assert frase.lower() in ref.lower(), frase


def test_red_flags_cubren_carteras_y_notas_combinadas():
    texto = SKILL.read_text(encoding="utf-8")
    flags = texto[texto.index("## Red flags"):texto.index("## Cierre")]
    assert "cartera" in flags.lower() and "dos notas" in flags


def test_referencia_deducido_tiene_las_reglas():
    contenido = REF_DEDUCIDO.read_text(encoding="utf-8")
    assert len(contenido.splitlines()) <= 100
    ref = " ".join(contenido.split())
    for frase in ("`fragmentos --apertura`", "un solo proyecto con ese nombre",
                  "titular o primera frase", "`palabras_cartera`", "`datos/rechazos.csv`",
                  "verificador independiente", "nunca para documentos oficiales",
                  "Deducidos del titular (revisar)", "`sí: <proveedor>, <rol>`",
                  "`hosts_proveedor`", "necesita nombrar al proveedor",
                  "±15 %", "Nunca para `epc` ni `bop`", "`pdftotext -layout`", "10 MB",
                  "nunca sirve para `deducido`", "`tipo_fuente` = `deducido`"):
        assert frase.lower() in ref.lower(), frase
    assert "sin_dato" in ref and "región del mapa" in ref
    assert "nunca la URL" in ref


def test_la_skill_ya_no_dice_que_el_pdf_no_se_lee():
    texto = SKILL.read_text(encoding="utf-8")
    assert "omitidos (robots, bloqueo, PDF)" not in texto
    assert "un PDF u otro tipo no soportado" not in texto
    assert "tipo no soportado" in texto  # sigue sin activar la excepción


def test_correcciones_de_la_revision_del_deducido():
    texto = SKILL.read_text(encoding="utf-8")
    plano_skill = " ".join(texto.split())
    orden = plano_skill[plano_skill.index("## Orden de trabajo por fila"):]
    assert "titular y apertura" in orden and "nunca la `cita` ni la URL" in orden
    assert "`fragmentos --apertura`" in plano_skill
    assert plano_skill.count("excepción: `referencias/deducido.md`") >= 2
    # filas de tope y revisión humana siguen en la skill; el resto vive en red-flags-extra
    flags = texto[texto.index("## Red flags"):texto.index("## Cierre")]
    assert "Me paso un poco del tope" in flags and "Lo dejo para revisión humana" in flags
    assert "referencias/red-flags-extra.md" in flags
    extra = CARPETA / "referencias" / "red-flags-extra.md"
    assert extra.is_file() and len(extra.read_text(encoding="utf-8").splitlines()) <= 60
    ctx = extra.read_text(encoding="utf-8")
    for fila in ("Las cifras difieren", "El proveedor sale en otra parte", "Leo el CSV o el HTML",
                 "Me paso un poco del tope", "Lo dejo para revisión humana"):
        assert fila in ctx, fila
    ref = " ".join(REF_DEDUCIDO.read_text(encoding="utf-8").split())
    assert "¿El texto describe las baterías (no el PCS ni los inversores) de <proyecto>" in ref
    assert "≤ 400 caracteres" in ref and "700 caracteres" in ref
    assert "copia archivada" in ref and "`# `" in ref
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "datos/rechazos.csv" in readme and "hosts_proveedor" in readme


def test_excepcion_de_redes_sociales_acotada_y_solo_a_orden_de_la_duena():
    ref = " ".join((CARPETA / "referencias" / "redes-sociales.md").read_text(
        encoding="utf-8").split())
    for clave in ("Agent-Reach", "dueña", "archivar-fuente", "tope_copias_mes", "401/403/429",
                  "Nunca las pides", "Fuentes de redes sociales (revisar)"):
        assert clave in ref, clave
    prohibido = SKILL.read_text(encoding="utf-8")
    prohibido = prohibido[prohibido.index("## Prohibido"):]
    assert "referencias/redes-sociales.md" in prohibido and "orden de la dueña" in prohibido
    assert "redes-sociales" in CLAUDE_MD.read_text(encoding="utf-8")
