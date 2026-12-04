# Vista ejecutiva (Resumen y Detalle) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Una vista Resumen de una pantalla (titular, oportunidades, cuota de proveedores con BYD resaltado, panorama por estado, generadoras clave) y una vista Detalle que conserva todo el dashboard actual, con interactividad en ambas.

**Architecture:** Todo se calcula en el navegador a partir del JSON de proyectos ya incrustado (sin cambios en Python salvo la lista `SCRIPTS`). Funciones puras nuevas en `plantilla/ejecutivo.js` (UMD, con pruebas node); el DOM del Resumen en `plantilla/resumen.js`, que `app.js` llama con sus ayudantes. La vista activa vive en el hash de la URL.

**Tech Stack:** JS sin librerías, `node --test`, Playwright (humo), pytest, Python stdlib.

**Spec:** `docs/superpowers/specs/2026-12-04-vista-ejecutiva-design.md`

## Global Constraints

- Sin estimar ni inferir: toda cifra sale de datos ya verificados; el titular no afirma lo que los datos no dicen.
- Sin tendencias en el tiempo (`historial/` tiene un solo mes).
- `dashboard_sin_interno.html` no puede contener datos internos de BYD; el titular se arma en el navegador con el JSON de cada versión, nunca fijo en el HTML.
- "Chile" solo en `config/pais.json`; no escribirlo en `src/`.
- Proveedor identificado = definición de `metricas.js` (`identificado`: confirmado, no `inferencia`, con valor). Candidatos y deducidos cuentan y llevan ≈.
- Cada cifra del Resumen coincide con la misma cifra del Detalle bajo los mismos estados y sin filtro de tecnología ni búsqueda.
- Todo texto de los datos entra al DOM con `textContent`/`setAttribute`, nunca `innerHTML`.
- Claro y oscuro, legible a 390 px, sin desplazamiento horizontal. Español, coma decimal (`M.fmt`, `M.fmtNum`, `M.fmtPct`).
- Rama de desarrollo: `claude/dashboard-bess-chile-design`; no se fusiona a `main`.

## Review Focus

1. Solo En Operación seleccionado: Oportunidades dice «sin cartera en los estados elegidos», no una lista vacía muda.
2. Ningún estado seleccionado: el Resumen no muestra NaN ni cifras de otro estado (mismo mensaje que el Detalle).
3. Cobertura < 50 %: el titular no nombra puesto de BYD; dice «cobertura insuficiente para comparar proveedores».
4. Empate de MWh entre proveedores: «empatado con», no un puesto inventado.
5. Hash desconocido o vacío (`#xyz`): abre Resumen sin error; el botón atrás cambia de vista.

---

### Task 1: Funciones puras de oportunidades y panorama

**Files:**
- Create: `plantilla/ejecutivo.js`, `plantilla/tests/ejecutivo.test.js`, `plantilla/tests/fixtures_ejecutivo.js`
- Modify: `src/acera/render.py:183` (`SCRIPTS = ("metricas.js", "ejecutivo.js", "mapa.js", "resumen.js", "app.js")`), `tests/` si algún test compara esa tupla

**Interfaces:**
- Produces (UMD `Ejecutivo`, `require("../ejecutivo.js")` / `window.Ejecutivo`, usa `Metricas` vía `require("./metricas.js")` o `window.Metricas`):
  - `ESTADOS: ["En Operación","En Pruebas","En Construcción","Aprobado","En Calificación"]`, `ESTADOS_CARTERA: ["En Construcción","Aprobado","En Calificación"]`
  - `oportunidades(proyectos, estadosSel: string[]) -> { vacio: boolean, mwhTotal: number, proyectosTotal: number, notaEtapas: boolean, grupos: {grupo: string, mwh: number, proyectos: number, estados: string[]}[] }` ordenados por `mwh` desc y luego nombre (`localeCompare("es")`); un proyecto es oportunidad si su estado está en `estadosSel ∩ ESTADOS_CARTERA`, tiene `mwh` positivo y `bateria` no es identificada; agrupa por `p.grupo || p.titular`; `vacio` = intersección vacía; `notaEtapas` = hay Aprobado o En Calificación en la intersección.
  - `panorama(proyectos) -> {estado: string, n: number, mw: number, mwh: number}[]` siempre los cinco `ESTADOS` en ese orden, aun con 0.
