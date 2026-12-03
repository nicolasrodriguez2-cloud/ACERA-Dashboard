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
MINISTERIO = "entrada/ministerio/**"
REGISTRO = "datos/registro_ministerio.csv"

# archivo -> (eventos, job que escribe en el repo, permisos de escritura adicionales a contents)
ESPERADOS = {
    "mensual.yml": ({"push"}, True, {"pull-requests", "issues"}),
    "render.yml": ({"push"}, True, {"pull-requests"}),  # actualiza el PR, nunca abre Issues
    "pruebas.yml": ({"push", "pull_request"}, False, set()),
}
TRIGGERS = {
    "mensual.yml": {"push": {"branches": ["main"], "paths": [CSV, BOLETINES, MINISTERIO]}},
    "render.yml": {"push": {"branches": ["datos/**"]}},
    "pruebas.yml": {"push": {"branches": ["**"]}, "pull_request": {}},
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


def sustituciones(linea: str) -> list[str]:
    """Texto interior de cada `$( ... )` de la línea (también dentro de comillas dobles y
    anidadas), para que un `git push` escondido ahí lo vean las guardas."""
    salida = []
    for m in re.finditer(r"\$\(", linea):
        prof, i, simple = 1, m.end(), False
        while i < len(linea) and prof:
            c = linea[i]
            if c == "'":
                simple = not simple
            elif not simple and c == "(":
                prof += 1
            elif not simple and c == ")":
                prof -= 1
            i += 1
        interior = linea[m.end():i - 1 if prof == 0 else i]
        salida.append(interior)
    return salida


def segmentos(t: str) -> list[list[str]]:
    """Cada comando de shell de los `run:`, ya tokenizado y sin comillas (`;`, `&&`, `|`, `(`...
    separan comandos), incluidos los de las sustituciones `$( ... )`. Un comando que no se puede
    tokenizar se devuelve como ['<ilegible>', ...]."""
    salida = []
    lineas = [ln for bloque in bloques_run(t) for ln in bloque.splitlines()]
    while lineas:
        linea = lineas.pop(0)
        lineas += sustituciones(linea)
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


def _escalar(s: str) -> str:
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def parse_on(t: str) -> dict:
    """Bloque `on:` como {evento: {clave: [valores] | 'escalar'}}. Parser de texto mínimo (sin
    YAML): lo que no entiende queda como entrada `<desconocido>` para que la comparación exacta
    falle en vez de pasar por alto una forma rara."""
    limpio = sin_comentarios(t)
    m = re.search(r"^[\"']?on[\"']?:[ \t]*(.*)$", limpio, flags=re.M)
    if not m:
        return {"<sin on>": {}}
    resto = m.group(1).strip()
    if resto:
        return {e: {} for e in re.findall(r"[A-Za-z_][\w-]*", resto)}
    salida: dict = {}
    evento = clave = None
    for linea in limpio[m.end():].splitlines():
        if not linea.strip():
            continue
        if not linea.startswith(" "):
            break
        sangria, texto = len(linea) - len(linea.lstrip()), linea.strip()
        if sangria == 2 and (k := re.fullmatch(r"([\w-]+):", texto)):
            evento, clave = k.group(1), None
            salida[evento] = {}
        elif sangria == 4 and evento and (k := re.fullmatch(r"([\w-]+):\s*(.*)", texto)):
            clave, valor = k.group(1), k.group(2)
            if valor.startswith("["):
                salida[evento][clave] = [_escalar(v) for v in valor.strip("[]").split(",")
                                         if v.strip()]
            else:
                salida[evento][clave] = _escalar(valor) if valor else []
        elif sangria == 6 and evento and clave and texto.startswith("- ") and isinstance(
                salida[evento].get(clave), list):
            salida[evento][clave].append(_escalar(texto[2:]))
        else:
            salida.setdefault("<desconocido>", {}).setdefault("lineas", []).append(texto)
    return salida


def eventos(t: str) -> set[str]:
    return set(parse_on(t))


def guarda_disparadores(nombre: str, t: str) -> list[str]:
    """Igualdad exacta del bloque `on:`: una rama, un path o un evento de más es una violación
    (p. ej. `- '**'` o `- main` junto a `datos/**` haría que render empujara a main)."""
    if parse_on(t) != TRIGGERS[nombre]:
        return [f"on: {parse_on(t)} != {TRIGGERS[nombre]}"]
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
    _, escribe, extra = ESPERADOS[nombre]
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
            if (f"{p}: write" in cuerpo) != (p in extra):
                malas.append(f"{job}: {p}: write no coincide con lo esperado ({p in extra})")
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


SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "fish", "csh", "tcsh", "busybox"}
ENVOLTORIOS = {"eval", "exec", "xargs", "source", "nohup", "setsid"}
INTERPRETES = {"perl", "ruby", "php", "lua", "tclsh", "pwsh", "powershell", "osascript"}
PY_PROHIBIDO = ("git", "gh", "curl", "urllib", "http", "subprocess", "os.system", "merge",
                "socket", "eval", "exec", "__import__", "pty", "ftplib", "smtplib")


