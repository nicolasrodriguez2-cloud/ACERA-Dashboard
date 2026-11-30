# Dashboard BESS Chile Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un pipeline mensual sin tokens (CSV de ACERA → validar → comparar → `pendientes.json` → `dashboard.html`) más un protocolo para que Claude investigue solo los pendientes.

**Architecture:** Paquete Python solo con biblioteca estándar (`src/acera/`) que lee el CSV, asigna ids persistentes, compara con el último mes aprobado y genera un `dashboard.html` autocontenido. El HTML trae sus datos en un JSON incrustado y calcula filtros y cobertura en el navegador con JS puro, sin CDN. Una GitHub Action ejecuta el pipeline y abre un PR en la rama `datos/AAAA-MM`; nunca escribe en `main`.

**Tech Stack:** Python 3.13 (stdlib), pytest, `pdftotext` (poppler), JS vanilla + SVG inline, `node --test`, GitHub Actions, Playwright (ya instalado) solo para una prueba de humo.

**Spec:** `docs/superpowers/specs/2026-11-30-dashboard-bess-chile-design.md` (aprobado sin cambios; el marcador `[tus cambios, o "ninguno"]` del mensaje de aprobación llegó sin rellenar y se tomó como "ninguno"). Contexto: `docs/superpowers/RESUMEN-para-nueva-sesion.md`.

## Global Constraints

- Rama de trabajo `claude/dashboard-bess-chile-design`; nunca push a `main`; Claude nunca fusiona PR; no crear PR salvo que Nicolás lo pida.
- Repo parte de cero: no se importan reglas, datos ni código de otros repos.
- HTML autocontenido: sin red, sin CDN, abre offline; todo inline.
- Python solo stdlib en `src/` (pytest solo para pruebas).
- Toda cifra de proveedor/EPC lleva `fuente_url` y `tipo_fuente` ∈ `oficial | empresa | prensa | inferencia | interno`. Sin fuente verificable: `sin_dato`, nunca se estima.
- `inferencia` no entra en el numerador principal de cobertura; `interno` solo se muestra con etiqueta "interno".
- Estados del filtro: `En Operación`, `En Pruebas`, `En Construcción`, `Aprobado`, `En Calificación`. Filtro por defecto: `En Operación` + `En Pruebas` (reconcilia con 5.802 MW).
- Con almacenamiento = `MW>0` o `MWh>0` o tecnología contiene `BESS` (405 proyectos en el CSV del 2026-11-30).
- Acceso respetuoso: no evadir bloqueos (anti-bot, captcha, user-agent falso, proxies, navegador sigiloso); respetar `robots.txt`; ante 401/403/429 parar sin reintentos; no rastrear `mapa.acera.cl` ni SEIA; sin Firecrawl, Scrapling stealth, Agent-Reach ni Google News RSS.
- Claves de API solo como secreto de GitHub, nunca en el repo.
- Nombres de archivos fijos (ver estructura); historial con fecha en `historial/AAAA-MM/`.
- Fecha de corrida inyectable (`--fecha AAAA-MM-DD`, por defecto hoy); `revisar_desde` = fecha + 90 días.
- El país vive en `config/pais.json`; no escribir "Chile" a fuego en el código.
- Tokens: Claude solo lee `pendientes.json` y fragmentos de ~300 caracteres; nunca el CSV ni el HTML.
- Commits terminan con las líneas de atribución que indique la sesión.

## Estructura de archivos

```
config/pais.json              país, estados, filtro por defecto, umbral_mwh=100, tolerancia=0.15
entrada/Mapa de Proyectos ACERA.csv   (se mueve desde la raíz con git mv)
entrada/boletines/            PDF mensuales; entrada/links.txt (respaldo B)
datos/{proveedores,byd_interno,alias,buscar,matriz_energia}.csv
estado/proyectos.csv          id persistente + clave de emparejamiento; estado/resumen.json
pendientes.json  dashboard.html  dashboard_sin_interno.html  historial/AAAA-MM/
src/acera/numeros.py          parse_numero
src/acera/lectura.py          Fila, leer_csv, esquema
src/acera/normalizar.py       normalizar, Alias, normalizar_region
src/acera/identidad.py        emparejar, asignar_ids
src/acera/comparar.py         validar, comparar
src/acera/datos.py            proveedores/BYD: cargar, resolver, vigentes
src/acera/pendientes.py       generar_pendientes
src/acera/boletin.py          leer_fila_bess, actualizar_matriz
src/acera/fragmentos.py       robots, descarga, fragmentos por coincidencia
src/acera/render.py           construir_datos, render_html, hash_entradas
src/acera/cli.py              validar | procesar | render | fragmentos | aprobar
plantilla/{dashboard.html,app.js,metricas.js,mapa.js,regiones.json}  y plantilla/tests/
tests/ (pytest) con tests/fixtures/
.github/workflows/mensual.yml
CLAUDE.md                     protocolo de investigación
```

## Review Focus

Entradas que el spec implica pero que ninguna tarea cubre por sí sola; cada una tiene su prueba en la tarea indicada.

1. **Números en formatos mezclados** (`19,06`, `560.00000`, `.00000`, `1.234,5`, vacío, texto basura): no revientan; devuelven `None` o el valor correcto, nunca `NaN`. → Task 1.
2. **Claves duplicadas** (`Url SEIA` repetida o vacía; mismo `Nombre+Titular` en varias filas): dos proyectos distintos no se fusionan y los ids no cambian entre corridas. → Task 3.
3. **Texto con `</script>`, `<`, comillas o `&` en nombres de proyecto/proveedor** dentro del JSON incrustado: el HTML no se rompe ni ejecuta nada. → Task 9.
4. **Filtro que deja 0 proyectos** (o todos sin MWh): cobertura y % BYD muestran "—", no `NaN`/`Infinity`. → Task 8.
5. **CSV con columnas renombradas/faltantes, vacío o con totales fuera de ±15 %**: se aborta con alerta y no se escribe un dashboard parcial. → Task 3 y Task 11.