- Consumes: `Metricas.filtrar`, `Metricas.cobertura` no; solo helper interno `identificado` (re-exportar `Metricas.identificado` añadiéndolo al `return` de `metricas.js`).

- [ ] **Step 1: Write the failing tests** en `ejecutivo.test.js` con `fixtures_ejecutivo.js` (exporta `proyectosE`): E1 En Construcción grupo "Enel" mwh 300 sin_dato; E2 En Construcción grupo "Enel" mwh 100 bateria candidato "Sungrow"; E3 Aprobado grupo "Colbún" mwh 200 sin_dato; E4 En Calificación grupo null titular "Zeta SpA" mwh 50 sin batería; E5 Aprobado mwh null; E6 En Operación mwh 500 BYD confirmado. Tests: `oportunidades con todos los estados` (grupos Enel 300/1, Colbún 200/1, Zeta SpA 50/1; mwhTotal 550; proyectosTotal 3; notaEtapas true); `solo En Construcción` (Enel 300; notaEtapas false); `solo En Operación -> vacio true, grupos []`; `estados [] -> vacio true`; `panorama devuelve los cinco estados en orden` (En Construcción n 2, mwh 400; En Calificación n 1, mwh 50; En Pruebas n 0).
- [ ] **Step 2: Run** `node --test plantilla/tests/ejecutivo.test.js` → FAIL (módulo no existe).
- [ ] **Step 3: Implement** `ejecutivo.js` con las firmas de arriba; exportar `identificado` desde `metricas.js`; añadir `ejecutivo.js` y `resumen.js` a `SCRIPTS` (los ausentes se omiten).
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` → PASS; `python3 -m pytest -q` → PASS.
- [ ] **Step 5: Commit** `feat: oportunidades y panorama (funciones puras)`.

### Task 2: Cuota de proveedores y generadoras clave

**Files:**
- Modify: `plantilla/ejecutivo.js`, `plantilla/tests/ejecutivo.test.js`

**Interfaces:**
- Consumes: `Metricas.porProveedor`, `Metricas.cobertura`, `Metricas.pesoBYD`, `Metricas.esBYD`.
- Produces:
  - `cuota(sel) -> { filas: {valor: string, mwh: number, proyectos: number, pct: number, puesto: number, empate: boolean, esBYD: boolean, aproximado: boolean}[], cobertura: Cobertura, byd: {mwh: number, pct: number|null, puesto: number|null, empatadoCon: string|null} }`. `pct` = mwh / MWh identificados (0..1); `puesto` por orden de MWh; `empate` si otro proveedor tiene el mismo MWh; `aproximado` si algún proyecto del proveedor es `deducido` o `candidato`.
  - `generadorasClave(sel, esAlmacenamiento: (tecnologia: string) => boolean, n = 5) -> {grupo: string, mw: number, tecnologias: {tecnologia: string, mw: number}[], mwhPropio: number}[]` top `n` por MW de generación (empate por nombre), `mwhPropio` = suma de `mwh` de sus proyectos.

- [ ] **Step 1: Write the failing tests** con `fixtures.js` y `estadosPorDefecto`: `cuota`: filas BYD 600, LG 110, Sungrow 80; BYD `puesto` 1, `pct` ≈ 600/790; `byd.empatadoCon` null; `cuota` con dos proveedores de igual MWh (fixture ad hoc de 2 proyectos) marca `empate` y `empatadoCon` con el nombre del otro; `generadorasClave` con proyectos sin `mw` de generación devuelve `[]`; con 6 grupos devuelve 5 ordenados.
- [ ] **Step 2: Run** el test → FAIL.
- [ ] **Step 3: Implement** ambas funciones con las firmas dadas (agrupar por `grupo || titular`, excluir tecnologías de almacenamiento como el Detalle).
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` → PASS.
- [ ] **Step 5: Commit** `feat: cuota de proveedores y generadoras clave`.