def guarda_envoltorios(nombre: str, t: str) -> list[str]:
    """Sin shells anidados ni envoltorios que oculten un `git push` o un `gh` a las demás guardas
    (`bash -c '...'`, `eval`, `xargs`, `source`, `. x`, `nohup`, backticks), y los intérpretes
    solo con las formas conocidas: `python3 -m acera.cli|pytest`, un `python3 -c` sin nada de
    red, git ni fusión, y `node --test`."""
    malas = []
    for b in bloques_run(t):
        for linea in b.splitlines():
            if "`" in linea:
                malas.append(f"backticks: {linea}")
            if re.search(r"(^|[\s;&|(])(?:\S*/)?(?:%s)\s+(?:-\S*c\S*|--command)\b"
                         % "|".join(SHELLS), linea):
                malas.append(f"shell -c: {linea}")
            if re.search(r"\$\{?SHELL\b", linea):
                malas.append(f"$SHELL: {linea}")
    for seg in segmentos(t):
        base = [a.rsplit("/", 1)[-1] for a in seg]
        if seg[0] == ".":
            malas.append(f"dot-source: {seg}")
        for a in base:
            if a in SHELLS or a in ENVOLTORIOS or a in INTERPRETES:
                malas.append(f"shell, envoltorio o intérprete no permitido ({a}): {seg}")
        for i, a in enumerate(base):
            if re.fullmatch(r"python[\d.]*", a):
                sig = seg[i + 1:i + 3]
                if sig[:1] == ["-m"] and sig[1:2] in (["acera.cli"], ["pytest"]):
                    continue
                if sig[:1] == ["-c"] and len(sig) == 2:
                    if any(p in sig[1].lower() for p in PY_PROHIBIDO):
                        malas.append(f"python -c con texto prohibido: {seg}")
                    continue
                malas.append(f"python con forma no permitida: {seg}")
            if a == "node" and seg[i + 1:i + 2] != ["--test"]:
                malas.append(f"node solo con --test: {seg}")
    return malas


RED = (r"\b(curl|wget|nc|ncat|netcat|socat|telnet|ssh|scp|ftp)\b", r"api\.github\.com",
       r"https?://", r"/dev/tcp", r"/merges?\b", r"\bmerges\b",
       r"\$\{?(GH_TOKEN|GITHUB_TOKEN)\b")


def guarda_red(nombre: str, t: str) -> list[str]:
    """Los `run:` no hacen peticiones HTTP propias (solo `gh` con subcomandos permitidos) ni leen
    el token: ninguna ruta a la API de fusión (`/pulls/N/merge`, `/merges`) y nada de curl/wget."""
    return [f"{p}: {b}" for b in bloques_run(t) for p in RED if re.search(p, b, flags=re.I)]


# R47/R50: de dónde sale `RAMA`. Es lo único que llega a `git push`/`gh`: en render viene de
# `github.ref_name` (una rama que ya existe) y en mensual se deriva del PR abierto o de
# `datos/$MES`; en ambos casos se valida contra datos/AAAA-MM antes de usarla.
RAMA_VALIDA = "grep -Eq '^datos/[0-9]{4}-[0-9]{2}$'"
RAMA_ASIGNACIONES = {
    "mensual.yml": {'RAMA="datos/$MES"', 'RAMA="$ABIERTA"', 'echo "RAMA=$RAMA"'},
    "render.yml": set(),
    "pruebas.yml": set(),
}
CONDICION_RAMA = "steps.rama.outputs.valida == 'true'"


def guarda_rama(nombre: str, t: str) -> list[str]:
    malas = []
    permitidas = RAMA_ASIGNACIONES[nombre]
    for b in bloques_run(t):
        for linea in b.splitlines():
            ln = linea.strip()
            if (re.search(r"\bRAMA=", ln) or re.search(r"\bprintf\s+-v\s+RAMA\b", ln)
                    or re.search(r"\b(read|mapfile|readarray)\b[^\n]*\bRAMA\b", ln)
                    or re.search(r"\bfor\s+RAMA\b", ln)) and ln not in permitidas:
                malas.append(f"asignación de RAMA no permitida: {ln}")
    claves = re.findall(r"^\s*(?:-\s+)?RAMA:\s*(.*?)\s*$", sin_comentarios(t), flags=re.M)
    esperadas = ["${{ github.ref_name }}"] if nombre == "render.yml" else []
    if claves != esperadas:
        malas.append(f"claves RAMA: {claves} != {esperadas}")
    if nombre == "pruebas.yml":
        return malas
    validaciones = [b for b in bloques_run(t) if RAMA_VALIDA in b]
    if len(validaciones) != 1:
        malas.append("falta la validación de RAMA contra datos/AAAA-MM (o está repetida)")
    elif nombre == "mensual.yml":
        b = validaciones[0]
        usos = [m.start() for m in re.finditer(r'echo "RAMA=\$RAMA"|git checkout', b)]
        if not usos or b.index(RAMA_VALIDA) > min(usos):
            malas.append("RAMA se exporta o usa en git antes de validarla")
    for job, cuerpo in jobs(t).items():
        for paso in pasos(cuerpo):
            es_validacion = re.search(r"^\s*id:\s*rama\b", paso, flags=re.M) is not None
            usa = "$RAMA" in paso or (nombre == "render.yml"
                                      and "uses: actions/checkout@" in paso)
            if usa and not es_validacion and CONDICION_RAMA not in paso:
                malas.append(f"{job}: paso que usa RAMA sin la condición de rama válida: "
                             f"{paso.splitlines()[0]}")
    return malas


