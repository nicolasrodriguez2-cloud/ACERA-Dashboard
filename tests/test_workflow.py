"""Pruebas de texto sobre .github/workflows/mensual.yml (sin dependencia de YAML).

Aseguran las propiedades de seguridad de la Action: nunca escribe en `main`, nunca fusiona ni
aprueba, nunca fuerza un push, no ejecuta entradas no confiables y solo llama subcomandos
reales del CLI. Lo que depende de GitHub (permisos, creación del PR) no se puede probar aquí.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "mensual.yml"
CLI = REPO / "src" / "acera" / "cli.py"
CSV = "entrada/Mapa de Proyectos ACERA.csv"
ESCRITORES = {"detectar-csv": False, "mensual": True, "render-datos": True, "pruebas": False}


def texto() -> str:
    assert WORKFLOW.is_file(), f"falta {WORKFLOW.relative_to(REPO)}"
    return WORKFLOW.read_text(encoding="utf-8")


def sin_comentarios(t: str) -> str:
    return "\n".join(re.sub(r"(^|\s)#.*$", "", linea) for linea in t.splitlines())


def jobs() -> dict[str, str]:
    """Texto de cada job (sin comentarios), según la indentación de `jobs:`."""
    t = sin_comentarios(texto())
    _, _, resto = t.partition("\njobs:\n")
    partes = re.split(r"^  ([\w-]+):\s*$", resto, flags=re.M)
    return dict(zip(partes[1::2], partes[2::2]))


def bloques_run(t: str) -> list[str]:
    """Cuerpo de cada `run:` (en bloque `|` o en una sola línea), con las líneas continuadas
    con `\\` unidas."""
    salida = []
    lineas = sin_comentarios(t).splitlines()
    i = 0
    while i < len(lineas):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lineas[i])
        if not m:
            i += 1
            continue
        sangria, resto = len(m.group(1)), m.group(2)
        if resto in ("|", "|-", ">", ">-"):
            cuerpo = []
            i += 1
            while i < len(lineas) and (not lineas[i].strip()
                                       or len(lineas[i]) - len(lineas[i].lstrip()) > sangria):
                cuerpo.append(lineas[i].strip())
                i += 1
            salida.append("\n".join(cuerpo))
        else:
            salida.append(resto)
            i += 1
    return [re.sub(r"\\\n", " ", b) for b in salida]


def comandos(t: str) -> list[str]:
    return [linea for b in bloques_run(t) for linea in b.splitlines() if linea.strip()]


# --- disparadores ---------------------------------------------------------------------------


def test_disparadores():
    t = texto()
    on = re.search(r"^on:\n((?:[ ]+.*\n|\n)+)", t, flags=re.M).group(1)
    assert re.search(r"^  push:", on, flags=re.M) and re.search(r"^  pull_request:", on, flags=re.M)
    assert "branches:" in on and re.search(r"-\s*main\b", on)
    assert re.search(r"""-\s*["']?datos/\*\*["']?""", on)
    assert CSV in t  # el job de main solo actúa si cambió este archivo
    assert "pull_request_target" not in sin_comentarios(t)


def test_solo_main_con_el_csv_dispara_el_flujo_mensual():
    j = jobs()
    assert set(j) == set(ESCRITORES), set(j)
    detectar = j["detectar-csv"]
    assert "refs/heads/main" in detectar and CSV in detectar
    assert "git diff" in detectar
    mensual = j["mensual"]
    assert re.search(r"needs:\s*(\[\s*)?detectar-csv", mensual)
    assert "needs.detectar-csv.outputs.cambio == 'true'" in mensual


def test_render_solo_en_ramas_datos_y_sin_bucle():
    render = jobs()["render-datos"]
    assert "startsWith(github.ref, 'refs/heads/datos/')" in render
    assert re.search(r"!startsWith\(github\.event\.head_commit\.message, 'chore\(auto\):'\)",
                     render)
    assert "chore(auto):" in jobs()["mensual"]  # los commits de la Action llevan la marca
    assert re.search(r"-m acera\.cli render\b", render)


def test_prueba_en_pull_request_y_push():
    p = jobs()["pruebas"]
    assert "PYTHONPATH=src python3 -m pytest -q" in p
    assert "python-version: '3.13'" in p or 'python-version: "3.13"' in p
    assert "node-version: 22" in p or "node-version: '22'" in p
    assert "pip install pytest" in p and "poppler-utils" in p
    assert "playwright install --with-deps chromium" in p
    assert "npm install --no-save playwright" in p


# --- nunca escribe en main, nunca fusiona, nunca fuerza ------------------------------------


def test_sin_push_a_main():
    pushes = [c for c in comandos(texto()) if "git push" in c]
    assert pushes, "debe haber al menos un git push (a la rama datos/)"
    for c in pushes:
        assert not re.search(r"(^|[\s:/])main\b", c.split("git push", 1)[1]), c
        assert "refs/heads/main" not in c and "HEAD:main" not in c, c
        assert re.search(r'"?\$\{?RAMA\}?"?\s*$', c.strip()) or "refs/heads/$RAMA" in c, c
    t = sin_comentarios(texto())
    assert "refs/heads/main" in t  # solo en condiciones `if:` de lectura
    for c in comandos(texto()):
        assert not re.search(r"git (checkout|switch)\s+(-\S+\s+)*main\b", c), c


def test_sin_force_ni_recrear_ramas():
    for c in comandos(texto()):
        if "git push" in c:
            assert not re.search(r"\s(-f|--force\S*|--mirror|--delete|-d)(\s|$)", c), c
            assert not re.search(r"\s\+\S", c.split("git push", 1)[1]), c  # refspec forzado
            assert not re.search(r"\s:\S", c.split("git push", 1)[1]), c  # borrado de rama
        assert not re.search(r"git (checkout|switch)\s+(-B|-C|--force|-f)\b", c), c
        assert not re.search(r"git branch\s+(-f|-D|-M|--force)", c), c
        assert not re.search(r"git (reset|rebase|merge|cherry-pick)\b", c), c
        assert "--force" not in c, c


def test_la_rama_existente_solo_recibe_entrada_de_main():
    m = jobs()["mensual"]
    assert 'git checkout origin/main -- entrada/' in m
    assert re.search(r'git checkout --no-track -b "\$RAMA" origin/main', m)  # solo si no existe
    assert re.search(r'git checkout --track "origin/\$RAMA"', m)


def test_sin_fusion_ni_aprobacion():
    t = sin_comentarios(texto())
    assert not re.search(r"gh\s+pr\s+(merge|review|ready)", t)
    assert not re.search(r"gh\s+api\b", t)
    for prohibido in ("--auto", "--admin", "--approve", "enable-auto-merge", "enableAutoMerge",
                      "automerge", "auto-merge"):
        assert prohibido not in t, prohibido
    assert "gh pr create" in t and "gh pr edit" in t and "--body-file" in t
    assert "--base main" in t


# --- CLI --------------------------------------------------------------------------------------


def subcomandos_reales() -> set[str]:
    return set(re.findall(r'add_parser\("([\w-]+)"', CLI.read_text(encoding="utf-8")))


def test_pasos_usan_comandos_del_cli_que_existen():
    reales = subcomandos_reales()
    assert {"validar", "procesar", "render"} <= reales
    usados = re.findall(r"python3? -m acera\.cli\s+([\w-]+)", sin_comentarios(texto()))
    assert {"validar", "procesar", "render"} <= set(usados)
    for cmd in usados:
        assert cmd in reales, cmd


def test_pythonpath_donde_corre_el_cli():
    for c in comandos(texto()):
        for modulo in ("-m acera.cli", "-m pytest"):
            if modulo in c:
                assert re.search(r"(^|[\s;|&(])PYTHONPATH=src\s+python3 " + re.escape(modulo), c), c


def test_flags_del_cli_existen():
    fuente = CLI.read_text(encoding="utf-8")
    for flag in re.findall(r"(?<=\s)(--[a-z-]+)", "\n".join(
            c for c in comandos(texto()) if "-m acera.cli" in c)):
        assert f'"{flag}"' in fuente, flag


def test_diff_contra_main_y_ids_de_la_rama():
    m = jobs()["mensual"]
    assert re.search(r"path:\s*base\b", m) and re.search(r"ref:\s*main\b", m)
    assert re.search(r"procesar\b[^\n]*--base-diff base/estado\b", m)
    assert re.search(r'procesar\b[^\n]*--base-ids "\$IDS"', m)
    assert re.search(r'IDS=estado\b', m) and re.search(r'IDS=base/estado\b', m)
    assert re.search(r"validar\b[^\n]*--base-diff base/estado\b", m)
    assert re.search(r"--raiz\s+\"?\$RUNNER_TEMP/previo\"?\s+--solo-si-cambio", m)


def test_pruebas_node_usa_glob_no_directorio():
    ordenes = [c for c in comandos(texto()) if "node --test" in c]
    assert ordenes
    for c in ordenes:
        assert "node --test plantilla/tests/*.test.*" in c, c
        assert not re.search(r"node --test\s+plantilla/tests/?(\s|$)", c), c


# --- permisos, concurrencia, versiones, secretos ---------------------------------------------


def test_permisos_minimos():
    t = sin_comentarios(texto())
    cabecera = t.split("\njobs:\n")[0]
    assert re.search(r"^permissions:\n  contents: read\s*$", cabecera, flags=re.M)
    assert "contents: write" not in cabecera
    for nombre, cuerpo in jobs().items():
        assert re.search(r"^    permissions:\n", cuerpo, flags=re.M), nombre
        assert ("contents: write" in cuerpo) == ESCRITORES[nombre], nombre
        assert ("pull-requests: write" in cuerpo) == (nombre == "mensual"), nombre
        assert ("issues: write" in cuerpo) == (nombre == "mensual"), nombre
        assert "write-all" not in cuerpo and "permissions: write" not in cuerpo
    for nombre in ("detectar-csv", "pruebas"):
        assert "contents: read" in jobs()[nombre]


def test_concurrencia_y_trabajos_que_escriben_no_se_cancelan():
    for nombre in ("mensual", "render-datos"):
        c = jobs()[nombre]
        assert re.search(r"^    concurrency:\n\s+group: .*github\.ref", c, flags=re.M), nombre
        assert "cancel-in-progress: false" in c, nombre
    assert "concurrency:" in jobs()["pruebas"]


def test_acciones_fijadas_por_tag_mayor_y_sin_secretos():
    t = sin_comentarios(texto())
    usos = re.findall(r"^\s*-?\s*uses:\s*(\S+)\s*$", t, flags=re.M)
    assert usos
    for u in usos:
        assert re.fullmatch(r"actions/[\w-]+@v\d+", u), u
    assert "secrets." not in t
    assert "pull_request_target" not in t
    assert "workflow_run" not in t


def pasos(cuerpo: str) -> list[str]:
    return re.split(r"^      - ", cuerpo, flags=re.M)[1:]


def test_credenciales_del_checkout_solo_donde_se_escribe():
    for nombre, cuerpo in jobs().items():
        for paso in pasos(cuerpo):
            if "uses: actions/checkout@v4" in paso:
                valor = re.search(r"persist-credentials:\s*(\w+)", paso)
                assert valor, (nombre, paso)
                esperado = "true" if ESCRITORES[nombre] and "path: base" not in paso else "false"
                assert valor.group(1) == esperado, (nombre, paso)
    assert "fetch-depth: 0" in jobs()["mensual"]


def test_git_identidad_del_bot():
    for nombre in ("mensual", "render-datos"):
        c = jobs()[nombre]
        assert 'git config user.name "github-actions[bot]"' in c
        assert "41898282+github-actions[bot]@users.noreply.github.com" in c


# --- inyección --------------------------------------------------------------------------------

NO_CONFIABLES = ("github.event.head_commit", "github.head_ref", "github.ref_name",
                 "github.event.pull_request", "github.event.issue", "github.event.comment",
                 "github.event.pusher", "github.actor")


def test_run_sin_expresiones_de_contexto():
    """Nada de `${{ ... }}` dentro de `run:`: los valores llegan por `env:` y se usan como
    variables de shell entre comillas."""
    bloques = bloques_run(texto())
    assert bloques
    for b in bloques:
        assert "${{" not in b, b


def test_valores_no_confiables_solo_en_if_env_o_group():
    t = sin_comentarios(texto())
    for linea in t.splitlines():
        if any(ctx in linea for ctx in NO_CONFIABLES):
            assert re.match(r"\s*(-\s+)?(if:|group:|[A-Z_]+:)", linea), linea
    for expr in re.findall(r"\$\{\{\s*([^}]*?)\s*\}\}", t):
        assert expr.split(".")[0] in {"github", "needs", "steps"}, expr
        assert not expr.startswith("secrets"), expr


def test_las_alertas_no_se_imprimen_sin_sanear():
    """El stdout del CLI puede traer texto del CSV: va a un archivo (cuerpo del Issue); si se
    muestra en el log se neutralizan los comandos de workflow (`::`)."""
    for c in comandos(texto()):
        if "-m acera.cli validar" in c or "-m acera.cli procesar" in c:
            assert ">" in c and "$RUNNER_TEMP" in c, c
    assert "s/::/: :/g" in texto()