---

### Task 1: Andamiaje, números y lectura del CSV

**Files:**
- Create: `pyproject.toml`, `config/pais.json`, `src/acera/__init__.py`, `src/acera/numeros.py`, `src/acera/lectura.py`, `tests/test_numeros.py`, `tests/test_lectura.py`, `.gitignore` (`.superpowers/`, `__pycache__/`, `.pytest_cache/`)
- Move: `Mapa de Proyectos ACERA.csv` → `entrada/Mapa de Proyectos ACERA.csv` (`git mv`)

**Interfaces:**
- Produces:
  - `parse_numero(s: str | None) -> float | None`
  - `@dataclass(frozen=True) class Fila` con `fila:int` (línea del CSV, desde 2), `nombre, estado, titular, fecha_estado, tecnologia, segmento, sistema, region, clasificacion, url_seia: str`, `incluye_almacenamiento: bool`, `mw, mw_alm, mwh: float | None`, y propiedad `tiene_almacenamiento: bool`
  - `COLUMNAS_ESPERADAS: tuple[str, ...]` (las 17 del spec §5)
  - `leer_csv(ruta: Path) -> list[Fila]`; lanza `EsquemaError(faltantes: list[str])` si falta alguna columna esperada
  - `config/pais.json` con claves `pais`, `estados`, `estados_por_defecto`, `umbral_mwh` (100), `tolerancia` (0.15), `dias_revision` (90)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_numeros.py
@pytest.mark.parametrize("s,esperado", [
    ("19,06", 19.06), ("560.00000", 560.0), (".00000", 0.0), ("", None),
    (None, None), ("1.234,5", 1234.5), ("abc", None), ("  7,5 ", 7.5)])
def test_parse_numero(s, esperado): assert parse_numero(s) == esperado

# tests/test_lectura.py  (usa el CSV real de entrada/)
def test_total_filas(): assert len(leer_csv(CSV)) == 1829
def test_con_almacenamiento_405(): assert sum(f.tiene_almacenamiento for f in leer_csv(CSV)) == 405
def test_reconcilia_5802_mw_y_19176_mwh():
    sel = [f for f in leer_csv(CSV) if f.tiene_almacenamiento and f.estado in ("En Operación", "En Pruebas")]
    assert round(sum(f.mw_alm or 0 for f in sel)) == 5802
    assert round(sum(f.mwh or 0 for f in sel)) == 19176
def test_24_con_mw_sin_mwh():
    assert sum(1 for f in leer_csv(CSV) if (f.mw_alm or 0) > 0 and not f.mwh) == 24
def test_columna_faltante(tmp_path): # CSV sin "Región" → EsquemaError con faltantes == ["Región"]
```

- [ ] **Step 2: Run to verify failure**

Run: `python3 -m pytest tests/test_numeros.py tests/test_lectura.py -q`
Expected: FAIL (`ModuleNotFoundError: acera`)

- [ ] **Step 3: Implement**

`git mv` el CSV a `entrada/`. `pyproject.toml` con `pythonpath = ["src"]` para pytest. `parse_numero`: quita espacios; si tiene `,` entonces `.` son miles y `,` es decimal; si no, `.` es decimal; fallo de `float()` → `None`. `leer_csv` abre con `utf-8-sig`, valida columnas contra `COLUMNAS_ESPERADAS`, `incluye_almacenamiento = (valor == "Sí")`.

- [ ] **Step 4: Run to verify pass** — mismo comando. Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "feat: lectura del CSV de ACERA con números en formatos mezclados"
```

---

### Task 2: Normalización, alias y regiones

**Files:**
- Create: `src/acera/normalizar.py`, `datos/alias.csv` (cabecera `tipo,variante,canonico`; `tipo` ∈ `titular|proveedor|region|proyecto`; `proyecto` guarda nombres comerciales distintos del nombre de SEIA), `tests/test_normalizar.py`

**Interfaces:**
- Consumes: `Fila` (Task 1)
- Produces:
  - `normalizar(texto: str) -> str` (minúsculas, sin tildes, sin puntuación, espacios colapsados, sin sufijos societarios `s.a.`, `spa`, `ltda`, `limitada`)
  - `class Alias`: `Alias.cargar(ruta: Path) -> Alias`; `.canonico(tipo: str, texto: str) -> str` (devuelve el canónico tal como está escrito en `alias.csv` si la variante normalizada existe; si no, `texto.strip()`; la comparación siempre se hace con `normalizar(...)`)
  - `normalizar_region(r: str) -> str` → nombre corto canónico de las 16 regiones, p. ej. `"Gral. Bdo O'higgins"` → `"O'Higgins"`, `"Magallanes y de la Antártica Chilena"` → `"Magallanes"`; región desconocida lanza `ValueError`

- [ ] **Step 1: Failing tests**

```python
def test_variantes_engie(): assert normalizar("ENGIE Energía Chile S.A.") == normalizar("Engie Energia Chile S.A")
def test_alias_gana(tmp_path): # alias.csv: titular,"enel generacion chile sa","enel" → Alias.canonico("titular","Enel Generación Chile S.A.") == "enel"
def test_16_regiones_del_csv(): assert len({normalizar_region(f.region) for f in leer_csv(CSV)}) == 16
def test_region_desconocida(): with pytest.raises(ValueError): normalizar_region("Narnia")
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_normalizar.py -q` → FAIL
- [ ] **Step 3: Implement** con `unicodedata.normalize("NFKD")`. Tabla de las 16 regiones como dict en `normalizar.py` (clave = nombre exacto del CSV).
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: normalización de nombres, alias y regiones"`