def guarda_token(nombre: str, t: str) -> list[str]:
    """`GH_TOKEN` solo en el `env:` de un paso que ejecuta `gh` (nunca a nivel de job o de
    workflow): los pasos de Python, pdftotext o git no lo reciben."""
    malas = []
    limpio = sin_comentarios(t)
    cabecera = limpio.split("\njobs:\n")[0]
    if "GH_TOKEN" in cabecera:
        malas.append("GH_TOKEN a nivel de workflow")
    for job, cuerpo in jobs(t).items():
        for paso in pasos(cuerpo):
            solo_paso = "jobs:\n  x:\n    steps:\n      - " + paso.rstrip()
            usa_gh = any("gh" in seg for seg in segmentos(solo_paso))
            if "GH_TOKEN" in paso and not usa_gh:
                malas.append(f"{job}: GH_TOKEN en un paso que no ejecuta gh: "
                             f"{paso.splitlines()[0]}")
        previo = cuerpo.split("\n    steps:\n")[0]
        if "GH_TOKEN" in previo or "GH_REPO" in previo:
            malas.append(f"{job}: GH_TOKEN o GH_REPO a nivel de job")
    return malas


GUARDAS = [guarda_push, guarda_git, guarda_gh, guarda_expresiones_en_run, guarda_contexto,
           guarda_disparadores, guarda_acciones, guarda_permisos, guarda_credenciales,
           guarda_concurrencia, guarda_cli, guarda_envoltorios, guarda_red, guarda_rama, guarda_token]


# --- los archivos reales ------------------------------------------------------------------------


def test_exactamente_tres_workflows():
    assert set(leer_todos()) == set(ESPERADOS)


@pytest.mark.parametrize("guarda", GUARDAS, ids=lambda g: g.__name__)
@pytest.mark.parametrize("nombre", sorted(ESPERADOS))
def test_guardas_sobre_los_archivos_reales(nombre, guarda):
    assert guarda(nombre, leer_todos()[nombre]) == []


def test_disparadores_de_cada_archivo():
    for nombre, texto in leer_todos().items():
        assert parse_on(texto) == TRIGGERS[nombre], nombre
    assert set(TRIGGERS) == set(ESPERADOS)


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


def test_render_actualiza_pendientes_resumen_y_pr_sin_fusionar():
    r = leer_todos()["render.yml"]
    sc = sin_comentarios(r)
    assert re.search(r"cli render\b[^\n]*--base-diff base/estado\b[^\n]*--base-ids estado\b", sc)
    assert re.search(r"path:\s*base\b", sc) and re.search(r"ref:\s*main\b", sc)
    add = re.search(r"git add -A -- ([^\n]+)", sc).group(1).split()
    assert {"pendientes.json", "docs/resumen-pr.md", "dashboard.html"} <= set(add)
    assert {"datos/matriz_energia.csv", "datos/matriz_potencia.csv"} <= set(add)
    assert "gh pr edit" in sc and "--body-file docs/resumen-pr.md" in sc
    assert 'gh pr comment "$PR" --edit-last --create-if-none --body "$N pendientes por investigar"' in sc
    assert "gh pr create" not in sc  # solo el flujo mensual abre PR
    assert "exit 0" in sc  # sin PR abierto el paso no falla


def test_mensual_commitea_las_dos_matrices():
    sc = sin_comentarios(leer_todos()["mensual.yml"])
    add = re.search(r"git add -A -- ([^\n]+)", sc).group(1).split()
    assert {"datos/matriz_energia.csv", "datos/matriz_potencia.csv"} <= set(add)


@pytest.mark.parametrize("nombre", ["mensual.yml", "render.yml"])
def test_mutacion_sin_matriz_potencia_en_el_git_add_rechazada(nombre):
    """Control de las guardas: quitar `datos/matriz_potencia.csv` del `git add` las hace fallar."""
    sc = sin_comentarios(leer_todos()[nombre])
    mutado = sc.replace(" datos/matriz_potencia.csv", "")
    assert mutado != sc
    add = re.search(r"git add -A -- ([^\n]+)", mutado).group(1).split()
    assert not {"datos/matriz_energia.csv", "datos/matriz_potencia.csv"} <= set(add)


@pytest.mark.parametrize("nombre", ["mensual.yml", "render.yml"])
def test_el_git_add_incluye_el_registro_del_ministerio(nombre):
    """`procesar` y `render` escriben `datos/registro_ministerio.csv` y entra al hash de las
    entradas: si CI no lo commitea, un checkout fresco siempre "reconstruye"."""
    sc = sin_comentarios(leer_todos()[nombre])
    add = re.search(r"git add -A -- ([^\n]+)", sc).group(1).split()
    assert REGISTRO in add


@pytest.mark.parametrize("nombre", ["mensual.yml", "render.yml"])
def test_mutacion_sin_registro_en_el_git_add_rechazada(nombre):
    """Control de la guarda: quitar el registro del `git add` hace fallar la comprobación."""
    sc = sin_comentarios(leer_todos()[nombre])
    mutado = sc.replace(f" {REGISTRO}", "")
    assert mutado != sc
    add = re.search(r"git add -A -- ([^\n]+)", mutado).group(1).split()
    assert REGISTRO not in add