### Task 3: Titular por reglas fijas

**Files:**
- Modify: `plantilla/ejecutivo.js`, `plantilla/tests/ejecutivo.test.js`

**Interfaces:**
- Consumes: `cuota`, `Metricas.tarjetas`, `Metricas.filtrar`, `Metricas.fmt`, `Metricas.fmtPct`.
- Produces: `titular(proyectos, estadosSel: string[]) -> string[]` (3 a 4 frases, sin adjetivos ni predicciones):
  1. instalado: `En Operación hay {MW} MW de generación y {MWh} MWh de almacenamiento.` (siempre de En Operación, sin importar el selector);
  2. en camino: `En Construcción hay {MWh} MWh de almacenamiento en {n} proyectos.`;
  3. BYD (con interno cuenta lo interno, como el Detalle): si `cuota.cobertura.pctMwh >= 0.5` y BYD tiene MWh → `BYD es el proveedor n.º {puesto} con {pct} de los MWh identificados.` (o `…empatado con {X}…`); si BYD no aparece → `BYD no figura entre los proveedores identificados.`; si cobertura < 0.5 → `Cobertura insuficiente para comparar proveedores ({pct} de los MWh con proveedor identificado).`;
  4. cobertura: `El proveedor está identificado en {pct} de los MWh de los estados elegidos.` Cada frase se omite si su dato no existe (0 proyectos, cobertura null). Sin estados → `[]`.

- [ ] **Step 1: Write the failing tests** con `fixtures.js` y estados por defecto: frase 1 `En Operación hay 390 MW de generación y …` (calcular a mano de la fixture y escribir el literal), frase de BYD `BYD es el proveedor n.º 1 con 75,9 % de los MWh identificados.`; cobertura 40 % (fixture ad hoc) → frase `Cobertura insuficiente…` y ninguna frase con `n.º`; empate → contiene `empatado con`; estados `[]` → `[]`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `titular` con plantillas fijas y las funciones de formato de `Metricas`.
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` → PASS.
- [ ] **Step 5: Commit** `feat: titular del Resumen por reglas fijas`.

### Task 4: Estructura de vistas, hash y Resumen en pantalla

**Files:**
- Create: `plantilla/resumen.js`
- Modify: `plantilla/dashboard.html`, `plantilla/dashboard.css`, `plantilla/app.js` (estado compartido y `render`), `tests/render_fixture.py` solo si hace falta un proyecto En Construcción

**Interfaces:**
- Consumes: `Ejecutivo.*` (Tareas 1-3); de `app.js`: `el`, `vaciar`, `fmt0`, `barrasHorizontales`, `colorDeProveedor`, `colorTecnologia`, `esAlmacenamiento`, `estado`, `render`.
- Produces: `window.Resumen.dibujar(ctx)` con `ctx = { proyectos, estado, ayudantes, irADetalle(filtros: {estados?: string[], proveedor?: string, grupo?: string}) }`; en `app.js`: `vistaDesdeHash(hash: string) -> "resumen"|"detalle"` (cualquier otro valor → `"resumen"`) y `cambiarVista(v)` que escribe `location.hash`, oculta la otra sección y mueve el foco al `h1` de la vista.
- Markup nuevo: `<nav class="vistas" aria-label="Vista">` con dos botones (`data-clave="vista:resumen"`, `vista:detalle`, `aria-pressed`), `<main id="vista-resumen">` con bloques `#res-titular`, `#res-oportunidades`, `#res-cuota`, `#res-panorama`, `#res-generadoras`, selector de estados propio que comparte `estado.estados` con el Detalle, aviso `#res-aviso-filtros` cuando `estado.tecnologia` o `estado.busqueda` están activos («el Resumen no aplica ese filtro»); el contenido actual pasa a `<main id="vista-detalle">`. Oportunidades rotula «sin proveedor público identificado» y, si `notaEtapas`, añade «En Aprobado y En Calificación todavía no hay proveedor identificado en ningún proyecto: es la cartera a investigar, no prueba de que esté abierta». Cuota resalta BYD (barra con color de acento y rótulo `con datos internos` según `datos.con_interno`) y marca ≈ a los aproximados. Panorama: barra apilada por estado en MW de generación y MWh de almacenamiento con el aviso fijo de que el boletín mide solo lo instalado. Clic o Enter en un proveedor, grupo o barra de estado llama `irADetalle` reemplazando `tecnologia` y `busqueda`.