---

### Task 3: Id persistente, comparación mes a mes y validación

**Files:**
- Create: `src/acera/identidad.py`, `src/acera/comparar.py`, `tests/test_identidad.py`, `tests/test_comparar.py`, `tests/fixtures/mes_a.csv`, `tests/fixtures/mes_b.csv` (mini CSV de ~12 filas con duplicados de `Url SEIA`, `Nombre+Titular` repetido y `Url SEIA` vacía)

**Interfaces:**
- Consumes: `Fila`, `Alias`, `normalizar_region`
- Produces:
  - `@dataclass class Registro`: `id: str` (`P0001`…), `clave_url, nombre, titular, nombre_norm, titular_norm, region, tecnologia: str` (`nombre` y `titular` = texto original del CSV, para mostrar), `estado: str`, `mw_alm, mwh: float | None`, `retirado: bool`
  - `leer_estado(dir: Path) -> list[Registro]` / `escribir_estado(dir: Path, regs: list[Registro]) -> None` (`estado/proyectos.csv`); `leer_estado` devuelve `[]` si el directorio o el archivo no existen (primer mes)
  - `emparejar(filas: list[Fila], previos: list[Registro], alias: Alias) -> Emparejamiento` con `.pares: dict[int, str]` (fila → id), `.nuevos: list[int]`, `.retirados: list[str]`, `.posibles_renombres: list[tuple[str, int]]`. Cascada: (1) `Url SEIA` única en ambos meses; (2) nombre+titular normalizados + región; (3) nombre normalizado + región + tecnología. Cada fila usa un id una sola vez.
  - `asignar_ids(filas, previos, alias) -> tuple[list[Registro], dict[int, str]]` (registros, y el mapa fila→id de TODAS las filas; ids nuevos = máx. existente + 1, asignados en orden estable `(nombre_norm, titular_norm, region, fila)`; retirados se conservan con `retirado=True`)
  - `validar(filas: list[Fila], resumen_previo: dict | None, tolerancia: float) -> list[str]` (lista de errores; vacía si OK). Chequea: archivo no vacío; total de proyectos y MWh con almacenamiento dentro de ±`tolerancia` del `estado/resumen.json` previo (sin previo: solo no vacío). `estado/resumen.json` = `{"proyectos": int, "mwh_alm": float}`.
  - `comparar(...) -> dict` con `nuevos`, `retirados`, `cambios_estado: list[{id, de, a}]`, `posibles_renombres`

- [ ] **Step 1: Failing tests**

```python
def test_url_duplicada_no_fusiona(): # 2 filas con la misma Url SEIA → cada una recibe id distinto
def test_nombre_titular_repetido_ids_distintos(): ...
def test_ids_estables_entre_corridas(): # asignar_ids dos veces con los previos de la primera → mismos ids, 0 nuevos
def test_fila_nueva_y_retirado_se_conserva(): ...
def test_posible_renombre(): # desaparece "Solar X" y aparece "Solar X II" en la misma región → posibles_renombres no vacío y NO se reinvestiga (queda como nuevo marcado)
def test_cambio_de_estado(): ...
def test_validar_totales_fuera_de_rango(): # resumen previo 400 proyectos, CSV con 100 → error
def test_validar_csv_vacio(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_identidad.py tests/test_comparar.py -q` → FAIL
- [ ] **Step 3: Implement.** `Url SEIA` cuenta como clave solo si aparece una vez en el mes actual y una vez en el previo. "Posible renombre" = nombre con similitud `difflib.SequenceMatcher.ratio() ≥ 0.8` en la misma región entre un retirado y un nuevo.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: id persistente, comparación mensual y validación del CSV"`

---

### Task 4: Datos de proveedores y panel BYD (lectura, precedencia, vigencia)

**Files:**
- Create: `src/acera/datos.py`, `datos/proveedores.csv`, `datos/byd_interno.csv` (solo cabeceras), `tests/test_datos.py`

**Interfaces:**
- Consumes: `Registro`, `Alias`
- Produces:
  - `proveedores.csv` cabecera: `id_proyecto,campo,valor,fuente_url,tipo_fuente,fecha,estado,revisar_desde,cita,fecha_fuente`; `campo` ∈ `bateria|epc|bop`; `estado` ∈ `confirmado|sin_dato`; `cita` = frase literal de la fuente (obligatoria si `confirmado` y no `interno`); `fecha_fuente` = fecha de publicación de la fuente (AAAA-MM-DD, puede ir vacía si no se conoce)
  - `byd_interno.csv` cabecera: `proyecto,titular,rol,MWh_BYD,estado,nota`; `rol` ∈ `proveedor_baterias|epc`
  - `@dataclass Dato`: `id_proyecto, campo, valor, fuente_url, tipo_fuente, fecha, estado, revisar_desde, cita, fecha_fuente: str`, `interno: bool`, `mwh_byd: float | None` (solo en filas internas, desde `MWh_BYD`)
  - `cargar_proveedores(ruta: Path) -> list[Dato]` (error si `confirmado` sin `fuente_url`, con `tipo_fuente` inválido, o sin `cita` cuando no es `interno`)
  - `asociar_byd(ruta: Path, regs: list[Registro], alias: Alias) -> tuple[list[Dato], list[dict]]` — segundo valor: filas "sin asociar" (cero o más de una coincidencia por nombre normalizado + titular); no adivina
  - `resolver(datos: list[Dato], con_interno: bool) -> tuple[dict[tuple[str, str], Dato], list[dict]]` — un dato vigente por `(id, campo)`. Precedencia `oficial > empresa > prensa`; `inferencia` queda marcada; con `con_interno=True` gana `interno` sobre público (etiquetado); segundo valor: discrepancias con ambas URL.
  - `vencidos(datos, hoy: date) -> list[Dato]` (`sin_dato` con `revisar_desde <= hoy`)
  - `calcular_revisar_desde(fecha: date, dias: int = 90) -> date`