def test_mensual_se_dispara_al_subir_solo_el_pdf_del_ministerio():
    assert MINISTERIO in parse_on(leer_todos()["mensual.yml"])["push"]["paths"]


def test_mutacion_sin_el_path_del_ministerio_rechazada():
    mutado = mutar("mensual.yml", "      - 'entrada/ministerio/**'\n", "")
    assert guarda_disparadores("mensual.yml", mutado)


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
                                               "      contents: write\n      issues: write"))
    assert guarda_permisos("render.yml", mutar("render.yml", "      pull-requests: write\n", ""))
    assert guarda_permisos("pruebas.yml", mutar("pruebas.yml", "      contents: read",
                                                "      contents: read\n      pull-requests: write"))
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


# --- ronda 2: disparadores exactos, envoltorios de shell y fusión por REST ---------------------


def test_el_parser_de_on_entiende_los_archivos_reales():
    assert parse_on(leer_todos()["mensual.yml"]) == {
        "push": {"branches": ["main"], "paths": [CSV, BOLETINES, MINISTERIO]}}
    assert parse_on("on: push\n") == {"push": {}}
    assert parse_on("on: [push, pull_request]\n") == {"push": {}, "pull_request": {}}
    assert parse_on("name: x\n") != {}


def _con_on(nombre: str, antes: str, despues: str) -> str:
    return mutar(nombre, antes, despues)


MUTACIONES_ON = [
    # (archivo, texto a reemplazar, reemplazo)
    ("render.yml", "      - 'datos/**'\n", "      - 'datos/**'\n      - '**'\n"),
    ("render.yml", "      - 'datos/**'\n", "      - 'datos/**'\n      - main\n"),
    ("render.yml", "      - 'datos/**'\n", "      - 'datos/**'\n      - '*'\n"),
    ("render.yml", "      - 'datos/**'\n", "      - 'datos/**'\n      - \"main\"\n"),
    ("render.yml", "      - 'datos/**'\n", "      - '**'\n"),
    ("render.yml", "    branches:\n      - 'datos/**'\n",
     "    branches:\n      - 'datos/**'\n    paths:\n      - 'entrada/**'\n"),
    ("render.yml", "    branches:\n", "    tags:\n      - '*'\n    branches:\n"),
    ("render.yml", "    branches:\n", "    branches-ignore:\n      - 'x'\n    branches:\n"),
    ("render.yml", "    branches:\n      - 'datos/**'\n",
     "    branches: [main, 'datos/**']\n"),
    ("render.yml", "    branches:\n      - 'datos/**'\n", "    branches: ['**']\n"),
    ("render.yml", "  push:\n", "  pull_request:\n  push:\n"),
    ("render.yml", "\non:\n", "\non: [push, pull_request]\n"),
    ("mensual.yml", "      - main\n", "      - main\n      - '**'\n"),
    ("mensual.yml", "      - main\n", "      - main\n      - 'datos/**'\n"),
    ("mensual.yml", "      - main\n", "      - '**'\n"),
    ("mensual.yml", "      - main\n", ""),
    ("mensual.yml", "      - 'entrada/boletines/**'\n", ""),
    ("mensual.yml", "      - 'entrada/ministerio/**'\n", ""),
    ("mensual.yml", "      - 'entrada/ministerio/**'\n",
     "      - 'entrada/ministerio/**'\n      - 'datos/**'\n"),
    ("mensual.yml", "      - 'entrada/boletines/**'\n",
     "      - 'entrada/boletines/**'\n      - 'datos/**'\n"),
    ("mensual.yml", "      - 'entrada/Mapa de Proyectos ACERA.csv'\n", ""),
    ("mensual.yml", "      - 'entrada/boletines/**'\n", "      - '**'\n"),
    ("mensual.yml", "    paths:\n", "    tags:\n      - 'v*'\n    paths:\n"),
    ("mensual.yml", "    paths:\n", "    paths-ignore:\n      - 'x'\n    paths:\n"),
    ("mensual.yml", "  push:\n", "  push:\n    branches-ignore:\n      - 'x'\n"),
    ("pruebas.yml", "      - '**'\n", "      - '**'\n      - main\n"),
    ("pruebas.yml", "      - '**'\n", "      - main\n"),
    ("pruebas.yml", "      - '**'\n", ""),
    ("pruebas.yml", "  pull_request:\n", "  pull_request:\n    branches:\n      - main\n"),
    ("pruebas.yml", "  pull_request:\n", "  pull_request_target:\n"),
    ("pruebas.yml", "  pull_request:\n", ""),
    ("pruebas.yml", "  pull_request:\n", "  pull_request:\n  workflow_run:\n"),
    ("pruebas.yml", "  pull_request:\n", "  pull_request:\n  schedule:\n    - cron: '0 0 * * *'\n"),
]


@pytest.mark.parametrize("nombre,antes,despues", MUTACIONES_ON)
def test_mutacion_de_disparadores_exactos_rechazada(nombre, antes, despues):
    assert guarda_disparadores(nombre, mutar(nombre, antes, despues))


