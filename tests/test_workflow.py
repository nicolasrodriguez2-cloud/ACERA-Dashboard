"""Pruebas de texto sobre los workflows de .github/workflows/ (sin dependencia de YAML).

Aseguran las propiedades de seguridad de las Actions: nunca escriben en `main`, nunca fusionan ni
aprueban, nunca fuerzan un push, no ejecutan entradas no confiables y solo llaman subcomandos
reales del CLI. Lo que depende de GitHub (permisos reales, creación del PR) no se puede probar aquí.

Cada regla es una función `guarda_*(nombre, texto) -> list[str]` que devuelve las violaciones.
Las pruebas "reales" exigen que no haya ninguna en los archivos del repo; las pruebas de mutación
inyectan cada forma peligrosa en una copia del texto y exigen que la guarda la rechace, de modo
que una guarda vacía o demasiado estrecha hace fallar la suite.
"""
import re
import shlex
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DIR = REPO / ".github" / "workflows"
CLI = REPO / "src" / "acera" / "cli.py"
CSV = "entrada/Mapa de Proyectos ACERA.csv"
BOLETINES = "entrada/boletines/**"

# archivo -> (eventos, job que escribe en el repo, ¿puede abrir PR e Issues?)
ESPERADOS = {
    "mensual.yml": ({"push"}, True, True),
    "render.yml": ({"push"}, True, False),
    "pruebas.yml": ({"push", "pull_request"}, False, False),
}
ACCIONES_PERMITIDAS = {"actions/checkout", "actions/setup-python", "actions/setup-node"}
# Un `git push` solo puede ser `git push origin <RAMA|HEAD:refs/heads/RAMA>`.
PUSH_OK = re.compile(r"^(HEAD:refs/heads/)?\$RAMA$")
PUNTUACION = {";", "&&", "||", "|", "&", "(", ")", "<", ">", ";;", "<<", ">>", "|&", "&>"}


def leer_todos() -> dict[str, str]:
    assert DIR.is_dir(), "falta .github/workflows"
    return {p.name: p.read_text(encoding="utf-8")
            for p in sorted(list(DIR.glob("*.yml")) + list(DIR.glob("*.yaml")))}


def sin_comentarios(t: str) -> str:
    return "\n".join(re.sub(r"(^|\s)#.*$", "", linea) for linea in t.splitlines())


def jobs(t: str) -> dict[str, str]:
    """Texto de cada job (sin comentarios), según la indentación de `jobs:`."""
    _, _, resto = sin_comentarios(t).partition("\njobs:\n")
    partes = re.split(r"^  ([\w-]+):\s*$", resto, flags=re.M)
    return dict(zip(partes[1::2], partes[2::2]))


def bloques_run(t: str) -> list[str]:
    """Cuerpo de cada `run:` (escalar en bloque con cualquier indicador, o en una línea), con las
    líneas continuadas con `\\` unidas."""
    salida = []
    lineas = sin_comentarios(t).splitlines()
    i = 0
    while i < len(lineas):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lineas[i])
        if not m:
            i += 1
            continue
        sangria, resto = len(m.group(1)), m.group(2).strip()
        if re.fullmatch(r"[|>][+-]?\d?[+-]?", resto):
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


def segmentos(t: str) -> list[list[str]]:
    """Cada comando de shell de los `run:`, ya tokenizado y sin comillas (`;`, `&&`, `|`, `(`...
    separan comandos). Un comando que no se puede tokenizar se devuelve como ['<ilegible>', ...]."""
    salida = []
    for bloque in bloques_run(t):
        for linea in bloque.splitlines():
            try:
                lex = shlex.shlex(linea, posix=True, punctuation_chars=True)
                lex.whitespace_split = True
                lex.commenters = ""
                tokens = list(lex)
            except ValueError:
                salida.append(["<ilegible>", linea])
                continue
            actual: list[str] = []
            for tk in tokens:
                if tk and set(tk) <= set(";&|()<>"):
                    if actual:
                        salida.append(actual)
                    actual = []
                else:
                    actual.append(tk)
            if actual:
                salida.append(actual)
    return salida