- [ ] **Step 1: Failing tests**

```python
def test_confirmado_sin_url_es_error(): ...
def test_confirmado_publico_sin_cita_es_error(): ...  # interno sí puede ir sin cita
def test_oficial_gana_a_prensa_y_se_marca_discrepancia(): ...
def test_interno_gana_solo_con_interno(): # resolver(..., True) devuelve interno; resolver(..., False) devuelve el público
def test_inferencia_marcada_no_confirmada(): ...
def test_byd_ambiguo_queda_sin_asociar(): # dos proyectos con el mismo nombre normalizado y sin titular → 1 fila sin asociar, 0 datos
def test_sin_dato_vence_a_los_90_dias(): # fecha 2026-11-30 → revisar_desde 2027-02-28; vencidos(hoy=2027-02-28) lo incluye, 2027-02-27 no
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_datos.py -q` → FAIL
- [ ] **Step 3: Implement.** `RANGO = {"oficial": 3, "empresa": 2, "prensa": 1, "inferencia": 0}`.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: datos de proveedores, panel BYD interno y precedencia de fuentes"`

---

### Task 5: Generador de `pendientes.json`

**Files:**
- Create: `src/acera/pendientes.py`, `tests/test_pendientes.py`

**Interfaces:**
- Consumes: `Registro`, `Dato`, `vencidos`, `comparar` (dict), config `umbral_mwh`
- Produces: `generar_pendientes(regs: list[Registro], datos: list[Dato], cmp: dict, hoy: date, umbral_mwh: float = 100) -> list[dict]`; cada elemento `{id, nombre, titular, mwh, region, motivo}` (solo esos campos, para minimizar tokens), `motivo` ∈ `nuevo | cambio_estado | sin_proveedor_grande | sin_dato_vencido`. Orden: `mwh` descendente. Sin duplicar ids; no incluye proyectos con `bateria` confirmada ni retirados ni `sin_dato` vigente.

- [ ] **Step 1: Failing tests**

```python
def test_grande_sin_proveedor_entra(): ...
def test_confirmado_no_se_reinvestiga(): ...
def test_sin_dato_vigente_no_entra_y_vencido_si(): ...
def test_orden_por_mwh_desc_y_solo_campos_minimos(): assert set(item) == {"id","nombre","titular","mwh","region","motivo"}
def test_csv_sin_cambios_sin_pendientes_nuevos(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_pendientes.py -q` → FAIL
- [ ] **Step 3: Implement** (un solo recorrido; un id con varios motivos conserva el primero en el orden `nuevo, cambio_estado, sin_dato_vencido, sin_proveedor_grande`).
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: generación de pendientes.json"`

---

### Task 6: Peso del BESS en la matriz (boletín PDF)

**Files:**
- Create: `src/acera/boletin.py`, `tests/test_boletin.py`, `tests/fixtures/boletin_agosto.txt` (texto sintético que imita `pdftotext -layout`, con la fila `BESS`; el formato real aún no se ha visto: el parser es tolerante a espacios y se valida con el primer PDF real que suba Nicolás)

**Interfaces:**
- Produces:
  - `leer_fila_bess(texto: str) -> tuple[str, float, float] | None` → `(periodo "AAAA-MM", GWh, porcentaje)`, p. ej. `("2026-08", 562.0, 7.2)`. Periodo desde el título "Tabla 1: Generación de energía eléctrica SEN <Mes-AA>". `None` si no encuentra la fila.
  - `actualizar_matriz(dir_boletines: Path, csv_salida: Path) -> list[str]` — corre `pdftotext -layout` sobre cada PDF, agrega periodos nuevos a `datos/matriz_energia.csv` (`periodo,gwh_bess,pct_electricidad`), devuelve avisos (PDF ilegible, fila no encontrada). No falla si no hay PDFs.
  - `ultimo_valor(csv: Path) -> dict | None`

- [ ] **Step 1: Failing tests**

```python
def test_agosto(): assert leer_fila_bess(AGOSTO_TXT) == ("2026-08", 562.0, 7.2)
def test_coma_decimal_y_miles(): # "584 7,9 %" → ("2026-09", 584.0, 7.9)
def test_sin_fila_bess(): assert leer_fila_bess("nada") is None
def test_sin_pdfs_no_falla(tmp_path): assert actualizar_matriz(tmp_path, tmp_path/"m.csv") == []
def test_ultimo_valor_si_falta_el_mes(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_boletin.py -q` → FAIL
- [ ] **Step 3: Implement** con `subprocess.run(["pdftotext","-layout",pdf,"-"])`. Meses en español → número en un dict.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: lectura del peso del BESS desde el boletín mensual"`

---

### Task 7: Constructor de datos del dashboard

**Files:**
- Create: `src/acera/render.py` (parte datos), `tests/test_render_datos.py`

**Interfaces:**
- Consumes: todo lo anterior
- Produces:
  - `construir_datos(filas, regs, pares, resueltos, matriz, hoy, con_interno: bool) -> dict` con claves: `generado` (fecha), `con_interno`, `estados`, `estados_por_defecto`, `proyectos: list[{id,nombre,estado,tecnologia,mw,mw_alm,mwh,titular,region,bateria:{valor,url,tipo,interno,mwh_byd}|null,epc:{...}|null,bop:{...}|null}]` (`titular` canonizado con alias; `region` con `normalizar_region`; todas las filas del CSV tal como están), `matriz:{periodo,gwh,pct}|null`, `discrepancias`, `sin_asociar`.
  - `hash_entradas(raiz: Path) -> str` — sha256 de CSV + boletines + `datos/*.csv` + `entrada/links.txt` (orden de rutas estable; archivos ausentes ignorados).