ENVOLTORIOS_MALOS = [
    "bash -c 'git push -f origin \"$RAMA\"'",
    "sh -c \"git push origin HEAD:main\"",
    "eval \"git push -f origin $RAMA\"",
    "bash -c \"gh pr merge 1\"",
    "sh -c 'gh pr merge --squash 1'",
    "zsh -c 'git push -f origin x'",
    "dash -c \"git push -f origin x\"",
    "bash -lc 'git push -f origin x'",
    "/bin/bash -c 'git push -f origin x'",
    "/usr/bin/env bash -c 'git push -f origin x'",
    "env sh -c 'gh pr merge 1'",
    "$SHELL -c 'git push -f origin x'",
    "nohup git push -f origin \"$RAMA\"",
    "setsid git push -f origin \"$RAMA\"",
    "exec git push -f origin \"$RAMA\"",
    "echo x | xargs git push -f origin",
    "echo 1 | xargs gh pr merge",
    "source ./x.sh",
    ". ./x.sh",
    "true && . ./x.sh",
    "bash ./x.sh",
    "sh x.sh",
    "`git push -f origin x`",
    "X=\"$(bash -c 'git push -f origin x')\"",
    "python3 -c 'import subprocess; subprocess.run([\"git\", \"push\", \"-f\"])'",
    "python3 -c 'import urllib.request as u; u.urlopen(\"x\")'",
    "python3 -c \"import os; os.system('x')\"",
    "python3 -c 'print(\"merge\")'",
    "python3 -c 'import socket'",
    "python3 script.py",
    "python3 - <<'EOF'",
    "python3 -",
    "perl -e 'system(\"git push -f\")'",
    "ruby -e 'x'",
    "node -e 'x'",
    "node script.js",
]


@pytest.mark.parametrize("linea", ENVOLTORIOS_MALOS)
def test_mutacion_envoltorio_rechazado(linea):
    t = inyectar(leer_todos()["mensual.yml"], linea)
    assert guarda_envoltorios("mensual.yml", t)


# Los envoltorios de la finding 2 que ocultan un push o un merge también deben ser rechazados
# por el conjunto de guardas (las guardas de push/gh no ven dentro de `bash -c '...'`, pero la de
# envoltorios sí) y las sustituciones `$( )` las ven directamente las guardas de push y gh.
@pytest.mark.parametrize("linea", [
    "bash -c 'git push -f origin \"$RAMA\"'", 'sh -c "git push origin HEAD:main"',
    'eval "git push -f origin $RAMA"', 'bash -c "gh pr merge 1"', "sh -c 'gh pr merge --squash 1'",
    "zsh -c 'git push -f origin x'", 'dash -c "git push -f origin x"',
    'nohup git push -f origin "$RAMA"', "echo 1 | xargs gh pr merge",
    "`git push -f origin x`", "X=\"$(bash -c 'git push -f origin x')\"",
])
def test_mutacion_envoltorio_rechazado_por_el_conjunto(linea):
    t = inyectar(leer_todos()["mensual.yml"], linea)
    assert guarda_envoltorios("mensual.yml", t)


@pytest.mark.parametrize("linea,guarda", [
    ('echo "$(git push -f origin x)"', guarda_push),
    ('X="$(echo "$(git push -f origin x)")"', guarda_push),
    ('X="$(gh pr merge 1)"', guarda_gh),
    ('X="$(gh pr merge 1)"', guarda_gh),
    ('echo "${Y:-$(git push origin main)}"', guarda_push),
    ('X="$(curl -s example.org)"', guarda_red),
])
def test_mutacion_sustitucion_rechazada(linea, guarda):
    assert guarda("mensual.yml", inyectar(leer_todos()["mensual.yml"], linea))


def test_python_c_legitimo_se_sigue_aceptando_y_se_ve():
    t = leer_todos()["mensual.yml"]
    vistos = [s for s in segmentos(t) if "python3" in s and "-c" in s]
    assert vistos, "la guarda debe ver el python3 -c dentro de $( )"
    assert "pendientes.json" in vistos[0][vistos[0].index("-c") + 1]
    assert guarda_envoltorios("mensual.yml", t) == []


RED_MALAS = [
    'curl -X PUT -H "Authorization: Bearer $GH_TOKEN" https://x/pulls/$PR/merge',
    'curl -X PUT -H "Authorization: Bearer $GH_TOKEN" "$API/repos/o/r/pulls/$PR/merge"',
    "curl -s example.org",
    "wget -qO- example.org",
    "echo https://api.github.com/repos/o/r/pulls/1/merge",
    "echo api.github.com/repos/o/r",
    "gh api repos/o/r/merges",
    "gh api -X PUT repos/o/r/pulls/1/merge",
    "echo repos/o/r/merges",
    "echo pulls/1/merge",
    "nc -e /bin/sh host 1",
    "ncat host 1",
    "socat - TCP:host:1",
    'echo "$GH_TOKEN"',
    'echo "${GITHUB_TOKEN}"',
    "cat < /dev/tcp/host/80",
    "ssh host",
]


@pytest.mark.parametrize("linea", RED_MALAS)
def test_mutacion_red_o_fusion_por_rest_rechazada(linea):
    t = inyectar(leer_todos()["mensual.yml"], linea)
    assert any(g("mensual.yml", t) for g in (guarda_red, guarda_gh)), linea
    if "gh api" not in linea:
        assert guarda_red("mensual.yml", t), linea


