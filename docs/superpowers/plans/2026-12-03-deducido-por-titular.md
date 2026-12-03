# Clase `deducido` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Aceptar como evidencia el titular de una nota (proveedor + verbo en el titular, proyecto en la apertura), mostrarlo con «≈», contarlo en la cobertura y verificarlo mecánicamente.

**Architecture:** Un `tipo_fuente` nuevo, `deducido` (rango 1, entre `prensa` e `inferencia`), con su propio verificador (`verificar_deducido`) que usa el titular de la página (`Descarga.titular`) y una ventana de apertura. El dashboard ya cuenta todo dato que no sea `inferencia`; solo se agrega la marca visual, una cifra aparte y la sección del PR.

**Tech Stack:** Python 3 (solo biblioteca estándar, pytest), JavaScript sin dependencias (`node --test`), CSV.

**Spec:** `docs/superpowers/specs/2026-12-03-deducido-por-titular-design.md`

## Global Constraints

- Solo biblioteca estándar en `src/`; no escribir «Chile» en `src/` (el país vive en `config/pais.json`).
- `SKILL.md` ≤ 270 líneas; `referencias/cruces-y-capacidades.md` ≤ 125 líneas (lo prueba `tests/test_skill.py`); no editar `CLAUDE.md` (rompe pruebas).
- `proveedores.csv` conserva sus 10 columnas (`COLUMNAS_PROVEEDORES`).
- `RANGO = {"oficial": 4, "empresa": 3, "prensa": 2, "deducido": 1, "inferencia": 0}`; `RANGO_INTERNO` sube a 5.
- Ventana de apertura: `config["ventana_deducido"]` = 700 caracteres; cita ≤ 400 caracteres y ≥ `MIN_PALABRAS_CITA` (6) palabras; la cita empieza dentro del titular o a ≤ 300 caracteres después; la ventana cae dentro de los primeros 2.500 caracteres desde el inicio del titular.
- `config["palabras_cartera"]` = `["cartera", "portafolio", "portfolio", "proyectos", "projects", "plantas", "parques"]`.
- `datos/rechazos.csv` con columnas `id_proyecto,fuente_url`.
- Pruebas de referencia: `python3 -m pytest -q` (hoy todas pasan salvo que `datos/byd_interno.csv` pierda su encabezado) y `node --test plantilla/tests/*.test.*`.
- Commits con las líneas `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` y `Claude-Session: https://claude.ai/code/session_0126o2wuctmGJdhpENarRFRg`. Nunca fusionar ni hacer push a `main`.

## Review Focus

1. Un titular de cartera («Metlen firma 3 proyectos BESS…») no nombra ningún proyecto conocido: debe fallar por `palabras_cartera` (Task 4).
2. El titular aparece dos veces en la página (migas de pan y `<h1>`): basta una aparición que cumpla la posición (Task 4).
3. Una copia archivada sin línea `# ` (sin titular detectable): «no verificable», nunca confirmado (Task 4).
4. Un `deducido` que contradice una cita directa del mismo proyecto: gana la directa y la discrepancia se lista (Task 1).
5. Un `deducido` con varias URL separadas por espacio: se rechaza al cargar (Task 1).

---

### Task 1: Clase `deducido` en datos, configuración y rechazos

**Files:**
- Modify: `src/acera/datos.py` (`RANGO`, `RANGO_INTERNO`, `cargar_proveedores`; nuevas `ARCHIVO_RECHAZOS`, `COLUMNAS_RECHAZOS`, `cargar_rechazos`)
- Modify: `config/pais.json` (claves `ventana_deducido`, `palabras_cartera`)
- Create: `datos/rechazos.csv` (solo la cabecera `id_proyecto,fuente_url`)
- Test: `tests/test_datos.py`

**Interfaces:**
- Produces: `RANGO` con la clase nueva; `cargar_rechazos(raiz: Path) -> set[tuple[str, str]]` (archivo ausente → `set()`); un `Dato` con `tipo_fuente == "deducido"` es válido solo con una URL (sin espacios) y con `cita`.