def comandos(t: str) -> list[str]:
    return [linea for b in bloques_run(t) for linea in b.splitlines() if linea.strip()]


# --- guardas ------------------------------------------------------------------------------------


def guarda_push(nombre: str, t: str) -> list[str]:
    malas = []
    for seg in segmentos(t):
        if seg[0] == "<ilegible>":
            malas.append(f"línea ilegible: {seg[1]}")
        if "git" not in seg or "push" not in seg[seg.index("git"):]:
            continue
        args = seg[seg.index("push", seg.index("git")) + 1:]
        if any(a.startswith("-") for a in args):
            malas.append(f"git push con opciones: {seg}")
        elif len(args) < 2 or args[0] != "origin" or not all(PUSH_OK.match(a) for a in args[1:]):
            malas.append(f"git push fuera de la rama datos/AAAA-MM (RAMA): {seg}")
    for b in bloques_run(t):
        if "refs/heads/main" in b:
            malas.append("referencia a refs/heads/main dentro de un run")
    return malas


def guarda_git(nombre: str, t: str) -> list[str]:
    malas = []
    for seg in segmentos(t):
        if "git" not in seg:
            continue
        tokens = set(seg)
        if tokens & {"merge", "rebase", "reset", "cherry-pick", "revert", "pull", "am", "restore",
                     "stash", "filter-branch", "update-ref", "replace"}:
            malas.append(f"git destructivo o que mezcla ramas: {seg}")
        if tokens & {"checkout", "switch"}:
            if tokens & {"-B", "-C", "-f", "--force", "--orphan", "main", "refs/heads/main"}:
                malas.append(f"checkout/switch no permitido: {seg}")
        if "branch" in tokens and any(a.startswith("-") for a in seg):
            malas.append(f"git branch con opciones: {seg}")
        if "--force" in seg or "-f" in seg:
            malas.append(f"opción de fuerza: {seg}")
    return malas


GH_PERMITIDOS = {("pr", "list"), ("pr", "create"), ("pr", "edit"), ("pr", "comment"),
                 ("issue", "list"), ("issue", "create"), ("issue", "edit"), ("label", "list")}
GH_PROHIBIDOS = {"--auto", "--admin", "--approve", "--merge", "--squash", "--rebase",
                 "--delete-branch", "--request-changes", "--force"}


def guarda_gh(nombre: str, t: str) -> list[str]:
    malas = []
    for seg in segmentos(t):
        if "gh" not in seg:
            continue
        sub = tuple(a for a in seg[seg.index("gh") + 1:] if not a.startswith("-"))[:2]
        if sub not in GH_PERMITIDOS:
            malas.append(f"gh no permitido: {seg}")
        if GH_PROHIBIDOS & set(seg):
            malas.append(f"opción prohibida de gh: {seg}")
    plano = sin_comentarios(t)
    if re.search(r"auto-?merge|enableAutoMerge|\bapprove\b|gh\s+api\b", plano, flags=re.I):
        malas.append("texto de fusión automática, aprobación o gh api")
    return malas


def guarda_expresiones_en_run(nombre: str, t: str) -> list[str]:
    return [f"expresión dentro de run: {b}" for b in bloques_run(t) if "${{" in b]


EXPR_ENV = {"github.token", "github.repository", "github.ref_name", "github.sha",
            "github.event.before"}
EXPR_GROUP = {"github.ref"}
EXPR_IF = (r"github\.event_name", r"github\.ref", r"github\.event\.head_commit\.message",
           r"steps\.[\w-]+\.outputs\.\w+", r"failure\(\)", r"success\(\)")