def test_curl_de_la_finding_en_el_paso_del_pr_es_rechazado():
    t = mutar("mensual.yml", '          gh pr comment "$PR" --edit-last --create-if-none --body "$N pendientes por investigar"\n',
              '          gh pr comment "$PR" --edit-last --create-if-none --body "$N pendientes por investigar"\n'
              '          curl -X PUT -H "Authorization: Bearer $GH_TOKEN" https://api.github.com/repos/$GH_REPO/pulls/$PR/merge\n')
    assert guarda_red("mensual.yml", t)
    assert any(g("mensual.yml", t) for g in GUARDAS)


# --- R47/R50: la rama y el mes (hora de Chile), validados -----------------------------------------


def test_el_mes_y_la_fecha_de_la_corrida_son_de_hora_de_chile():
    for nombre in ("mensual.yml", "render.yml"):
        t = sin_comentarios(leer_todos()[nombre])
        assert "TZ=America/Santiago date +%F" in t, nombre
        assert "date -u" not in t, nombre
    m = sin_comentarios(leer_todos()["mensual.yml"])
    assert 'MES="$(TZ=America/Santiago date +%Y-%m)"' in m
    for comando in comandos(m):
        if "-m acera.cli" in comando:
            assert '--fecha "$(TZ=America/Santiago date +%F)"' in comando or "--fecha \"$HOY\"" in comando, comando


def test_mensual_reutiliza_la_rama_del_pr_abierto_y_solo_si_es_del_mismo_repo():
    m = sin_comentarios(leer_todos()["mensual.yml"])
    assert "gh pr list --state open --base main" in m and "headRefName" in m
    assert "isCrossRepository | not" in m  # un PR desde un fork no elige la rama
    assert "^datos/[0-9]{4}-[0-9]{2}$" in m and "sort | last" in m
    assert guarda_rama("mensual.yml", leer_todos()["mensual.yml"]) == []


def test_render_valida_el_nombre_de_la_rama_antes_de_todo():
    r = leer_todos()["render.yml"]
    primero = pasos(jobs(r)["render"])[0]
    assert RAMA_VALIDA in primero and "id: rama" in primero
    assert sin_comentarios(r).count("RAMA: ${{ github.ref_name }}") == 1
    assert guarda_rama("render.yml", r) == []


RAMA_MALAS = [
    'RAMA=main',
    'RAMA="$GITHUB_HEAD_REF"',
    'export RAMA=main',
    'echo "RAMA=main" >> "$GITHUB_ENV"',
    'echo RAMA=main >> $GITHUB_ENV',
    "printf 'RAMA=%s\\n' x >> \"$GITHUB_ENV\"",
    'RAMA="datos/$MES" git push origin "$RAMA"',
    'read RAMA',
    'printf -v RAMA "%s" x',
    'for RAMA in main x; do true; done',
    'RAMA=$(git branch --show-current)',
]


@pytest.mark.parametrize("linea", RAMA_MALAS)
@pytest.mark.parametrize("nombre", ["mensual.yml", "render.yml"])
def test_mutacion_asignacion_de_rama_rechazada(nombre, linea):
    assert guarda_rama(nombre, inyectar(leer_todos()[nombre], linea))


def test_mutaciones_de_la_clave_rama_y_de_la_validacion_rechazadas():
    for antes, despues in [
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.head_ref }}"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: main"),
        ("RAMA: ${{ github.ref_name }}", "RAMA: ${{ github.ref_name }}\n      RAMA: ${{ github.ref_name }}"),
    ]:
        assert guarda_rama("render.yml", mutar("render.yml", antes, despues)), despues
    assert guarda_rama("mensual.yml", mutar(
        "mensual.yml", "        run: |\n          IDS=base/estado",
        "        env:\n          RAMA: main\n        run: |\n          IDS=base/estado"))
    # sin la validación, o con la validación después de exportar la rama
    assert guarda_rama("mensual.yml", mutar("mensual.yml", RAMA_VALIDA, "grep -q x"))
    assert guarda_rama("render.yml", mutar("render.yml", RAMA_VALIDA, "grep -q x"))
    m = leer_todos()["mensual.yml"]
    validacion = re.search(r"          if ! printf .*?\n          fi\n", m, flags=re.S).group(0)
    tarde = m.replace(validacion, "", 1).replace(
        "      - name: Procesar\n", "          " + validacion.strip() + "\n      - name: Procesar\n", 1)
    assert tarde != m and guarda_rama("mensual.yml", tarde)  # validar después de usarla no vale
    sin_condicion = m.replace(
        "        if: steps.previo.outputs.cambio == 'true' && steps.rama.outputs.valida == 'true'\n"
        "        run: |\n          git add", "        if: steps.previo.outputs.cambio == 'true'\n        run: |\n          git add", 1)
    assert sin_condicion != m and guarda_rama("mensual.yml", sin_condicion)
    r = leer_todos()["render.yml"]
    sin_condicion = r.replace("        if: steps.rama.outputs.valida == 'true'\n        run: |\n          git config",
                              "        run: |\n          git config", 1)
    assert sin_condicion != r
    # configurar git no usa RAMA: la guarda exige la condición solo donde se usa la rama
    sin_push = r.replace("      - name: Commit y push a la misma rama (sin force)\n        if: steps.rama.outputs.valida == 'true'\n",
                         "      - name: Commit y push a la misma rama (sin force)\n", 1)
    assert sin_push != r and guarda_rama("render.yml", sin_push)