- [ ] **Step 1: Write the failing tests**
  - `test_deducido_es_tipo_valido_y_entre_prensa_e_inferencia`: `RANGO["prensa"] > RANGO["deducido"] > RANGO["inferencia"]` y `"deducido" in TIPOS_FUENTE`.
  - `test_deducido_con_varias_url_falla`: una fila `deducido` con `fuente_url` `"http://a http://b"` hace que `cargar_proveedores` lance `ValueError` con «una sola URL».
  - `test_deducido_sin_cita_falla` (ya cubierto por «confirmado público sin cita»; basta que pase con `deducido`).
  - `test_resolver_prensa_gana_a_deducido_y_hay_discrepancia`: dos filas confirmadas del mismo (id, campo) con valores distintos (`prensa` «BYD», `deducido` «Sungrow»): `resolver` devuelve «BYD» y una discrepancia cuyo `otros` contiene al deducido.
  - `test_resolver_deducido_gana_a_inferencia`.
  - `test_cargar_rechazos_lee_pares_y_tolera_archivo_ausente`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_datos.py -q` → los nuevos fallan.
- [ ] **Step 3: Implement** en `datos.py` el `RANGO` de Global Constraints, la regla de una sola URL en `cargar_proveedores` (solo para `deducido`), y `cargar_rechazos` leyendo `datos/rechazos.csv` con `_leer`. Agregar las dos claves a `config/pais.json` y crear `datos/rechazos.csv`.
- [ ] **Step 4: Run** `python3 -m pytest -q` → todo pasa (ajustar cualquier prueba existente que fije los números de `RANGO`).
- [ ] **Step 5: Commit** `git add src/acera/datos.py config/pais.json datos/rechazos.csv tests/test_datos.py && git commit -m "datos: clase deducido, rechazos y claves de configuración"`

### Task 2: Titular de la página en la descarga

**Files:**
- Modify: `src/acera/red.py` (`Descarga`, `_contenido`; nueva `titular_de_html`)
- Modify: `src/acera/fuentes.py` o `src/acera/verificar.py` (nueva `titular_de_markdown`, ver Interfaces)
- Test: `tests/test_red.py`, `tests/test_fuentes.py`

**Interfaces:**
- Produces: `Descarga.titular: str = ""` (campo con valor por defecto, al final del dataclass); `titular_de_html(html: str) -> str` (texto del primer `<h1>`; si no hay, el de `<title>`; espacios colapsados; `""` si ninguno); `titular_de_markdown(texto: str) -> str` en `acera/red.py` (primera línea que empieza con `# `, sin el prefijo; `""` si no hay).

- [ ] **Step 1: Write the failing tests** (en `tests/test_red.py`)
  - `test_titular_de_html_prefiere_h1_y_cae_en_title`: HTML con `<title>Sitio | Nota</title><h1>Transelec y Clou firman acuerdo</h1>` → `"Transelec y Clou firman acuerdo"`; sin `<h1>` → texto de `<title>`; sin ambos → `""`.
  - `test_descarga_trae_titular`: servidor local que sirve ese HTML; `Sesion().descargar(url).titular == "Transelec y Clou firman acuerdo"`; una página `text/plain` da `""`.
  - `test_titular_de_markdown`: `"intro\n# Titular\ncuerpo"` → `"Titular"`; sin `# ` → `""`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_red.py -q` → fallan.
- [ ] **Step 3: Implement** con un `HTMLParser` pequeño aparte de `_Extractor` (reusar `INLINE`); `_contenido` llena `titular` solo para HTML.
- [ ] **Step 4: Run** `python3 -m pytest -q` → pasa.
- [ ] **Step 5: Commit** `git commit -am "red: titular de la página en Descarga"`

### Task 3: `fragmentos --apertura`

**Files:**
- Modify: `src/acera/fragmentos.py` (nueva `apertura_de_urls`, rama en `ejecutar`)
- Modify: `src/acera/cli.py` (flag `--apertura` en el subcomando `fragmentos`)
- Test: `tests/test_fragmentos.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `Descarga.titular` y `titular_de_markdown` (Task 2).
- Produces: `apertura(texto: str, titular: str, largo: int = 900) -> str` (el texto desde el inicio del titular, el titular incluido, hasta `largo` caracteres; si el titular no está en el texto, `""`). Con `--apertura`, `ejecutar` imprime `[{url, titular, apertura}]` (JSON) para cada URL legible; no usa `--pendientes` ni cuenta como búsqueda; las URL omitidas se informan igual en `err`.