def guarda_contexto(nombre: str, t: str) -> list[str]:
    """Las expresiones solo aparecen en `if:`, en `env:` (variables en mayúsculas), en `group:`,
    y solo con los contextos de la lista: nada que controle un tercero entra a un script."""
    malas = []
    for linea in sin_comentarios(t).splitlines():
        exprs = re.findall(r"\$\{\{\s*(.*?)\s*\}\}", linea)
        if re.match(r"\s*(-\s+)?if:", linea):
            cuerpo = re.sub(r"'[^']*'", "''", linea.split("if:", 1)[1])
            for ctx in re.findall(r"\b(?:github|steps|needs|env|secrets|inputs|vars|matrix|job|"
                                  r"runner)\.[\w.\[\]*'-]+", cuerpo):
                if not any(re.fullmatch(p, ctx) for p in EXPR_IF):
                    malas.append(f"contexto no permitido en if: {ctx}")
            continue
        if not exprs:
            continue
        clave = re.match(r"\s*(?:-\s+)?([\w-]+):", linea)
        clave = clave.group(1) if clave else ""
        if clave == "group":
            permitidas = EXPR_GROUP
        elif re.fullmatch(r"[A-Z][A-Z0-9_]*", clave):
            permitidas = EXPR_ENV
        else:
            malas.append(f"expresión fuera de if/env/group: {linea.strip()}")
            continue
        for e in exprs:
            if e not in permitidas:
                malas.append(f"contexto no permitido en {clave}: {e}")
    if "secrets." in sin_comentarios(t):
        malas.append("usa secrets.")
    return malas


def eventos(t: str) -> set[str]:
    limpio = sin_comentarios(t)
    m = re.search(r"^[\"']?on[\"']?:[ \t]*(.*)$", limpio, flags=re.M)
    if not m:
        return set()
    if m.group(1).strip():
        return set(re.findall(r"[a-z_]+", m.group(1)))
    claves = set()
    for linea in limpio[m.end():].splitlines()[1:]:
        if linea.strip() and not linea.startswith(" "):
            break
        k = re.match(r"^  ([a-z_]+):", linea)
        if k:
            claves.add(k.group(1))
    return claves


def guarda_disparadores(nombre: str, t: str) -> list[str]:
    esperados = ESPERADOS[nombre][0]
    if eventos(t) != esperados:
        return [f"eventos {sorted(eventos(t))} != {sorted(esperados)}"]
    return []


def guarda_acciones(nombre: str, t: str) -> list[str]:
    malas = []
    for u in re.findall(r"^\s*(?:-\s+)?uses:\s*(\S+)\s*$", sin_comentarios(t), flags=re.M):
        m = re.fullmatch(r"([\w./-]+)@v\d+", u)
        if not m or m.group(1) not in ACCIONES_PERMITIDAS:
            malas.append(f"acción no permitida o sin fijar por tag mayor: {u}")
    if len(re.findall(r"\buses:", sin_comentarios(t))) != len(
            re.findall(r"^\s*(?:-\s+)?uses:\s*\S+\s*$", sin_comentarios(t), flags=re.M)):
        malas.append("uses: con formato no reconocido")
    return malas


def guarda_permisos(nombre: str, t: str) -> list[str]:
    _, escribe, abre_pr = ESPERADOS[nombre]
    malas = []
    limpio = sin_comentarios(t)
    cabecera = limpio.split("\njobs:\n")[0]
    if not re.search(r"^permissions:\n  contents: read\s*$", cabecera, flags=re.M):
        malas.append("falta permissions: contents: read de nivel superior")
    if "write" in cabecera.split("permissions:", 1)[-1]:
        malas.append("permiso de escritura en el nivel superior")
    if "write-all" in limpio:
        malas.append("write-all")
    for job, cuerpo in jobs(t).items():
        if not re.search(r"^    permissions:\n", cuerpo, flags=re.M):
            malas.append(f"{job}: sin permissions")
        if ("contents: write" in cuerpo) != escribe:
            malas.append(f"{job}: contents: write no coincide con lo esperado ({escribe})")
        for p in ("pull-requests", "issues"):
            if (f"{p}: write" in cuerpo) != abre_pr:
                malas.append(f"{job}: {p}: write no coincide con lo esperado ({abre_pr})")
        for p in re.findall(r"^      ([\w-]+): write", cuerpo, flags=re.M):
            if p not in {"contents", "pull-requests", "issues"}:
                malas.append(f"{job}: permiso inesperado {p}")
    return malas