# --- simulación del paso "Elegir la rama" con un repo bare y un `gh` de pega ----------------------

FAKE_GH = """#!/usr/bin/env bash
# `gh pr list ... --jq FILTRO`: devuelve $PRS_JSON filtrado con jq, como haría gh
while [ $# -gt 0 ]; do
  if [ "$1" = "--jq" ]; then filtro="$2"; fi
  shift
done
jq -r "$filtro" "$PRS_JSON"
"""
FAKE_DATE = """#!/usr/bin/env bash
echo "TZ=$TZ" >> "$FECHAS_LOG"
case "$*" in
  "+%Y-%m") echo "$MES_SIMULADO" ;;
  "+%F") echo "$HOY_SIMULADO" ;;
  *) exec /bin/date "$@" ;;
esac
"""


def _git(cwd, *args):
    import subprocess
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True, env={"GIT_CONFIG_GLOBAL": "/dev/null", "HOME": str(cwd),
                                          "PATH": "/usr/bin:/bin:/usr/local/bin",
                                          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
                                          "GIT_COMMITTER_NAME": "t",
                                          "GIT_COMMITTER_EMAIL": "t@x"}).stdout


def _script_elegir_rama() -> str:
    bloques = [b for b in bloques_run(leer_todos()["mensual.yml"]) if "TZ=America/Santiago date +%Y-%m" in b]
    assert len(bloques) == 1
    return bloques[0] + "\n"