- [ ] **Step 1: Write the failing tests**
  - `test_apertura_incluye_titular_y_corta_en_largo`: texto `"menú " + titular + " " + "x"*2000` → resultado empieza con el titular y mide ≤ 900.
  - `test_apertura_sin_titular_en_el_texto_es_vacia`.
  - `test_cli_fragmentos_apertura_imprime_json` (servidor local): salida JSON con claves `url`, `titular`, `apertura`; no exige `pendientes.json`.
- [ ] **Step 2: Run** → fallan.
- [ ] **Step 3: Implement** `apertura` usando `Documento.buscar(titular)` para ubicar el inicio; el flag en `cli.py` con `action="store_true"`.
- [ ] **Step 4: Run** `python3 -m pytest -q`.
- [ ] **Step 5: Commit** `git commit -am "fragmentos: modo --apertura (titular y apertura de la nota)"`

### Task 4: Verificador de `deducido`

**Files:**
- Modify: `src/acera/verificar.py` (nueva `verificar_deducido`; ruteo en `verificar_publicos`; `texto_de` y `_con_copia` devuelven también el titular)
- Test: `tests/test_verificar.py`

**Interfaces:**
- Consumes: `Descarga.titular`, `titular_de_markdown` (Task 2); `cargar_rechazos`, `RANGO` (Task 1); `config["ventana_deducido"]`, `config["palabras_cartera"]`.
- Produces: `verificar_deducido(dato: Dato, texto_fuente: str, titular: str, reg: Registro, alias: Alias, *, conocidos: Iterable[str] = (), nombres_extra: Iterable[str] = (), tolerancia: float = TOLERANCIA, ventana: int = 700, palabras_cartera: Iterable[str] = (), rechazos: Collection[tuple[str, str]] = ()) -> list[str]` (fallos; vacía si pasa). `verificar_publicos` la usa para toda fila con `tipo_fuente == "deducido"` en lugar de `verificar_fila`.

Reglas, en este orden (cada una un mensaje de fallo distinto):
1. `(dato.id_proyecto, dato.fuente_url)` está en `rechazos` → «la dueña rechazó este par».
2. La cita tiene entre `MIN_PALABRAS_CITA` palabras y 400 caracteres.
3. La cita nombra al proveedor y habla del rol del campo (mismos ayudantes que `verificar_fila`: `Documento.buscar`, `_habla_del_rol`).
4. `titular` vacío → «no verificable: la fuente no tiene titular detectable».
5. La cita aparece en `texto_fuente` en una posición que empieza dentro del titular o a ≤ 300 caracteres después de su fin, y su ventana (`ventana` caracteres desde el inicio de la cita) queda a ≤ 2.500 caracteres del inicio del titular. Se prueban todas las apariciones del titular y de la cita; basta una combinación válida.
6. El proyecto (nombre, alias `proyecto`, `nombres_extra`) está en la ventana; no hay vínculo titular + región.
7. Ni la cita ni la ventana nombran otro proyecto de `conocidos` (`_nombres_en`).
8. Ni la cita ni la ventana contienen una palabra de `palabras_cartera` (comparación normalizada, con límites de palabra).
9. Si la ventana trae cifras MW/MWh, `cifras_coinciden(ventana, reg.mw_alm, reg.mwh, tolerancia)` no da `False`.