def pasos(cuerpo: str) -> list[str]:
    return re.split(r"^      - ", cuerpo, flags=re.M)[1:]


def guarda_credenciales(nombre: str, t: str) -> list[str]:
    malas = []
    escribe = ESPERADOS[nombre][1]
    for job, cuerpo in jobs(t).items():
        for paso in pasos(cuerpo):
            if "uses: actions/checkout@" not in paso:
                continue
            valor = re.search(r"persist-credentials:\s*(\w+)", paso)
            if not valor:
                malas.append(f"{job}: checkout sin persist-credentials explícito")
                continue
            esperado = "true" if escribe and "path: base" not in paso else "false"
            if valor.group(1) != esperado:
                malas.append(f"{job}: persist-credentials {valor.group(1)} != {esperado}")
    return malas


def guarda_concurrencia(nombre: str, t: str) -> list[str]:
    malas = []
    for job, cuerpo in jobs(t).items():
        if not re.search(r"^    concurrency:\n\s+group: .*\$\{\{ github\.ref \}\}", cuerpo,
                         flags=re.M):
            malas.append(f"{job}: sin concurrency por ref")
        cancela = re.search(r"cancel-in-progress:\s*(\w+)", cuerpo)
        esperado = "true" if not ESPERADOS[nombre][1] else "false"
        if not cancela or cancela.group(1) != esperado:
            malas.append(f"{job}: cancel-in-progress debe ser {esperado}")
    return malas


def subcomandos_reales() -> set[str]:
    return set(re.findall(r'add_parser\("([\w-]+)"', CLI.read_text(encoding="utf-8")))


def guarda_cli(nombre: str, t: str) -> list[str]:
    malas = []
    fuente = CLI.read_text(encoding="utf-8")
    for c in comandos(t):
        for m in re.finditer(r"python3? -m acera\.cli\s+([\w-]+)", c):
            if m.group(1) not in subcomandos_reales():
                malas.append(f"subcomando inexistente: {c}")
        for modulo in ("-m acera.cli", "-m pytest"):
            if modulo in c and not re.search(
                    r"(^|[\s;|&(])PYTHONPATH=src\s+python3 " + re.escape(modulo), c):
                malas.append(f"falta PYTHONPATH=src: {c}")
        if "-m acera.cli" in c:
            for flag in re.findall(r"(?<=\s)(--[a-z-]+)", c):
                if f'"{flag}"' not in fuente:
                    malas.append(f"flag inexistente {flag}: {c}")
        if "node --test" in c and "node --test plantilla/tests/*.test.*" not in c:
            malas.append(f"node --test debe usar el glob de archivos: {c}")
        if re.search(r"node --test\s+plantilla/tests/?(\s|$)", c):
            malas.append(f"node --test sobre el directorio: {c}")
    return malas


GUARDAS = [guarda_push, guarda_git, guarda_gh, guarda_expresiones_en_run, guarda_contexto,
           guarda_disparadores, guarda_acciones, guarda_permisos, guarda_credenciales,
           guarda_concurrencia, guarda_cli]


# --- los archivos reales ------------------------------------------------------------------------


def test_exactamente_tres_workflows():
    assert set(leer_todos()) == set(ESPERADOS)


@pytest.mark.parametrize("guarda", GUARDAS, ids=lambda g: g.__name__)
@pytest.mark.parametrize("nombre", sorted(ESPERADOS))
def test_guardas_sobre_los_archivos_reales(nombre, guarda):
    assert guarda(nombre, leer_todos()[nombre]) == []