- [ ] **Step 1: Write the failing tests** en `humo.test.mjs`: `abre en Resumen por defecto` (`#vista-resumen` visible, `#vista-detalle` oculto, `#res-titular` con al menos una frase); `#detalle` abre el Detalle y las cifras de `#tarjetas` no cambian; `hash desconocido abre Resumen sin errores de consola`; `el botón atrás vuelve a la vista anterior`; `clic en un proveedor del Resumen cambia a Detalle con la búsqueda aplicada`; `con solo En Operación seleccionado, Oportunidades dice «sin cartera en los estados elegidos»`; `sin estados no hay NaN en el Resumen`.
- [ ] **Step 2: Run** `node --test plantilla/tests/humo.test.mjs` → FAIL.
- [ ] **Step 3: Implement** el markup, `resumen.js` y el cableado en `app.js` (un solo `estado`; `render()` llama a `Resumen.dibujar` además de lo actual; `hashchange` y los botones llaman a `cambiarVista`). Dos columnas en escritorio y una a 390 px; colores del tema vía variables CSS existentes, con modo oscuro.
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` y `python3 -m pytest -q` → PASS (los tests del Detalle existentes no se tocan).
- [ ] **Step 5: Commit** `feat: vista Resumen y navegación con hash`.

### Task 5: Coherencia Resumen/Detalle, «Cómo leer estas cifras» y revisión visual

**Files:**
- Modify: `plantilla/dashboard.html`, `plantilla/app.js`, `plantilla/dashboard.css`, `plantilla/tests/humo.test.mjs`, `CLAUDE.md` (una línea en «Dónde está cada cosa»: `ejecutivo.js` y `resumen.js`)

**Interfaces:**
- Consumes: las del Task 4.
- Produces: sección `#como-leer` al inicio del Detalle con cobertura de proveedores, conciliación con el boletín y la leyenda de candidatos ≈ (mueve los bloques existentes, no los reescribe).

- [ ] **Step 1: Write the failing tests** (humo): `la cuota de BYD del Resumen coincide con la del Panel BYD del Detalle bajo los mismos estados` (comparar el texto de porcentaje); `el titular de la versión sin interno no menciona datos internos` (usar el flag que ya usa el test `sin interno no menciona datos internos`); `a 390 px el Resumen no desborda en horizontal`; `la sección Cómo leer estas cifras está en el Detalle y no en el Resumen`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** el movimiento de bloques y los ajustes de CSS.
- [ ] **Step 4: Run** `node --test plantilla/tests/*.test.*` y `python3 -m pytest -q` → PASS. Generar las capturas (Playwright, escritorio 1280 px y 390 px, claro y oscuro) con `python3 tests/render_fixture.py` o el HTML real de `historial/`, y revisarlas a mano antes de cerrar.
- [ ] **Step 5: Commit** `feat: coherencia Resumen/Detalle y sección Cómo leer estas cifras`.

---

## Self-review

- **Cobertura del spec:** titular (T3), Oportunidades con nota de etapas y «sin cartera» (T1, T4), Cuota con BYD resaltado y ≈ (T2, T4), Panorama de cinco estados con aviso (T1, T4), Generadoras clave (T2, T4), estado compartido y aviso de filtros (T4), hash (T4), datos internos y versión sin interno (T3, T5), calidad del dato al Detalle (T5), coherencia con el Detalle (T5). Sin Python salvo `SCRIPTS`.
- **Consistencia de tipos:** `Cobertura` es el objeto de `Metricas.cobertura`; `identificado` se exporta en T1 y se usa en T1-T3; `irADetalle` solo se define en T4.
- **Proporción:** 5 tareas, firmas y nombres de tests; sin cuerpos de funciones.