def _simular(tmp_path, prs: list[dict], mes: str, hoy: str, ramas_remotas: dict[str, str]):
    """Repo bare con main (entrada/ nueva) y las ramas remotas dadas; ejecuta el paso real."""
    import json
    import os
    import shutil
    import subprocess
    if shutil.which("jq") is None:
        pytest.skip("jq no está instalado")
    bare, trabajo, bin_ = tmp_path / "origin.git", tmp_path / "trabajo", tmp_path / "bin"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    semilla = tmp_path / "semilla"
    _git(tmp_path, "init", "-q", "-b", "main", str(semilla))
    (semilla / "entrada").mkdir()
    (semilla / "entrada" / "mapa.csv").write_text("viejo\n", encoding="utf-8")
    _git(semilla, "add", "-A")
    _git(semilla, "commit", "-q", "-m", "base")
    for rama, archivo in ramas_remotas.items():
        _git(semilla, "switch", "-q", "-c", rama, "main")
        (semilla / archivo).write_text("investigación\n", encoding="utf-8")
        _git(semilla, "add", "-A")
        _git(semilla, "commit", "-q", "-m", "investigación")
        _git(semilla, "switch", "-q", "main")
    (semilla / "entrada" / "mapa.csv").write_text("nuevo\n", encoding="utf-8")
    _git(semilla, "commit", "-q", "-am", "csv nuevo")
    _git(semilla, "remote", "add", "origin", str(bare))
    _git(semilla, "push", "-q", "origin", "--all")
    _git(tmp_path, "clone", "-q", str(bare), str(trabajo))
    bin_.mkdir()
    for nombre, texto in (("gh", FAKE_GH), ("date", FAKE_DATE)):
        (bin_ / nombre).write_text(texto, encoding="utf-8")
        (bin_ / nombre).chmod(0o755)
    (tmp_path / "prs.json").write_text(json.dumps(prs), encoding="utf-8")
    entorno = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path),
               "GIT_CONFIG_GLOBAL": "/dev/null",
               "PRS_JSON": str(tmp_path / "prs.json"), "FECHAS_LOG": str(tmp_path / "fechas.log"),
               "MES_SIMULADO": mes, "HOY_SIMULADO": hoy,
               "GITHUB_ENV": str(tmp_path / "env.txt"), "GITHUB_OUTPUT": str(tmp_path / "out.txt")}
    (tmp_path / "env.txt").write_text("")
    (tmp_path / "out.txt").write_text("")
    script = tmp_path / "paso.sh"
    script.write_text(_script_elegir_rama(), encoding="utf-8")
    r = subprocess.run(["bash", "-e", str(script)], cwd=trabajo, env=entorno,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    salida = dict(linea.split("=", 1) for linea in (tmp_path / "out.txt").read_text().splitlines())
    ambiente = dict(linea.split("=", 1) for linea in (tmp_path / "env.txt").read_text().splitlines())
    return trabajo, salida, ambiente


def pr(rama, cruzado=False):
    return {"headRefName": rama, "isCrossRepository": cruzado}


def test_simulacion_pr_de_diciembre_abierto_y_resubida_de_enero_reutiliza_la_rama(tmp_path):
    trabajo, salida, ambiente = _simular(
        tmp_path, [pr("datos/2026-12")], "2027-01", "2027-01-05",
        {"datos/2026-12": "investigacion-dic.txt"})
    assert salida == {"valida": "true"}
    assert ambiente == {"MES": "2026-12", "RAMA": "datos/2026-12", "HOY": "2027-01-05"}
    assert _git(trabajo, "branch", "--show-current").strip() == "datos/2026-12"
    assert (trabajo / "investigacion-dic.txt").is_file()  # la investigación de diciembre sigue
    assert (trabajo / "entrada" / "mapa.csv").read_text() == "nuevo\n"  # y trae el CSV de main
    assert "datos/2027-01" not in _git(trabajo, "branch", "-a")
    log = (tmp_path / "fechas.log").read_text()
    assert log.count("TZ=America/Santiago") == log.count("TZ=") >= 2


def test_simulacion_sin_pr_abierto_crea_la_rama_del_mes_desde_main(tmp_path):
    trabajo, salida, ambiente = _simular(tmp_path, [], "2027-01", "2027-01-05", {})
    assert salida == {"valida": "true"}
    assert ambiente == {"MES": "2027-01", "RAMA": "datos/2027-01", "HOY": "2027-01-05"}
    assert _git(trabajo, "branch", "--show-current").strip() == "datos/2027-01"
    assert (trabajo / "entrada" / "mapa.csv").read_text() == "nuevo\n"


def test_simulacion_rama_del_mes_que_ya_existe_se_reutiliza_sin_recrearla(tmp_path):
    trabajo, salida, ambiente = _simular(
        tmp_path, [], "2027-01", "2027-01-05", {"datos/2027-01": "ya-investigado.txt"})
    assert ambiente["RAMA"] == "datos/2027-01"
    assert (trabajo / "ya-investigado.txt").is_file()
    assert (trabajo / "entrada" / "mapa.csv").read_text() == "nuevo\n"


def test_simulacion_ignora_prs_de_forks_o_con_otro_nombre_y_elige_el_mas_reciente(tmp_path):
    prs = [pr("datos/2099-12", cruzado=True), pr("feature/x"), pr("datos/2026-11"),
           pr("datos/2026-12"), pr("datos/2026-12-extra"), pr("datos/26-12")]
    _, salida, ambiente = _simular(
        tmp_path, prs, "2027-01", "2027-01-05",
        {"datos/2026-11": "a.txt", "datos/2026-12": "b.txt"})
    assert ambiente["RAMA"] == "datos/2026-12" and salida == {"valida": "true"}


def test_simulacion_nombre_de_rama_invalido_termina_sin_hacer_nada_y_sin_error(tmp_path):
    trabajo, salida, ambiente = _simular(tmp_path, [], "mal;nombre", "2027-01-05", {})
    assert salida == {"valida": "false"} and ambiente == {}
    assert _git(trabajo, "branch", "--show-current").strip() == "main"


def test_el_token_solo_esta_en_los_pasos_que_ejecutan_gh():
    m = jobs(leer_todos()["mensual.yml"])["mensual"]
    con_token = [p.splitlines()[0] for p in pasos(m) if "GH_TOKEN" in p]
    assert len(con_token) == 3  # elegir rama, abrir PR, abrir Issue
    for paso in pasos(m):
        if "run:" in paso and "gh " not in paso:
            assert "GH_TOKEN" not in paso, paso.splitlines()[0]
    assert "GH_TOKEN" not in m.split("\n    steps:\n")[0]
    assert "persist-credentials: true" in m  # el push sigue usando las credenciales del checkout


def test_mutaciones_del_token_rechazadas():
    t = leer_todos()["mensual.yml"]
    # a nivel de job
    assert guarda_token("mensual.yml", t.replace(
        "    steps:\n", "    env:\n      GH_TOKEN: ${{ github.token }}\n    steps:\n", 1))
    # en un paso que no usa gh (Python)
    assert guarda_token("mensual.yml", t.replace(
        "      - name: Procesar\n", "      - name: Procesar\n        env:\n"
        "          GH_TOKEN: ${{ github.token }}\n", 1))
    # a nivel de workflow
    assert guarda_token("mensual.yml", t.replace(
        "\njobs:\n", "\nenv:\n  GH_TOKEN: ${{ github.token }}\n\njobs:\n", 1))
    r = leer_todos()["render.yml"]
    assert guarda_token("render.yml", r.replace(
        "      - name: Rehacer HTML, pendientes y resumen si cambiaron las entradas\n",
        "      - name: Rehacer HTML, pendientes y resumen si cambiaron las entradas\n"
        "        env:\n          GH_TOKEN: ${{ github.token }}\n", 1))


def test_rama_en_render_es_exactamente_la_del_env_del_job_y_en_mensual_no_hay_clave():
    """R50: de dónde sale RAMA queda fijado en el texto de los workflows."""
    render = jobs(leer_todos()["render.yml"])["render"]
    assert "    env:\n      RAMA: ${{ github.ref_name }}\n    steps:" in render
    for nombre, t in leer_todos().items():
        if nombre != "render.yml":
            assert not re.search(r"^\s*RAMA:", sin_comentarios(t), flags=re.M), nombre
    # en mensual la única forma de fijar RAMA (en los run) es la derivada/validada
    asignaciones = [ln.strip() for b in bloques_run(leer_todos()["mensual.yml"])
                    for ln in b.splitlines() if re.search(r"\bRAMA=", ln)]
    assert sorted(asignaciones) == sorted(['RAMA="datos/$MES"', 'RAMA="$ABIERTA"',
                                           'echo "RAMA=$RAMA"'])