def test_disparadores_de_cada_archivo():
    todos = leer_todos()
    m = sin_comentarios(todos["mensual.yml"])
    on = m.split("\npermissions:")[0]
    assert re.search(r"branches:\n\s+- main\n", on)
    assert re.search(r"paths:\n\s+- '" + re.escape(CSV) + r"'\n\s+- '" + re.escape(BOLETINES)
                     + r"'\n", on)
    r = sin_comentarios(todos["render.yml"]).split("\npermissions:")[0]
    assert re.search(r"branches:\n\s+- 'datos/\*\*'\n", r)
    p = sin_comentarios(todos["pruebas.yml"]).split("\npermissions:")[0]
    assert "push:" in p and "pull_request:" in p


def test_solo_pruebas_corre_en_pull_request():
    for nombre, t in leer_todos().items():
        assert ("pull_request" in eventos(t)) == (nombre == "pruebas.yml"), nombre


def test_ningun_disparador_peligroso():
    for nombre, t in leer_todos().items():
        for malo in ("pull_request_target", "workflow_run"):
            assert malo not in sin_comentarios(t), (nombre, malo)
        assert not eventos(t) & {"issue_comment", "issues", "pull_request_review",
                                 "pull_request_review_comment", "workflow_dispatch",
                                 "repository_dispatch", "schedule", "discussion",
                                 "discussion_comment", "release"}, nombre


def test_contents_write_solo_en_mensual_y_render():
    for nombre, t in leer_todos().items():
        assert ("contents: write" in sin_comentarios(t)) == (nombre in {"mensual.yml",
                                                                         "render.yml"}), nombre


def test_el_job_mensual_trae_entrada_de_main_sin_recrear_la_rama():
    m = jobs(leer_todos()["mensual.yml"])["mensual"]
    assert 'git checkout origin/main -- entrada/' in m
    assert 'git checkout --no-track -b "$RAMA" origin/main' in m  # solo si no existe
    assert 'git checkout --track "origin/$RAMA"' in m
    assert re.search(r"path:\s*base\b", m) and re.search(r"ref:\s*main\b", m)
    assert "fetch-depth: 0" in m


def test_diff_contra_main_y_ids_de_la_rama():
    m = jobs(leer_todos()["mensual.yml"])["mensual"]
    assert re.search(r"procesar\b[^\n]*--base-diff base/estado\b", m)
    assert re.search(r'procesar\b[^\n]*--base-ids "\$IDS"', m)
    assert "IDS=estado" in m and "IDS=base/estado" in m
    assert re.search(r"validar\b[^\n]*--base-diff base/estado\b", m)
    assert re.search(r"--raiz\s+\"?\$RUNNER_TEMP/previo\"?\s+--solo-si-cambio", m)


def test_el_pr_se_abre_o_actualiza_sin_fusionar():
    t = sin_comentarios(leer_todos()["mensual.yml"])
    assert "gh pr create" in t and "gh pr edit" in t and "--body-file" in t and "--base main" in t
    assert "pendientes por investigar" in t


def test_render_con_marca_contra_bucles():
    r = leer_todos()["render.yml"]
    assert "startsWith(github.event.head_commit.message, 'chore(auto):')" in r
    assert 'git commit -q -m "chore(auto):' in r
    assert "chore(auto):" in leer_todos()["mensual.yml"]


def test_las_tres_ordenes_del_cli_se_usan_y_existen():
    reales = subcomandos_reales()
    assert {"validar", "procesar", "render"} <= reales
    usados = set()
    for t in leer_todos().values():
        usados |= set(re.findall(r"python3? -m acera\.cli\s+([\w-]+)", sin_comentarios(t)))
    assert usados == {"validar", "procesar", "render"}


def test_pruebas_instala_lo_que_necesita():
    p = leer_todos()["pruebas.yml"]
    assert "PYTHONPATH=src python3 -m pytest -q" in p
    assert "python-version: '3.13'" in p and "node-version: 22" in p
    assert "pip install pytest" in p and "poppler-utils" in p
    assert "npm install --no-save playwright" in p
    assert "playwright install --with-deps chromium" in p
    assert "node --test plantilla/tests/*.test.*" in p