- [ ] **Step 1: Failing tests**

```python
def test_sin_interno_no_trae_datos_internos(): # ningún valor con interno=True y "interno" ausente del JSON serializado
def test_titular_unificado_por_alias(): ...
def test_hash_cambia_solo_si_cambia_una_entrada(tmp_path): ...
def test_proyectos_sin_mwh_conservan_none(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_render_datos.py -q` → FAIL
- [ ] **Step 3: Implement** (funciones puras; sin escribir archivos).
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: construcción de datos y hash de entradas para el dashboard"`

---

### Task 8: Métricas del navegador (filtros, cobertura, % BYD)

**Files:**
- Create: `plantilla/metricas.js`, `plantilla/tests/metricas.test.js`, `plantilla/tests/fixtures.js`

**Interfaces:**
- Produces (módulo UMD: `module.exports` en node y `window.Metricas` en navegador):
  - `filtrar(proyectos, {estados: string[], tecnologia?: string, busqueda?: string, soloAlmacenamiento?: boolean}) -> proyecto[]`
  - `tarjetas(sel) -> {proyectos, mwGeneracion, mwAlm, mwhAlm}`
  - `cobertura(sel, campo: "bateria"|"epc") -> {mwhConProveedor, mwhTotal, pctMwh, proyectosConDato, proyectosTotal, sinMwh}` — denominador = MWh de proyectos del filtro con MWh; los con MW pero sin MWh van a `sinMwh` y se excluyen; `sin_dato` cuenta en denominador, no en numerador; `inferencia` no entra al numerador.
  - `porProveedor(sel, campo) -> [{valor, mwh, mw, proyectos}]` ordenado desc
  - `pesoBYD(sel) -> {mwhBYD, pctSobreTotal, pctSobreIdentificado}` (dos denominadores rotulados; `null` donde el denominador es 0; un proyecto es de BYD si `bateria.valor.trim().toLowerCase() === "byd"` y su MWh es `bateria.mwh_byd ?? mwh`)
- Formateo: `fmt(null) === "—"`.

- [ ] **Step 1: Failing tests** (`node --test plantilla/tests/*.test.*`)

```js
test("filtro por defecto reconcilia", ...) // fixture mínimo; cifras calculadas a mano en el fixture
test("sin_dato en denominador, no en numerador", ...)
test("inferencia no entra al numerador", ...)
test("proyectos con MW sin MWh se cuentan aparte", ...)
test("filtro vacío no produce NaN ni Infinity", () => { /* pct* === null, fmt(null) === "—" */ })
test("pctBYD con dos denominadores", ...)
```

- [ ] **Step 2: Run** `node --test plantilla/tests/*.test.*` → FAIL
- [ ] **Step 3: Implement** funciones puras; sin DOM.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: métricas del dashboard (filtros, cobertura, peso de BYD)"`

---

### Task 9: Plantilla HTML, gráficos y tabla

**Files:**
- Create: `plantilla/dashboard.html`, `plantilla/app.js`, `tests/test_render_html.py`, `plantilla/tests/humo.test.mjs`, `tests/render_fixture.py`
- Modify: `src/acera/render.py` (agregar `render_html`)

**Interfaces:**
- Consumes: `construir_datos` (Task 7), `Metricas` (Task 8)
- Produces: `render_html(datos: dict, plantilla_dir: Path) -> str` — inyecta `datos` como `<script type="application/json" id="datos">` con `<` y ` / ` escapados (`json.dumps(...).replace("<", "\\u003c")`), e inlinea, en ese orden y omitiendo los que aún no existan, `metricas.js`, `mapa.js`, `app.js` y CSS; incrusta `regiones.json` como `<script type="application/json" id="regiones">` si existe. Sin ninguna URL `http(s)://` de recursos externos.
- UI (spec §2): tarjetas; filtros por estado (por defecto Operación + Pruebas); dona de tecnología (clic filtra); barras apiladas de generadoras; dona de proveedores de baterías con % de cobertura; barras de EPC/BoP con N.º de proyectos con constructora; tabla con búsqueda y columnas del spec; panel BYD (no al centro) con etiqueta "interno" cuando corresponde y los dos denominadores rotulados; tarjeta del peso del BESS rotulada con el mes del boletín ("sin dato" si no hay). Gráficos en SVG inline escrito a mano. Paleta con contraste suficiente y modo claro/oscuro con `prefers-color-scheme`.

- [ ] **Step 1: Failing tests**

```python
def test_html_autocontenido(): # sin "src=\"http", "href=\"http", "@import", "cdn"
def test_nombre_con_script_no_rompe(): # proyecto "A</script><script>alert(1)</script>" → "</script><script>alert" no aparece en el HTML y json.loads del bloque devuelve el nombre intacto
# plantilla/tests/humo.test.mjs (Playwright de Node; Python no lo tiene). Genera el HTML con `python3 tests/render_fixture.py OUT`.
test("humo navegador", ...) // Playwright chromium: abre file://…/dashboard.html con datos de fixture; 0 errores de consola; 0 peticiones de red; tarjetas visibles; escribir en la búsqueda reduce las filas de la tabla; tras desmarcar todos los estados aparece "—" en lugar de NaN
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_render_html.py -q && node --test plantilla/tests/*.test.*` → FAIL
- [ ] **Step 3: Implement.** Componentes de `app.js` separados por función (`dibujarTarjetas`, `dibujarDona`, `dibujarBarras`, `dibujarTabla`, `dibujarPanelBYD`); todo texto de datos entra con `textContent`, nunca `innerHTML`. Revisar el resultado en pantalla (captura a 1280 px y 390 px) antes del commit.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: plantilla del dashboard con gráficos, tabla y panel BYD"`

