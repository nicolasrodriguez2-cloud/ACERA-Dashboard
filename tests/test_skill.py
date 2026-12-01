"""Guardas sobre el protocolo de investigación (skill), CLAUDE.md y los datos de partida."""
import csv
import json
import re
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