def test_las_alertas_no_se_imprimen_sin_sanear():
    """El stdout del CLI puede traer texto del CSV: va a un archivo (cuerpo del Issue); si se
    muestra en el log se neutralizan los comandos de workflow (`::`)."""
    for t in leer_todos().values():
        for c in comandos(t):
            if re.search(r"-m acera\.cli (validar|procesar|render)", c):
                assert ">" in c and "$RUNNER_TEMP" in c, c
        if "acera.cli" in t:
            assert "s/::/: :/g" in t


# --- pruebas de mutación: cada forma peligrosa debe ser rechazada ---------------------------


def inyectar(t: str, *lineas: str, encabezado: str | None = None) -> str:
    """Pone `lineas` al principio del primer `run: |` del texto (opcionalmente cambiando el
    indicador del bloque, p. ej. `|+`)."""
    m = re.search(r"^( *)(- )?run: \|\n( +)", t, flags=re.M)
    assert m, "el texto no tiene un run: |"
    cabecera = f"{m.group(1)}{m.group(2) or ''}run: {encabezado or '|'}\n"
    sangria = m.group(3)
    return (t[:m.start()] + cabecera + "".join(f"{sangria}{ln}\n" for ln in lineas)
            + sangria + t[m.end():])


def mutar(nombre: str, antes: str, despues: str) -> str:
    t = leer_todos()[nombre]
    assert antes in t, antes
    return t.replace(antes, despues, 1)


PUSH_MALOS = [
    'git push origin "+HEAD:refs/heads/$RAMA"',
    'git push -uf origin "$RAMA"',
    'git -C . push -f origin "$RAMA"',
    "git push --all origin",
    'git push --force origin "$RAMA"',
    'git push -f origin "$RAMA"',
    'git push --force-with-lease=x origin "$RAMA"',
    'git push --force-if-includes origin "$RAMA"',
    "git push --mirror",
    'git push origin "HEAD:main"',
    "git push origin main",
    'git push origin "HEAD:refs/heads/main"',
    'git push origin "$RAMA:main"',
    "git push origin :datos/2026-11",
    'git push origin "$RAMA" --delete',
    'git push origin "$RAMA" --tags',
    "git push",
    "git push origin",
    'git push origin "$RAMA" && git push -f origin "$RAMA"',
    'if true; then git push -f origin "$RAMA"; fi',
    'echo $(git push -f origin "$RAMA")',
    'git push "https://x@github.com/a/b.git" "$RAMA"',
    'git -c push.default=matching push origin "$RAMA" "main"',
    "git push origin 'unterminated",
]


@pytest.mark.parametrize("linea", PUSH_MALOS)
@pytest.mark.parametrize("nombre", ["mensual.yml", "render.yml"])
def test_mutacion_push_peligroso_rechazado(nombre, linea):
    assert guarda_push(nombre, inyectar(leer_todos()[nombre], linea))


GIT_MALOS = [
    "git merge origin/main", "git rebase origin/main", 'git reset --hard origin/main',
    'git checkout -B "$RAMA" origin/main', "git checkout main", "git switch main",
    'git checkout -f "$RAMA"', "git branch -f x origin/main", "git branch -D x",
    "git cherry-pick abc", "git pull origin main", "git revert HEAD",
]


@pytest.mark.parametrize("linea", GIT_MALOS)
def test_mutacion_git_peligroso_rechazado(linea):
    assert guarda_git("mensual.yml", inyectar(leer_todos()["mensual.yml"], linea))


GH_MALOS = [
    'gh pr merge "$PR"',
    ['gh pr \\', 'merge "$PR"'],
    'gh pr merge --auto --squash "$PR"',
    'gh pr review "$PR" --approve',
    'gh pr create --base main --head x --auto',
    "gh pr ready 1", "gh pr close 1",
    "gh api -X PUT repos/o/r/pulls/1/merge",
    "gh workflow run x.yml", "gh run rerun 1", "gh repo delete o/r", "gh release create v1",
    "gh issue close 1", "gh pr edit 1 --admin",
    'PR=$(gh pr merge 1)',
    'if gh pr merge 1; then true; fi',
]