---

### Task 10: Mapa de Chile con proyectos

**Files:**
- Create: `plantilla/mapa.js`, `plantilla/regiones.json`, `tools/simplificar_regiones.py`, `plantilla/tests/mapa.test.js`
- Modify: `plantilla/dashboard.html`, `plantilla/app.js` (montar el mapa)

**Interfaces:**
- Produces: `Mapa.posicion(id: string, region: string, regiones: object) -> {x:number, y:number}` — posición **determinista** (hash del id) dentro del polígono de la región, referencial (el CSV no trae coordenadas); `Mapa.radio(mw: number|null) -> number` (área ∝ MW; `null` → radio mínimo). `plantilla/regiones.json`: `{ "<nombre corto de normalizar_region>": {"d": "<path SVG>", "bbox": [x0,y0,x1,y1]} }` para las 16 regiones.
- Fuente de polígonos: límites administrativos nivel 1 de Chile de una fuente abierta con licencia que permita redistribuir (p. ej. geoBoundaries `CHL ADM1`, CC BY 4.0; verificar la licencia antes de usar), simplificados por `tools/simplificar_regiones.py` a ≤ 150 KB; la atribución va en el pie del HTML. Si la descarga está bloqueada en el entorno, detenerse y pedir a Nicolás que suba el archivo fuente; no usar otra vía.

- [ ] **Step 1: Failing tests** (`node --test plantilla/tests/*.test.*`)

```js
test("posición determinista", ...)        // misma entrada → mismo punto
test("posición dentro del bbox de la región", ...)
test("radio crece con MW y null usa el mínimo", ...)
test("las 16 regiones del CSV existen en regiones.json", ...) // se lee la lista desde un fixture generado con normalizar_region
```

- [ ] **Step 2: Run** `node --test plantilla/tests/*.test.*` → FAIL
- [ ] **Step 3: Implement.** Rechazo por punto-en-polígono con semilla derivada del id (sin `Math.random`); fallback tras 50 intentos: centro del bbox.
- [ ] **Step 4: Run** → PASS; luego `node --test plantilla/tests/humo.test.mjs` (el mapa se dibuja sin errores) y captura visual.
- [ ] **Step 5: Commit** `git commit -m "feat: mapa de Chile con proyectos ubicados por región"`

---

### Task 11: CLI de punta a punta

**Files:**
- Create: `src/acera/cli.py`, `tests/test_cli.py`, `tests/fixtures/` (carpeta de proyecto mínima para correr el flujo)
- Create: `docs/PR-plantilla.md` (texto del PR/Issue que genera el CLI)

**Interfaces:**
- Consumes: Tasks 1–10
- Produces (`python3 -m acera.cli <cmd>`; todos aceptan `--raiz PATH` y `--fecha AAAA-MM-DD`):
  - `validar` → código 0/1; imprime errores
  - `procesar --base-diff DIR --base-ids DIR` → escribe `estado/` (`proyectos.csv`, `resumen.json`, `entradas.sha256`; un `--base-*` inexistente equivale a primer mes, sin previos), `datos/matriz_energia.csv`, `pendientes.json`, `dashboard.html`, `dashboard_sin_interno.html`, `historial/AAAA-MM/{CSV,dashboard.html}`, `docs/resumen-pr.md`. `--base-diff` = `estado/` de `main` (para reportar cambios y validar ±15 %); `--base-ids` = `estado/` de la rama actual si existe, si no el de `main` (así los ids no cambian entre corridas). Si falla `validar`, no escribe nada y devuelve 1 con el texto del Issue.
  - `render` → solo reconstruye los HTML si `hash_entradas` difiere del guardado en `estado/entradas.sha256`; si es igual, sale con 0 sin tocar archivos.
  - `resumen-pr.md` incluye: nuevos, retirados, cambios de estado, posibles renombres, "sin asociar" de BYD, discrepancias con ambas URL, "proyectos grandes sin proveedor", 10 filas de proveedores públicos elegidas al azar (semilla = fecha de corrida) para que Nicolás las audite, y la línea "N pendientes por investigar".

- [ ] **Step 1: Failing tests**

```python
def test_csv_identico_no_hace_nada(): # segunda corrida con mismos insumos → 0 archivos modificados, retorno 0
def test_dos_corridas_mismos_ids(): ...
def test_columnas_cambiadas_no_escribe_dashboard(): # retorno 1, sin dashboard.html nuevo, texto de alerta presente
def test_totales_fuera_de_rango_aborta(): ...
def test_resumen_pr_lista_pendientes(): ...
def test_fecha_inyectada_define_revisar_desde(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_cli.py -q` → FAIL
- [ ] **Step 3: Implement** con `argparse`. Escribir primero a un directorio temporal y mover al final, para no dejar salidas parciales.
- [ ] **Step 4: Run** `python3 -m pytest -q && node --test plantilla/tests/*.test.*` → todo PASS
- [ ] **Step 5: Commit** `git commit -m "feat: CLI de punta a punta (validar, procesar, render)"`

---

### Task 12: GitHub Action mensual

**Files:**
- Create: `.github/workflows/mensual.yml`, `tests/test_workflow.py`