- [ ] **Step 1: Write the failing tests** (helpers `registro()` y `dato()` ya existen en el archivo; `dato(tipo_fuente="deducido", cita=...)`). Nota de ejemplo: `TITULAR = "Transelec y Clou Electronics firman acuerdo estratégico por sistema de almacenamiento"`, `APERTURA = "La empresa chilena cerró la compra de las baterías del sistema BESS que desarrolla junto a Copec en el parque Granja Solar, de 105 MW y 420 MWh."`, `NOTA = "Menú Inicio Energía " + TITULAR + " " + APERTURA`, `reg = registro(nombre="BESS Granja Solar", titular="Transelec", mw_alm=105.0, mwh=420.0)`, cita = `TITULAR` con proveedor «Clou Electronics».
  - `test_deducido_titular_y_apertura_pasa`: sin fallos.
  - `test_deducido_cita_fuera_del_titular_falla`: una cita tomada del párrafo 20 de la nota → fallo de posición.
  - `test_deducido_proyecto_fuera_de_la_ventana_falla`: el nombre del proyecto aparece 1.000 caracteres después → «junto a la cita la fuente no menciona al proyecto».
  - `test_deducido_con_otro_proyecto_en_la_ventana_falla`.
  - `test_deducido_cartera_falla`: titular «Metlen firma contrato por 3 proyectos BESS» con la apertura nombrando al proyecto → fallo por `palabras_cartera`.
  - `test_deducido_titular_repetido_basta_una_aparicion`: la nota trae el titular en migas de pan al inicio y de nuevo como `<h1>`; pasa.
  - `test_deducido_sin_titular_no_es_verificable`.
  - `test_deducido_con_cifras_incoherentes_falla`.
  - `test_deducido_rechazado_falla`.
  - `test_deducido_en_copia_archivada_usa_titular_markdown`: copia con línea `# <titular>`; sin esa línea → «no verificable».
  - `test_verificar_datos_cli_con_deducido` (servidor local): `verificar-datos` sale con código 0 para una fila `deducido` válida y 1 para una inválida.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_verificar.py -q` → fallan.
- [ ] **Step 3: Implement** `verificar_deducido` reusando `Documento`, `_nombres_en`, `_habla_del_rol`, `cifras_coinciden`; en `verificar_publicos` cargar `rechazos`, leer `config` (`capacidades._config(raiz)`), y propagar el titular desde `texto_de` (la tupla pasa a 4 elementos; ajustar los dos lugares que la usan).
- [ ] **Step 4: Run** `python3 -m pytest -q` → pasa.
- [ ] **Step 5: Commit** `git commit -am "verificar: filas deducido contra titular y apertura de la nota"`

### Task 5: Sección «Deducidos del titular» en el PR

**Files:**
- Modify: `src/acera/resumen.py` (nuevo parámetro `deducidos`, nueva sección)
- Modify: `src/acera/pipeline.py` (`resumen_pr(..., deducidos=...)`)
- Modify: `docs/PR-plantilla.md` (documentar la sección)
- Test: `tests/test_resumen.py`

**Interfaces:**
- Produces: `resumen_pr(..., deducidos: list[Dato] | None = None)`; con al menos uno, agrega la sección titulada `TITULO_DEDUCIDOS = "Deducidos del titular (revisar)"` antes de «Muestra», con una línea por fila: proyecto, campo, proveedor, URL y cita acortada; sin ninguno no se imprime. `pipeline` pasa `[d for d in ent.publicos if d.estado == "confirmado" and d.tipo_fuente == "deducido"]`.

- [ ] **Step 1: Write the failing tests**
  - `test_resumen_lista_deducidos`: con una fila `deducido`, el texto contiene `«Deducidos del titular (revisar)»`, el proveedor, la URL y la cita.
  - `test_resumen_sin_deducidos_no_imprime_la_seccion`.
  - `test_resumen_deducidos_respetan_el_tope_de_caracteres` (con 200 filas el texto total sigue ≤ `MAX_CARACTERES`).
- [ ] **Step 2: Run** `python3 -m pytest tests/test_resumen.py -q` → fallan.
- [ ] **Step 3: Implement** con `_lista`, `_proyecto`, `_url`, `_corto` (ayudantes existentes) y registrar el título en la inserción de secciones nuevas (donde hoy se insertan «Cruces nuevos» y similares).
- [ ] **Step 4: Run** `python3 -m pytest -q`.
- [ ] **Step 5: Commit** `git commit -am "resumen: sección de deducidos para revisar"`

### Task 6: Dashboard: marca «≈», leyenda y cifra de deducidos

**Files:**
- Modify: `plantilla/dashboard.css` (`.insignia.deducido`)
- Modify: `plantilla/app.js` (leyenda de fuentes, nota de pie del panel de cobertura, línea «de los cuales deducidos»)
- Modify: `plantilla/metricas.js` (`cobertura` devuelve `mwhDeducido`)
- Test: `plantilla/tests/metricas.test.js`

**Interfaces:**
- Produces: `M.cobertura(sel, campo)` agrega `mwhDeducido: number` (suma de `mwh` de los proyectos cuyo dato identificado tiene `tipo === "deducido"`; ya incluidos en `mwhConProveedor`). `identificado` no cambia (ya cuenta todo salvo `inferencia`).

- [ ] **Step 1: Write the failing tests** (construir en la prueba su propia lista, copiando `proyectos` y cambiando el `tipo` de un dato; no modificar `fixtures.js` para no mover los totales de las demás pruebas)
  - `test_deducido_cuenta_en_la_cobertura_y_se_informa_aparte`: un proyecto con `bateria: prov("Clou", "deducido")` y 100 MWh → entra en `mwhConProveedor` y `mwhDeducido === 100`.
  - `test_deducido_entra_en_porProveedor_y_en_pesoBYD`: un `deducido` «BYD» suma a `pesoBYD`.
  - `test_inferencia_sigue_fuera` (regresión).
- [ ] **Step 2: Run** `node --test plantilla/tests/*.test.*` → fallan.
- [ ] **Step 3: Implement** `mwhDeducido` en `cobertura`; en `app.js`: agregar `["deducido", "deducido del titular de una nota; cuenta en la cobertura"]` a `clases` (justo antes de `inferencia`), cambiar la nota de pie a «Las inferencias (≈) no cuentan; los «deducidos» (≈) sí cuentan, y los «sin dato público» tampoco.», y bajo la cobertura mostrar «de los cuales X MWh deducidos del titular» cuando `mwhDeducido > 0`; en el CSS `.insignia.deducido { border-style: dashed; }` con `::before { content: "≈ "; }` como `inferencia`.
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` y `python3 -m pytest -q` (las pruebas de HTML comparan la plantilla).
- [ ] **Step 5: Commit** `git commit -am "plantilla: marca y cifra de deducidos"`

### Task 7: Skill y referencia

**Files:**
- Modify: `.claude/skills/investigar-pendientes-bess/SKILL.md` (≤ 270 líneas; una sección corta que remite a la referencia, y la línea «Solo existen esas tres clases para ti» se reescribe para incluir `deducido`)
- Create: `.claude/skills/investigar-pendientes-bess/referencias/deducido.md` (≤ 100 líneas)
- Modify: `README.md` (una viñeta)
- Test: `tests/test_skill.py`

**Interfaces:** `referencias/deducido.md` debe contener las frases: «`fragmentos --apertura`», «un solo proyecto con ese nombre», «titular o primera frase», «`palabras_cartera`», «`datos/rechazos.csv`», «verificador independiente», «nunca para documentos oficiales».

- [ ] **Step 1: Write the failing tests** en `test_skill.py`: `test_skill_autoriza_deducido_con_regla_estricta` (SKILL.md menciona `deducido` y `referencias/deducido.md`; no contiene «Solo existen esas tres clases»), `test_referencia_deducido_tiene_las_reglas` (las frases de arriba, el archivo ≤ 100 líneas), y que `SKILL.md` siga ≤ 270 líneas.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_skill.py -q` → fallan.
- [ ] **Step 3: Implement** el texto: la skill puede escribir `deducido` solo si (a) `fragmentos --apertura` muestra proveedor y verbo en el titular o primera frase y el proyecto en la bajada; (b) la nota nombra un solo proyecto con ese nombre, sin cartera ni plurales; (c) el verificador independiente (subagente barato) recibe solo titular y apertura y responde `sí: <proveedor>, <rol>`; (d) nunca para documentos oficiales; (e) la fila se escribe con `tipo_fuente` = `deducido`, una URL, `cita` = el titular; (f) si la dueña rechaza una, la pasa a `sin_dato` y agrega el par a `datos/rechazos.csv`. Compensar líneas en SKILL.md para no pasar de 270 (mover detalle a la referencia).
- [ ] **Step 4: Run** `python3 -m pytest -q`.
- [ ] **Step 5: Commit** `git commit -am "skill: la clase deducido y su regla estricta"`

### Task 8: Verificación de punta a punta

**Files:**
- Test: `tests/test_cli.py`

- [ ] **Step 1: Write the test** `test_deducido_de_punta_a_punta`: raíz temporal con estado, un `proveedores.csv` con una fila `deducido` y un servidor local que sirve la nota; `verificar-datos` → código 0; `procesar` y `render` → el HTML contiene `"tipo": "deducido"` en los datos incrustados y la sección del PR (`docs/resumen-pr.md`) lista la fila.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_cli.py::test_deducido_de_punta_a_punta -q` → pasa (si falla, corregir la tarea que corresponda).
- [ ] **Step 3: Run completo** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo en verde.
- [ ] **Step 4: Commit y push** `git add tests/test_cli.py && git commit -m "tests: deducido de punta a punta" && git push -u origin claude/dashboard-bess-chile-design`

### Task 9: Lectura de PDF (se hace después de la Task 2)

**Files:**
- Modify: `src/acera/red.py` (`TIPOS_ACEPTADOS`, `_contenido`, `MAX_BYTES_PDF`)
- Test: `tests/test_red.py`

**Interfaces:**
- Consumes: `Descarga`, `_contenido(estado, cab, cuerpo, url)` (Task 2 ya le agregó `titular`).
- Produces: con `Content-Type: application/pdf`, `Descarga.texto` es la salida de `pdftotext -layout - -` con espacios colapsados (`" ".join(texto.split())`), `titular == ""`; sin `pdftotext` o con PDF ilegible, `texto=None` y `motivo="pdftotext no disponible"` o `"PDF ilegible"`. `MAX_BYTES_PDF = 10 * 1024 * 1024` (el cuerpo se descarga hasta ese límite solo para PDF).

- [ ] **Step 1: Write the failing tests** (todas con `@pytest.mark.skipif(shutil.which("pdftotext") is None, ...)` salvo la última)
  - `test_pdf_se_descarga_como_texto`: servidor local que sirve un PDF mínimo hecho a mano (una página con el texto «Tabla de equipos BESS Sungrow PowerTitan») con `Content-Type: application/pdf`; `descargar(url).texto` contiene «Sungrow PowerTitan».
  - `test_pdf_ilegible_da_motivo`: cuerpo `b"no es un pdf"` → `texto is None` y motivo «PDF ilegible».
  - `test_pdf_sin_pdftotext_da_motivo` (monkeypatch de `subprocess.run` para lanzar `FileNotFoundError`) → motivo «pdftotext no disponible».
  - `test_html_sigue_con_tope_de_2_mb` (regresión).
- [ ] **Step 2: Run** `python3 -m pytest tests/test_red.py -q` → fallan.
- [ ] **Step 3: Implement** el manejo del PDF en `_contenido` con `subprocess.run([...], input=cuerpo, capture_output=True, timeout=60)`; subir el límite de lectura solo si el `Content-Type` es PDF (donde hoy se lee `MAX_BYTES`).
- [ ] **Step 4: Run** `python3 -m pytest -q`.
- [ ] **Step 5: Commit** `git commit -am "red: lectura de PDF con pdftotext"`

### Task 10: Página propia del proveedor (se hace después de la Task 4)

**Files:**
- Modify: `config/pais.json` (`hosts_proveedor`)
- Modify: `src/acera/verificar.py` (`verificar_fila` y su llamada en `verificar_publicos`)
- Test: `tests/test_verificar.py`

**Interfaces:**
- Produces: `verificar_fila(..., proveedor_del_host: str | None = None)`; `verificar_publicos` calcula `proveedor_del_host` con una función nueva `proveedor_de_host(url: str, hosts: dict[str, str]) -> str | None` (host en minúsculas sin `www.`; `None` si no está). La excepción aplica solo si `dato.tipo_fuente == "empresa"`, `dato.campo == "bateria"` y `normalizar(dato.valor) == normalizar(proveedor_del_host)`: entonces no se exige que la cita nombre al proveedor, y `cifras_coinciden(...)` debe dar `True` (no `None`).

- [ ] **Step 1: Write the failing tests** (cita de Lile: `"BESS Lile The project has a total PCS capacity of 201 MW, a total battery capacity of 802 MWh, uses the PowerTitan 2.0 system, has an expected PO on December 31, and is located in Mejillones, Antofagasta, Chile."`, registro `nombre="BESS Lile"`, `mwh=798.0`, `mw_alm=140.0`, host `www.sungrowpower.com`)
  - `test_pagina_del_proveedor_confirma_sin_nombrarlo_en_la_cita`: sin fallos.
  - `test_pagina_del_proveedor_exige_cifras`: la misma cita sin cifras de MW/MWh → fallo «cifras obligatorias».
  - `test_pagina_del_proveedor_con_cifras_lejanas_falla`: 802 MWh frente a un registro de 400 MWh.
  - `test_host_ajeno_sigue_exigiendo_proveedor_en_la_cita`: mismo texto desde otro host → «la cita no nombra al proveedor».
  - `test_pagina_del_proveedor_no_vale_para_epc`.
  - `test_proveedor_de_host_normaliza_www_y_mayusculas`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_verificar.py -q` → fallan.
- [ ] **Step 3: Implement** con los hosts de la Global Constraints ampliados: `config["hosts_proveedor"] = {"sungrowpower.com": "Sungrow", "fluenceenergy.com": "Fluence", "wartsila.com": "Wärtsilä", "tesla.com": "Tesla"}`.
- [ ] **Step 4: Run** `python3 -m pytest -q`.
- [ ] **Step 5: Commit** `git commit -am "verificar: página propia del proveedor como evidencia"`

## Self-Review

- **Cobertura del spec:** PDF (Task 9), página propia del proveedor (Task 10), datos y rango (Task 1), titular y posición mecánica (Tasks 2 y 4), `--apertura` (Task 3), cartera, ventana, titular+región apagado, rechazos (Task 4), PR (Task 5), dashboard (Task 6), skill (Task 7), alcance de la cobertura en BYD y proveedor (Task 6), retoma (fuera del código, queda en la skill). Sin huecos.
- **Consistencia de tipos:** `Descarga.titular`, `titular_de_html`, `titular_de_markdown` (Task 2) se usan en Tasks 3 y 4; `verificar_deducido` recibe `titular: str`; `cargar_rechazos` devuelve un conjunto de pares usado en Task 4.
- **Proporción:** el plan es más corto que el spec más el código que describe; los cuerpos quedan al implementador.