@pytest.mark.parametrize("linea", GH_MALOS, ids=lambda x: x if isinstance(x, str) else x[0])
def test_mutacion_gh_peligroso_rechazado(linea):
    lineas = [linea] if isinstance(linea, str) else linea
    assert guarda_gh("mensual.yml", inyectar(leer_todos()["mensual.yml"], *lineas))


EXPR_MALAS = [
    ("echo ${{ github.event.head_commit.message }}", "|"),
    ("echo ${{ github.head_ref }}", "|"),
    ("echo ${{ github.ref_name }}", "|"),
    ("echo ${{ github.event.commits[0].message }}", "|+"),
    ("echo ${{ github.event.pull_request.title }}", "|-"),
    ("echo ${{ github.event.commits[0].message }}", "|2"),
    ("echo ${{ steps.previo.outputs.cambio }}", "|"),
    ("echo ${{ env.RAMA }}", "|"),
    ("echo ${{ github.actor }}", "|"),
]


@pytest.mark.parametrize("linea,indicador", EXPR_MALAS)
def test_mutacion_expresion_en_run_rechazada(linea, indicador):
    t = inyectar(leer_todos()["mensual.yml"], linea, encabezado=indicador)
    assert guarda_expresiones_en_run("mensual.yml", t)


def test_mutacion_expresion_en_run_de_una_linea_rechazada():
    t = leer_todos()["pruebas.yml"].replace(
        "      - run: pip install pytest\n", "      - run: echo ${{ github.head_ref }}\n")
    assert t != leer_todos()["pruebas.yml"]
    assert guarda_expresiones_en_run("pruebas.yml", t)


def test_mutaciones_de_contexto_rechazadas():
    for antes, despues in [
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.head_ref }}"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.event.head_commit.message }}"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.event.pull_request.title }}"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ secrets.TOKEN }}"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.event.commits[0].message }}"),
        ("startsWith(github.event.head_commit.message, 'chore(auto):')",
         "startsWith(github.event.pull_request.title, 'chore(auto):')"),
        ("startsWith(github.event.head_commit.message, 'chore(auto):')",
         "startsWith(github.head_ref, 'chore(auto):')"),
        ("group: render-${{ github.ref }}", "group: render-${{ github.head_ref }}"),
        ("persist-credentials: true", "persist-credentials: ${{ github.event.before }}"),
    ]:
        assert guarda_contexto("render.yml", mutar("render.yml", antes, despues)), despues
    assert guarda_contexto("mensual.yml", mutar(
        "mensual.yml", "GH_TOKEN: ${{ github.token }}", "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}"))


def test_mutaciones_de_disparadores_rechazadas():
    for nombre in ESPERADOS:
        t = leer_todos()[nombre]
        for evento in ("pull_request_target", "workflow_run", "issue_comment", "issues",
                       "workflow_dispatch", "schedule"):
            assert guarda_disparadores(nombre, t.replace("\non:\n", f"\non:\n  {evento}:\n", 1)), \
                (nombre, evento)
        assert guarda_disparadores(nombre, t.replace("\non:\n", "\non: [push, pull_request_target]\n", 1))
    assert guarda_disparadores("mensual.yml", leer_todos()["mensual.yml"].replace(
        "\npermissions:\n", "\n  pull_request:\n\npermissions:\n", 1))
    assert guarda_disparadores("render.yml", "on: pull_request_target\n")
    assert guarda_disparadores("render.yml", 'name: x\n"on":\n  pull_request_target:\n')