**Interfaces:**
- Consumes: CLI (Task 11)
- Produces: workflow con tres disparadores:
  1. `push` a `main` con `paths: ["entrada/Mapa de Proyectos ACERA.csv"]` → ejecuta `validar`; si falla abre Issue `alerta-dashboard`; si pasa crea la rama `datos/AAAA-MM`, ejecuta `procesar --base-diff base/estado --base-ids base/estado`, hace commit y abre PR (usa `GITHUB_TOKEN`; permisos mínimos `contents: write`, `pull-requests: write`, `issues: write`) y comenta "N pendientes por investigar". Si el CSV es idéntico al de `estado/`, termina sin hacer nada.
  2. `push` a `datos/**` → `render` (solo rehace HTML si cambió `hash_entradas`); su commit con `GITHUB_TOKEN` no dispara otra corrida.
  3. Ninguno escribe en `main`. `main` se descarga en `base/` (`actions/checkout` con `path: base`, `ref: main`).
- El PR contiene `estado/` y `historial/AAAA-MM/` nuevos, de modo que al fusionar Nicolás quedan aprobados; hasta entonces la comparación sigue contra `main`.
- Instala `poppler-utils`; Python 3.13; sin `pip install` salvo pytest en un job de pruebas que corre en cada PR.

- [ ] **Step 1: Failing tests**

```python
def test_sin_push_a_main(): # inspecciona el texto del workflow (sin dependencia YAML); ningún paso hace "git push" a main ni "git push origin HEAD:main"
def test_disparadores_y_permisos(): ...
def test_pasos_usan_comandos_del_cli_que_existen(): # cada "python -m acera.cli <cmd>" del workflow es un subcomando real
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_workflow.py -q` → FAIL
- [ ] **Step 3: Implement** el workflow. Documentar en `README.md` el único ajuste manual de Nicolás: Settings → Actions → "Allow GitHub Actions to create and approve pull requests", más cómo subir el CSV y el boletín por la web de GitHub.
- [ ] **Step 4: Run** `python3 -m pytest tests/test_workflow.py -q` → PASS; `actionlint` si está disponible
- [ ] **Step 5: Commit** `git commit -m "ci: acción mensual que abre PR en datos/AAAA-MM"`

---

### Task 13: Herramientas de investigación y protocolo (`CLAUDE.md`)

**Files:**
- Create: `src/acera/fragmentos.py`, `src/acera/verificar.py`, `tests/test_fragmentos.py`, `tests/test_verificar.py`, `datos/buscar.csv`, `entrada/links.txt` (vacío), `CLAUDE.md` (corto: reglas y comandos), `.claude/skills/investigar-pendientes-bess/SKILL.md` (el protocolo completo; se carga solo al investigar)
- Modify: `src/acera/cli.py` (subcomandos `fragmentos` y `verificar-datos`)

**Interfaces:**
- Produces:
  - `permitido(url: str, agente: str, robots_txt: str) -> bool` (lee `robots.txt` con `urllib.robotparser`)
  - `descargar(url: str, ...) -> Descarga` con `.estado: int`, `.texto: str | None`, `.detenido: bool`; User-Agent honesto (`ACERA-Dashboard/1.0 (investigación de mercado BESS)`); ante 401/403/429 devuelve `detenido=True` y **no reintenta**; sin proxies ni cabeceras falsas
  - `fragmentos(texto: str, nombres: list[str], ancho: int = 300) -> list[str]` (coincidencia por `normalizar`; devuelve ventanas de ~300 caracteres)
  - CLI: `fragmentos --urls PATH_O_LISTA --pendientes pendientes.json` → imprime JSON `[{url, id, fragmento}]`; es lo único que Claude lee de cada artículo.
- `datos/buscar.csv` (`termino,tipo`, tipo ∈ `proveedor|epc`): lista inicial de proveedores globales de baterías (BYD, Tesla, Sungrow, Huawei, CATL, Hithium, Fluence, Wärtsilä, Samsung SDI, LG Energy Solution, Trina Storage, Jinko ESS, Power Electronics, SMA, EVE Energy, Envision); los EPC/BoP se agregan a partir de lo que encuentre el piloto, no se inventan. Tope de búsquedas por corrida: se fija en este archivo tras el piloto (`tope_busquedas` en `config/pais.json`).
  - `cita_en_texto(cita: str, texto: str) -> bool` (comparación con `normalizar`, tolerante a espacios y saltos de línea)
  - `cifras_coinciden(texto: str, mw: float | None, mwh: float | None, tolerancia: float = 0.15) -> bool | None` — `None` si el texto no trae cifras de MW/MWh; `False` si trae y ninguna cae dentro de ±`tolerancia` de las del CSV
  - `verificar_fila(dato: Dato, texto_fuente: str, reg: Registro, alias: Alias) -> list[str]` — lista de fallos (vacía si pasa): cita ausente en la fuente; no menciona al proyecto (nombre, alias `proyecto`) ni al titular; no menciona al proveedor; cifras incoherentes. Las filas `interno` no se verifican.
  - CLI `verificar-datos`: descarga la `fuente_url` de cada fila pública `confirmado` (con `descargar`), aplica `verificar_fila` e imprime fallos; código 1 si hay alguno.
- Búsqueda en dos direcciones: por proveedor/EPC (`datos/buscar.csv`) y, para los proyectos de ≥ 500 MWh, por proyecto + titular usando también los alias `proyecto`. Orden de preferencia de fuentes: hechos esenciales CMF, memorias y presentaciones de empresas, comunicados de proveedores, prensa del sector. La búsqueda web integrada se usa en modo estándar; el modo extendido solo si un proyecto grande queda sin resultados.
- Segundo verificador independiente: un subagente barato recibe solo la `cita` y los datos del proyecto (nombre, alias, titular, región, MW, MWh), sin la respuesta del primero, y responde sí/no; si no coincide, la fila queda `sin_dato`.
- `SKILL.md` del protocolo: qué buscar por proveedor/EPC; qué fuentes valen y su clase; cómo escribir filas en `datos/proveedores.csv` (con `cita` y `fecha_fuente`); "sin dato público" con `revisar_desde`; trabajar y hacer commit solo en `datos/AAAA-MM`; no fusionar; reglas de acceso respetuoso; subagentes baratos en tandas de 10 de mayor a menor MWh; nunca leer CSV ni HTML. `CLAUDE.md` solo resume reglas y apunta a la skill. Se prueba la skill con `superpowers:writing-skills` (escenario de presión: artículo con paywall o 403 → debe dejar `sin_dato`, no evadir).