def test_mutaciones_de_acciones_rechazadas():
    base = leer_todos()["pruebas.yml"]
    for antes, despues in [
        ("actions/checkout@v4", "actions/checkout@main"),
        ("actions/checkout@v4", "actions/checkout@v4.1.0"),
        ("actions/checkout@v4", "actions/checkout@8e5e7e5ab8b370d6c329ec480221332ada57f0ab"),
        ("actions/checkout@v4", "someone/checkout@v4"),
        ("actions/checkout@v4", "actions/github-script@v7"),
        ("actions/checkout@v4", "./local-action"),
    ]:
        assert guarda_acciones("pruebas.yml", base.replace(antes, despues, 1)), despues


def test_mutaciones_de_permisos_rechazadas():
    assert guarda_permisos("pruebas.yml", mutar("pruebas.yml", "  contents: read\n\njobs:",
                                                "  contents: write\n\njobs:"))
    assert guarda_permisos("pruebas.yml", mutar("pruebas.yml", "    permissions:\n      contents: read",
                                                "    permissions:\n      contents: write"))
    assert guarda_permisos("pruebas.yml", mutar("pruebas.yml", "    permissions:\n      contents: read\n",
                                                ""))
    assert guarda_permisos("render.yml", mutar("render.yml", "      contents: write",
                                               "      contents: write\n      pull-requests: write"))
    assert guarda_permisos("render.yml", mutar("render.yml", "      contents: write",
                                               "      contents: write\n      actions: write"))
    assert guarda_permisos("mensual.yml", mutar("mensual.yml", "      issues: write\n", ""))
    assert guarda_permisos("mensual.yml", mutar("mensual.yml", "permissions:\n  contents: read",
                                                "permissions: write-all"))


def test_mutaciones_de_credenciales_y_concurrencia_rechazadas():
    assert guarda_credenciales("pruebas.yml", mutar("pruebas.yml", "persist-credentials: false",
                                                    "persist-credentials: true"))
    assert guarda_credenciales("pruebas.yml", mutar("pruebas.yml",
                                                    "        with:\n          persist-credentials: false\n",
                                                    ""))
    assert guarda_credenciales("mensual.yml", mutar("mensual.yml", "          path: base\n          ref: main\n"
                                                    "          persist-credentials: false",
                                                    "          path: base\n          ref: main\n"
                                                    "          persist-credentials: true"))
    assert guarda_concurrencia("mensual.yml", mutar("mensual.yml", "cancel-in-progress: false",
                                                    "cancel-in-progress: true"))
    assert guarda_concurrencia("render.yml", mutar("render.yml", "cancel-in-progress: false",
                                                   "cancel-in-progress: true"))
    assert guarda_concurrencia("mensual.yml", mutar("mensual.yml", "mensual-${{ github.ref }}",
                                                    "mensual"))


CLI_MALOS = [
    "PYTHONPATH=src python3 -m acera.cli inexistente",
    "python3 -m acera.cli validar",
    "PYTHONPATH=src python3 -m acera.cli validar --no-existe x",
    "python3 -m pytest -q",
    "node --test plantilla/tests",
    "node --test plantilla/tests/",
    "node --test",
]


@pytest.mark.parametrize("linea", CLI_MALOS)
def test_mutacion_cli_rechazado(linea):
    assert guarda_cli("mensual.yml", inyectar(leer_todos()["mensual.yml"], linea))


def test_mutacion_secretos_rechazada():
    assert guarda_contexto("mensual.yml", mutar("mensual.yml", "GH_REPO: ${{ github.repository }}",
                                                "GH_REPO: ${{ github.repository }}\n"
                                                "      X: ${{ secrets.X }}"))


def test_los_guardas_aceptan_el_texto_real_tras_inyectar_algo_inocuo():
    """Control de las pruebas de mutación: inyectar una línea inocente no produce falsos positivos."""
    t = inyectar(leer_todos()["mensual.yml"], 'echo "$RAMA"', "git status --short")
    for guarda in (guarda_push, guarda_git, guarda_gh, guarda_expresiones_en_run, guarda_cli):
        assert guarda("mensual.yml", t) == [], guarda.__name__