- [ ] **Step 1: Failing tests** (servidor HTTP local con `http.server` en un hilo)

```python
def test_robots_disallow_no_descarga(): ...
def test_429_detiene_sin_reintento(): # el servidor cuenta peticiones: exactamente 1
def test_403_detiene(): ...
def test_user_agent_honesto(): ...
def test_fragmentos_300_caracteres_y_coincidencia_normalizada(): ...
def test_sin_coincidencia_devuelve_vacio(): ...
# tests/test_verificar.py
def test_cita_literal_presente_y_ausente(): ...
def test_cifras_dentro_y_fuera_de_15_porciento(): ...  # 200 MWh en CSV: texto "210 MWh" → True; "400 MWh" → False; sin cifras → None
def test_fila_sin_mencion_del_proyecto_falla(): ...
def test_alias_proyecto_cuenta_como_mencion(): ...
def test_interno_no_se_verifica(): ...
```

- [ ] **Step 2: Run** `python3 -m pytest tests/test_fragmentos.py -q` → FAIL
- [ ] **Step 3: Implement** con `urllib.request` (sin `requests`). Un solo intento por URL; timeout 15 s.
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `git commit -m "feat: herramientas de investigación con acceso respetuoso y protocolo en CLAUDE.md"`

---

### Task 14: Piloto con los 10 proyectos más grandes (parada obligatoria)

**Files:**
- Modify: `datos/proveedores.csv`, `datos/buscar.csv`, `config/pais.json` (`tope_busquedas`)
- Create: `docs/piloto-2026-11-30.md` (qué se buscó, cuánto cubrió, tokens/búsquedas gastadas)

Esta tarea no tiene prueba automática; su verificación es la revisión de Nicolás.

- [ ] **Step 1:** Ejecutar `procesar --fecha <hoy>` sobre el CSV real; confirmar `pytest` y `node --test` en verde y que `dashboard.html` muestra 5.802 MW con el filtro por defecto.
- [ ] **Step 2:** Con `pendientes.json`, tomar los 10 primeros (mayor MWh). Investigar según `CLAUDE.md` (búsqueda por proveedor/EPC → `fragmentos` → confirmar). Escribir filas con `fuente_url`, `tipo_fuente`, `fecha`; lo no hallado, `sin_dato` con `revisar_desde` = fecha + 90 días.
- [ ] **Step 3:** Correr `verificar-datos` y el segundo verificador independiente sobre las filas del piloto. Regenerar el HTML (`render`) y escribir `docs/piloto-2026-11-30.md` con: filas (valor, URL, clase, cita), cuántos de los 10 tienen dato verificable (referencia: ≥ 7), búsquedas usadas y tope propuesto. Medición con la verdad conocida: comparar lo hallado públicamente sobre BYD con `datos/byd_interno.csv` (aciertos, falsos positivos, omisiones). Incluir una muestra de filas para que Nicolás audite.
- [ ] **Step 4: PARADA.** Mostrar a Nicolás las filas y el informe; criterio de paso: **cero filas incorrectas en lo auditado** (la cobertura es solo referencia). No cargar el resto sin su OK explícito. En cada ciclo mensual posterior, `docs/resumen-pr.md` lista 10 filas elegidas al azar (semilla = fecha de corrida) para que Nicolás las revise.
- [ ] **Step 5:** Con el OK, correr la carga completa en tandas de 10 (mayor a menor MWh, hasta el umbral de 100 MWh), con subagentes baratos que devuelvan filas compactas; commit en `datos/AAAA-MM`. Commit: `git commit -m "data: piloto y carga inicial de proveedores"`.

---

## Autorrevisión

- **Cobertura del spec:** §2 → Tasks 8–10; §4 acceso y restricciones → Global Constraints + Task 13; §5 hechos → Task 1 (405 / 5.802 / 19.176 / 24); flujo mensual y GitHub → Tasks 11–12; datos del repo → estructura; investigación A/B → Task 13 (`links.txt` entra por el mismo filtro); tokens → Tasks 5 y 13; panel BYD, interno y dos versiones de HTML → Tasks 4, 7, 9; identidad, cobertura, fechas, contradicciones, inferencia → Tasks 3, 4, 8; peso en la matriz → Task 6; país en configuración → Task 1; piloto con parada → Task 14.
- **Interpretaciones que tomé al planear** (para que Nicolás las confirme al revisar):
  1. `estado/` y `historial/` viajan dentro del PR y se vuelven "aprobados" al fusionar; mientras tanto la comparación usa `estado/` de `main`. Es la forma de cumplir "la Action nunca escribe en `main`" y "`estado/` solo se actualiza al fusionar".
  2. Los ids de la rama se toman de `estado/` de la propia rama si existe, para que no cambien entre corridas del mismo PR.
  3. Gráficos y mapa en SVG a mano, sin librería, para mantener el HTML pequeño y offline.
  4. El CSV pasa de la raíz a `entrada/` con `git mv`. Si `main` conserva una copia en la raíz, hay que borrarla allí al fusionar.
  5. Nombres de módulos y columnas en español, siguiendo el spec.
- **Pendiente de fuera del código:** la licencia y fuente de los polígonos regionales (Task 10) se verifican al construir; si la descarga está bloqueada se pide el archivo a Nicolás.
