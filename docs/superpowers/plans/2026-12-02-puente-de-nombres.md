# Puente de nombres y correcciones de capacidad: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que Claude cruce nombres comerciales con proyectos del mapa usando el reporte del Ministerio, y que el pipeline corrija solo los MWh con error de unidad cuando una fuente lo confirma.

**Architecture:** Tres módulos nuevos y sin red (`registro.py` lee el PDF ya convertido a texto, `cruces.py` aplica la regla de cruce, `capacidades.py` detecta y aplica correcciones), conectados al pipeline por `entradas.preparar` (correcciones) y por `verificar.py` (nombres comerciales). Cada comando nuevo escribe un CSV en `datos/` que entra al hash de entradas; ninguno toca el CSV del mapa.

**Tech Stack:** Python 3.13 solo biblioteca estándar, pytest, `pdftotext -layout` (ya usado por `boletin._pdf_a_texto`).

**Spec:** `docs/superpowers/specs/2026-12-02-puente-de-nombres-design.md` (leerlo entero; el diseño base está en `2026-11-30-dashboard-bess-chile-design.md`).

## Global Constraints

- Solo biblioteca estándar; el pipeline no usa red y la CI no cambia de permisos.
- No escribir "Chile" en `src/`; lo propio del país va en `config/pais.json`.
- `CLAUDE.md` máximo 60 líneas (hoy 60: no agregarle líneas); la skill `investigar-pendientes-bess/SKILL.md` máximo 270 líneas (hoy 270: el flujo nuevo va en un archivo aparte, Task 5).
- Escritura atómica de todo archivo nuevo (como `fuentes.guardar`); nunca editar `entrada/Mapa de Proyectos ACERA.csv`.
- Archivos nuevos que cambian la salida entran a `render.hash_entradas`: `entrada/ministerio/*`, `datos/*.csv` (ya incluye `registro_ministerio.csv`, `cruces.csv`, `correcciones_mwh.csv`, `grupos.csv`).
- Cruce: un nombre → un proyecto; con 2 o más candidatos no cruza. Tolerancia de cifras 0,15 (`config["tolerancia"]`). Duración plausible 0,5 a 12 h; sospechosa fuera de 0,25 a 16 h; factor de corrección solo 1000 o 1/1000.
- Resumen del PR: tope 60000 caracteres; las secciones nuevas respetan `MAX_CARACTERES`.
- Tests: `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` pasan en cada commit.

## Review Focus

- Una fila del reporte que no se puede leer completa se cuenta y se avisa, nunca se adivina; un PDF sin filas BESS o con 30 % menos que el mes anterior hace fallar `validar` (Task 1).
- Nombres genéricos ("Solar Norte") y ordinales ("BESS Arica" frente a "BESS Arica II") no cruzan entre sí; dos candidatos no cruzan nada (Task 2).
- Una corrección vieja cuando ACERA ya arregló el mapa no se aplica ni se aplica dos veces; una corrección de un id retirado avisa (Task 3).
- Aplicar correcciones no dispara el control de totales de `_errores_csv` ni cambia `estado/resumen.json` (siguen siendo los totales crudos) (Task 3).
- Cifras de las citas con punto de miles ("1.300 MWh"), coma decimal ("3,01 GWh") y GWh se comparan bien al verificar una corrección (Task 3).
- `cruces.csv` o `correcciones_mwh.csv` editados a mano con un id inexistente o un factor inválido hacen fallar `validar` con mensaje claro (Tasks 2 y 3).

---

### Task 1: Registro del Ministerio

**Files:**
- Create: `src/acera/registro.py`, `tests/test_registro.py`, `tests/fixtures/reporte_proyectos_2026-10.txt` (extracto del texto de `pdftotext -layout` del reporte de octubre 2026: unas 30 líneas con las tres tablas BESS, un nombre partido en líneas, "(Ex-…)", una fila ilegible)
- Modify: `src/acera/pipeline.py` (`_construir` y `renderizar`), `src/acera/entradas.py` (`validar_entrada` agrega los errores del registro), `src/acera/render.py` (`hash_entradas` incluye `entrada/ministerio/*`), `config/pais.json`, `src/acera/entradas.py` (`_validar_config` acepta las claves nuevas)
- El PDF real (subido por la persona dueña) está en `/root/.claude/uploads/bff7f1a3-6058-5752-8ddf-4fd136e2c3f0/217c7ef6-reporte_de_proyectos_-_octubre_2026.pdf`; su texto convertido, en `/tmp/claude-0/-home-user-ACERA-Dashboard/bff7f1a3-6058-5752-8ddf-4fd136e2c3f0/scratchpad/minenergia.txt`. Para el fixture, extraer el extracto de ahí.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class FilaRegistro: mes: str; nombre: str; nombre_anterior: str; grupo: str; region: str; comuna: str; mw: float | None; mwh: float; estado: str; fecha_prevista: str` (`estado` ∈ `operacion|pruebas|construccion`; `region` canónica por `normalizar_region`).
  - `leer_reporte(texto: str, mes: str) -> tuple[list[FilaRegistro], int]` (filas BESS leídas, filas BESS no legibles).
  - `mes_del_archivo(nombre: str) -> str` (`"reporte_de_proyectos_-_octubre_2026.pdf"` → `"2026-10"`; `ValueError` si no se entiende).
  - `actualizar(raiz: Path) -> tuple[list[FilaRegistro], list[str]]`: toma el PDF más reciente de `raiz/"entrada"/"ministerio"` por mes, lo convierte con `boletin._pdf_a_texto`, reemplaza ese mes en `datos/registro_ministerio.csv` (conserva los otros meses) y devuelve todas las filas y los avisos.
  - `cargar(raiz: Path) -> list[FilaRegistro]`; `errores(raiz: Path) -> list[str]` (vacío si no hay carpeta `entrada/ministerio/`).
  - Config nueva: `config["plantilla_url_reporte"]` (texto con `{mes_nombre}` y `{anio}`; valor `"https://energia.gob.cl/sites/default/files/documentos/reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf"`).

- [ ] **Step 1: Write the failing tests** en `tests/test_registro.py`: `test_lee_estela_con_nombre_anterior` (la fila `BESS Estela (Ex-BESS PFV Aurora Solar)` da `nombre="BESS Estela"`, `nombre_anterior="BESS PFV Aurora Solar"`, `grupo="Zelestra Energy"`, `region="Tarapacá"`, `comuna="Pozo Almonte"`, `mwh=935.0`, `estado="operacion"` o el que corresponda a su tabla en el extracto); `test_une_nombres_partidos_en_lineas` (`BESS - Parque Fotovoltaico Algarrobal 200 MW` queda en una fila con `mwh=1300.0`); `test_miles_con_punto` (`"1.360"` → 1360.0, `"3.010"` → 3010.0); `test_fila_ilegible_se_cuenta_y_no_se_inventa` (devuelve la fila mala en el segundo valor, `leer_reporte(...)[1] == 1`); `test_ignora_filas_solar` (ninguna fila con tecnología Solar); `test_mes_del_archivo` (casos octubre 2026 → `"2026-10"`, y un nombre sin mes lanza `ValueError`); `test_actualizar_reemplaza_el_mes_y_conserva_los_otros`; `test_errores_sin_filas_bess`; `test_errores_cae_mas_de_30_por_ciento_contra_mes_anterior`; `test_primer_mes_solo_exige_una_fila`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_registro.py -q` → FAIL (módulo no existe).
- [ ] **Step 3: Implement `registro.py`.** El parser lee el encabezado de cada tabla BESS (las columnas de MW cambian entre tablas: guardar `mw` solo cuando el encabezado lo permite, si no `None`); solo filas cuya tecnología dice "BESS"; separar `(Ex-…)`. Escritura atómica con el mismo patrón que `fuentes.guardar`. `datos/registro_ministerio.csv` con las columnas del dataclass.
- [ ] **Step 4: Wire.** `_construir` y `renderizar` llaman `registro.actualizar(raiz)` antes de ensamblar; sus avisos van a `avisos`. `entradas.validar_entrada` suma `registro.errores(raiz)`. `hash_entradas` incluye `entrada/ministerio/*`. Agregar `plantilla_url_reporte` a `config/pais.json` y a `CLAVES_CONFIG`/`_validar_config` como texto obligatorio con `{mes_nombre}` y `{anio}`.
- [ ] **Step 5: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 6: Commit** `git add -A src tests config && git commit -m "registro del Ministerio: lector de tablas BESS y registro_ministerio.csv"`.

### Task 2: Cruces de nombres

**Files:**
- Create: `src/acera/cruces.py`, `tests/test_cruces.py`, `datos/grupos.csv` (`grupo,titular_contiene` con al menos: `Grenergy,GR ` y `Verano Energy,verano`; el constructor completa con grupos del registro de octubre que tengan sociedades con patrón de nombre claro)
- Modify: `src/acera/cli.py` (comando `cruzar-nombres`), `config/pais.json` (`palabras_tipo`, `palabras_genericas`), `src/acera/entradas.py` (`_validar_config`)

**Interfaces:**
- Consumes: `registro.FilaRegistro`, `registro.cargar`, `identidad.Registro` (mapa de proyectos, vía `leer_estado`), `normalizar.normalizar`, `Alias`.
- Produces:
  - `nombre_nucleo(texto: str, config: dict) -> frozenset[str]` (palabras distintivas tras `normalizar` y quitar `config["palabras_tipo"]`).
  - `@dataclass(frozen=True) class Cruce: id_proyecto: str; nombre_comercial: str; nombre_registro: str; anclas: tuple[str, ...]; fuerza: str; estado_distinto: bool; mes_registro: str; fuente_url: str; cita: str; fecha: str`.
  - `evaluar(nombre: str, registro: list[FilaRegistro], proyectos: list[Registro], grupos: dict[str, tuple[str, ...]], config: dict, hoy: date) -> Cruce | str` (devuelve el motivo de rechazo como texto si no cruza: `"sin_registro"`, `"registro_ambiguo"`, `"sin_candidato"`, `"candidatos_multiples"`, `"anclas_insuficientes"`).
  - `cargar(raiz) -> list[Cruce]`, `guardar(raiz, cruce: Cruce) -> None` (atómico, sin duplicar el par id/nombre), `errores(raiz) -> list[str]` (id inexistente, fuerza inválida, columnas), `ya_no_se_sostienen(raiz, registro, proyectos, grupos, config) -> list[Cruce]`.
  - CLI: `acera cruzar-nombres --nombre TEXTO [--mwh N] [--region R] [--raiz R]`: imprime el cruce guardado o `no cruza: <motivo>` (código de salida 0 en ambos; 2 si faltan datos).

- [ ] **Step 1: Write the failing tests** en `tests/test_cruces.py` con datos de octubre 2026: `test_aurora_cruza_estela_por_nombre_anterior` (nombre `Aurora`, mapa con P0099 `BESS Estela` Tarapacá 935 MWh → `Cruce(id_proyecto="P0099", fuerza="fuerte", anclas contiene "nombre" y "region")`); `test_nombre_identico_y_region_basta` (`BESS Elena Fase I` → P0098 aunque el MWh del mapa sea 3,01); `test_observatorio_cruza_layla_como_debil` (mapa P0806 `Parque Fotovoltaico Layla del Verano` titular `LAYLA DE VERANO SPA` O'Higgins 600 MWh, registro `BESS - PFV Observatorio del Verano` Verano Energy O'Higgins 607 → `fuerza="debil"`, `estado_distinto=True`, anclas `("region","mwh","grupo")`); `test_dos_candidatos_no_cruzan` (agrega un segundo proyecto de O'Higgins ±15 % del grupo → devuelve `"candidatos_multiples"`); `test_nombre_generico_no_cruza` (`Solar Norte` → `"anclas_insuficientes"` o `"sin_registro"`); `test_ordinal_no_se_mezcla` (`BESS Arica` no cruza `BESS Arica II`); `test_cuatro_prefijos_de_tipo_se_ignoran` (`Parque Fotovoltaico Planchón` ≡ `BESS Parque Fotovoltaico Planchón`); `test_oasis_paraguas_no_cruza` (`Oasis de Atacama` → `"sin_registro"`); `test_cruce_ya_no_se_sostiene` (cambia el MWh del registro y devuelve el cruce en `ya_no_se_sostienen`); `test_guardar_no_duplica_el_par`; `test_errores_id_inexistente`; `test_cli_cruzar_nombres_sin_cruce_imprime_motivo`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_cruces.py -q` → FAIL.
- [ ] **Step 3: Implement `cruces.py` y el comando.** Regla del spec (sección 2): anclas A1 nombre núcleo igual, A2 región, A3 MWh ±`tolerancia` (también tras ×1000 del MWh del mapa cuando la razón mapa/registro cae en 0,001 ±15 %: ancla "mwh_unidad"), A4 grupo (`grupos.csv`, o palabra distintiva del grupo contenida en el titular → fuerza débil). Pasa con (A1 y A2) o (A2, A3 y A4), único candidato. `fuente_url` se arma con `config["plantilla_url_reporte"]`; `cita` es la línea del registro (`nombre | grupo | region | comuna | mwh`).
- [ ] **Step 4: Run** `python3 -m pytest -q` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests config datos/grupos.csv && git commit -m "cruces de nombres: regla de cruce, cruzar-nombres y grupos.csv"`.

### Task 3: Correcciones de capacidad

**Files:**
- Create: `src/acera/capacidades.py`, `tests/test_capacidades.py`
- Modify: `src/acera/pipeline.py` (nueva función `_corregir(raiz, ent, regs, pares) -> tuple[Entradas, list[Registro], list[Correccion], list[Correccion]]` que usan `_construir` y `renderizar` justo después de que existen los ids; `estado/resumen.json` sigue con los totales de las filas crudas; pasa aplicadas y obsoletas al resumen), `src/acera/entradas.py` (solo `validar_entrada` suma `capacidades.errores`), `src/acera/resumen.py` (secciones), `src/acera/cli.py` (comando `corregir-capacidad`), `config/pais.json` (`duracion_min`, `duracion_max`, `duracion_sospecha_min`, `duracion_sospecha_max` con 0,5 / 12 / 0,25 / 16), `tests/test_cli.py`

**Interfaces:**
- Consumes: `lectura.Fila` (`mw_alm`, `mwh`, `nombre`, `url_seia`), `cruces.cargar`, `registro.cargar`, `verificar.cifras_coinciden`/`cita_en_texto`, `datos.Dato` y su verificación de fuente (ver `verificar.verificar_publicos`).
- Produces:
  - `duracion(mw: float | None, mwh: float | None) -> float | None`.
  - `factor_sospechado(mw: float | None, mwh: float | None, config: dict) -> float | None` (1000.0 o 0.001 si la duración está fuera de la banda sospechosa y el factor la deja dentro de 0,5 a 12 h; si no, `None`).
  - `@dataclass(frozen=True) class Correccion: id_proyecto: str; mwh_mapa: float; mwh_corregido: float; factor: float; duracion_antes: float; duracion_despues: float; fuente_url: str; tipo_fuente: str; cita: str; fecha: str; fecha_fuente: str`.
  - `validar_correccion(c: Correccion, mw: float | None, config: dict) -> list[str]` (fallos: factor ≠ 1000 y ≠ 1/1000, `mwh_corregido != mwh_mapa * factor` ±1 %, duración final fuera de 0,5 a 12 h, cifra de la cita ≠ `mwh_corregido` ±`tolerancia`).
  - `cargar(raiz) -> list[Correccion]`, `guardar(raiz, c) -> None` (atómico; un id solo una vez), `errores(raiz) -> list[str]`.
  - `aplicar(filas: list[Fila], correcciones: list[Correccion], pares: dict[int, str]) -> tuple[list[Fila], list[Correccion], list[Correccion]]` (filas corregidas, aplicadas, obsoletas; `pares` es el mismo `fila -> id` que usa `_ensamblar`; una corrección se aplica solo si el `mwh` actual de la fila es igual a `mwh_mapa`) y `aplicar_a_registros(regs: list[Registro], aplicadas: list[Correccion]) -> list[Registro]` (copias con `mwh` corregido).
  - `sospechas(filas, ids, correcciones, config) -> list[tuple[str, str, float, float]]` (id, nombre, mwh, duración) de las sospechosas sin corrección.
  - CLI: `acera corregir-capacidad --id P0098 --mwh 3010 --fuente-url URL --tipo-fuente oficial|empresa|prensa --cita "..." --fecha-fuente AAAA-MM-DD [--raiz R]`; si la fuente es el registro del Ministerio (`--fuente-url` igual a la URL armada del mes y proyecto cruzado fuerte), la cita es la línea del registro y no hace falta descargar nada.

- [ ] **Step 1: Write the failing tests** en `tests/test_capacidades.py` y `tests/test_cli.py`: `test_duracion_elena_es_sospechosa` (430 MW, 3,01 MWh → factor 1000.0); `test_cochrane_no_se_corrige` (20 MW, 4 MWh → `None`); `test_duracion_normal_no_es_sospechosa` (100 MW, 400 MWh → `None`); `test_correccion_rechaza_factor_100`; `test_correccion_rechaza_cita_con_otra_cifra`; `test_cifra_con_punto_de_miles_en_la_cita` (cita "...3.010 MWh..." para `mwh_corregido=3010.0` pasa); `test_cifra_en_gwh_en_la_cita` (cita "...3,01 GWh..." pasa); `test_aplicar_corrige_solo_si_el_mapa_no_cambio`; `test_aplicar_no_corrige_dos_veces` (mapa ya en 3010 → obsoleta); `test_correccion_de_id_retirado_avisa`; `test_no_se_edita_el_csv_del_mapa` (hash del CSV igual antes y después de `procesar`); `test_resumen_json_usa_totales_crudos` (los totales de `estado/resumen.json` no cambian con la corrección); `test_procesar_no_falla_por_totales_al_corregir` (una corrección de +3000 MWh no dispara `_errores_csv`); `test_pendientes_usa_mwh_corregido` (P0098 sale ordenado con 3010); `test_resumen_pr_lista_correcciones_y_sospechas`; `test_cli_corregir_capacidad_registra_con_registro_ministerio`; `test_cli_corregir_capacidad_rechaza_sin_cruce_fuerte`; `test_errores_correcciones_factor_invalido_hace_fallar_validar`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_capacidades.py -q` → FAIL.
- [ ] **Step 3: Implement `capacidades.py` y conectarlo.** `entradas.preparar` no cambia (valida las filas crudas como hoy). Los ids nacen después, en `_comparacion`: `pipeline._corregir` corrige las filas con `aplicar(ent.filas, cargar(raiz), pares)` y los `regs` con `aplicar_a_registros`, y el resto de `_construir`/`renderizar` (`_ensamblar`, pendientes, resumen del PR, `escribir_estado` NO: `estado/proyectos.csv` y `estado/resumen.json` quedan crudos, porque la identidad entre meses empareja por (tecnologia, mw_alm, mwh) y un estado corregido puede intercambiar ids); el resto (`_ensamblar`, pendientes, resumen del PR, dashboard) recibe los corregidos. `resumen.py` agrega dos secciones: "Capacidades corregidas (revisar)" (id, nombre, antes, después, factor, fuente, cita, y "ya no hace falta" para obsoletas) y "Sospechas sin confirmar" (primeras `MAX_LISTA`).
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests config && git commit -m "correcciones de capacidad: deteccion, corregir-capacidad y aplicacion en preparar"`.

**Entrega visible (la hace el controlador, no el implementador):** con las tareas 1 a 3 revisadas, en `datos/2026-12`: copiar el PDF de octubre a `entrada/ministerio/`, `procesar`, correr `cruzar-nombres` y `corregir-capacidad` con los proyectos del registro, regenerar y mostrar a la persona dueña el dashboard y la sección "Capacidades corregidas".

### Task 4: Nombres comerciales en la verificación y cruces en el PR

**Files:**
- Modify: `src/acera/verificar.py` (`verificar_publicos` y `verificar_fila`), `src/acera/resumen.py` (sección "Cruces nuevos (revisar)" y "Cruces que ya no se sostienen"), `src/acera/pipeline.py`, `tests/test_verificar.py`, `tests/test_resumen.py`

**Interfaces:**
- Consumes: `cruces.cargar`, `cruces.ya_no_se_sostienen`.
- Produces: `verificar_fila(..., conocidos=...)` sin cambio de firma; los nombres comerciales de `cruces.csv` entran al conjunto `proyecto` de `verificar_fila` (vía `Alias` o un parámetro nuevo `nombres_extra: Iterable[str] = ()`), y no se usan como `conocidos` de otros proyectos.

- También en esta tarea: `verificar-datos` comprueba las filas de `datos/correcciones_mwh.csv` con `tipo_fuente` prensa o empresa (la cita aparece en el texto de la fuente, también por copia archivada si `robots.txt` bloquea, y la cifra coincide con `mwh_corregido` ±`tolerancia`); las de tipo oficial que citan el registro del Ministerio se comprueban contra `registro_ministerio.csv` (el mes y la línea existen). Fallos y "no verificable" salen con el mismo formato que las filas de proveedor.

- [ ] **Step 1: Write the failing tests:** `test_verificar_datos_comprueba_correccion_de_prensa` (cita ausente de la fuente → fallo; cita presente con 3.010 MWh y `mwh_corregido=3010` → pasa), `test_verificar_datos_correccion_oficial_exige_linea_en_el_registro`, `test_verificar_acepta_nombre_comercial_con_cruce` (fila de P0099 con cita "Zelestra signs ... Sungrow ... Aurora hybrid project..." pasa solo si `cruces.csv` tiene el par `P0099/Aurora`); `test_verificar_rechaza_nombre_comercial_sin_cruce`; `test_nombre_comercial_de_otro_proyecto_sigue_siendo_ajeno`; `test_resumen_pr_lista_cruces_nuevos_con_fuerza_y_estado_distinto`; `test_resumen_pr_lista_cruces_que_ya_no_se_sostienen`; `test_cruce_no_altera_identidad_entre_meses` (los ids de `procesar` no cambian con o sin `cruces.csv`).
- [ ] **Step 2: Run** `python3 -m pytest tests/test_verificar.py tests/test_resumen.py -q` → FAIL.
- [ ] **Step 3: Implement.** `verificar_publicos` carga `cruces.cargar(raiz)` y los pasa a `verificar_fila`; las dos secciones nuevas del resumen se arman con `cruces.ya_no_se_sostienen`; `validar_entrada` suma `cruces.errores` y `capacidades.errores`.
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests && git commit -m "verificar acepta nombres comerciales con cruce; cruces en el resumen del PR"`.

### Task 5: Protocolo, skill y documentación

**Files:**
- Create: `.claude/skills/investigar-pendientes-bess/referencias/cruces-y-capacidades.md` (flujo: subir PDF, `cruzar-nombres`, cuándo usar el nombre comercial en la cita, `corregir-capacidad`, fuentes, tope de búsquedas, qué NO hacer con paraguas como "Oasis de Atacama")
- Modify: `.claude/skills/investigar-pendientes-bess/SKILL.md` (máximo 6 líneas que enlazan el archivo nuevo; sigue ≤270), `tests/test_skill.py` (nuevo test: el archivo existe, está enlazado y nombra `cruzar-nombres` y `corregir-capacidad`), `README.md`, `docs/PR-plantilla.md` (las tres secciones nuevas del PR y la subida mensual de `entrada/ministerio/`), `docs/superpowers/specs/2026-12-02-puente-de-nombres-design.md` (marcar "Implementado"; en la sección 2 agregar el tiering R8: si exactamente un candidato tiene A1 gana aunque otros solo coincidan por cifra, 2 o más con A1 o sin A1 y 2 o más por cifra no cruzan nada; y cambiar "ya no hace falta" por "el mapa cambió" / "ya corregido en el mapa")

- [ ] **Step 1: Write the failing test** `test_skill_enlaza_cruces_y_capacidades` en `tests/test_skill.py`: el enlace está en SKILL.md, el archivo existe, nombra los dos comandos y `SKILL.md` tiene ≤270 líneas.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_skill.py -q` → FAIL.
- [ ] **Step 3: Write** el archivo de referencia, el enlace y los cambios de `README.md` y `docs/PR-plantilla.md`.
- [ ] **Step 4: Run** `python3 -m pytest -q` → todo pasa.
- [ ] **Step 5: Commit** `git add -A .claude docs README.md tests && git commit -m "skill y docs: flujo de cruces y correcciones de capacidad"`.

### Task 6: Marca de valor corregido en el dashboard

**Files:**
- Modify: la función que arma los datos del dashboard (`construir_datos`, ver `src/acera/render.py`) y `src/acera/pipeline.py` (`_ensamblar` recibe las correcciones aplicadas), `plantilla/app.js`, `plantilla/metricas.js` si hace falta un helper, `plantilla/dashboard.css`, `plantilla/dashboard.html` (pie de tabla)
- Test: `tests/test_render_datos.py`, `tests/test_render_html.py`, `plantilla/tests/*.test.*`

**Interfaces:**
- Consumes: `capacidades.Correccion` (campos `mwh_mapa`, `mwh_corregido`, `fuente_url`, `tipo_fuente`, `fecha_fuente`) de las correcciones aplicadas que devuelve `pipeline._corregir`.
- Produces: cada proyecto del JSON del dashboard gana `mwh_mapa: number | null` y `corregido: bool` (`true` solo si hay una corrección aplicada; `mwh_mapa` es el valor que traía el mapa); `metricas.js` exporta `notaCorreccion(p) -> string` ("" si no está corregido; si lo está, `"Corregido: el mapa dice 3,01 MWh. Fuente (oficial): <url>"` con coma decimal y punto de miles, vía `fmtNum`).

- [ ] **Step 1: Write the failing tests:** en Python `test_datos_del_dashboard_marcan_el_proyecto_corregido` (el proyecto corregido trae `corregido=True`, `mwh_mapa=3.01`, `mwh=3010.0`; uno no corregido `corregido=False`, `mwh_mapa=None`); `test_html_sin_interno_tambien_marca_la_correccion`; `test_pie_de_tabla_explica_el_simbolo`; en Node `notaCorreccion devuelve cadena vacía sin corrección`, `notaCorreccion usa coma decimal y punto de miles` (3,01 y 1.334), `notaCorreccion no inyecta HTML` (una fuente_url con `<script>` sale escapada o descartada); un test que el total de cards y los gráficos no cambian de valor (solo se agrega la marca).
- [ ] **Step 2: Run** `python3 -m pytest tests/test_render_datos.py tests/test_render_html.py -q` y `node --test plantilla/tests/*.test.*` → FAIL.
- [ ] **Step 3: Implement.** La tabla de proyectos muestra el MWh con el símbolo "†" pegado y el texto de `notaCorreccion` como `title` y en el pie de la tabla ("† Capacidad corregida respecto al mapa de ACERA; ver nota al pasar el cursor"); el símbolo solo aparece en proyectos corregidos. Sin datos internos nuevos: la versión sin interno lleva la misma marca.
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src plantilla tests && git commit -m "dashboard: marca de valor corregido con el MWh del mapa y la fuente"`.

### Task 7: Sección "Capacidades distintas" del resumen del PR

**Files:**
- Modify: `src/acera/resumen.py`, `src/acera/pipeline.py` (`_pendientes_y_resumen` pasa el registro y los proyectos), `src/acera/capacidades.py` (función de comparación)
- Test: `tests/test_resumen.py`, `tests/test_capacidades.py`
- Create: `datos/capacidades_confirmadas.csv` (columnas `id_proyecto,mw,mwh,confirmado_por,fecha,nota`; lo escribe Claude a partir de lo que la persona dueña confirma en el chat; entra al hash por ser `datos/*.csv`)

**Interfaces:**
- Consumes: `registro.cargar`, `cruces.evaluar` (o `cruces.cargar`), `identidad.Registro`.
- Produces: `capacidades.cargar_confirmadas(raiz: Path) -> dict[str, tuple[float | None, float]]` (id → (mw, mwh) confirmados por la persona dueña; error claro por línea si el id no existe o las cifras no son números) y `capacidades.distintas(registro: list[FilaRegistro], proyectos: list[Registro], grupos: dict, config: dict, hoy: date) -> list[tuple[str, str, float, float, float]]` (id, nombre, MWh del mapa, MWh del registro, razón mapa/registro) para los proyectos que cruzan con el registro del mes más reciente y cuyo MWh del mapa difiere más de `config["tolerancia"]` y NO es un error de unidad ×1000 (esos ya salen como corregidos o como sospechas); sección condicional "Capacidades distintas (mapa frente a registro)" en el resumen, fuera de `TITULOS`, con id, nombre, MWh del mapa, MWh del registro y la razón; sin cambios en el dashboard. Un proyecto con una fila en `capacidades_confirmadas.csv` cuyo MWh confirmado coincide con el del mapa (±`tolerancia`) NO se lista como distinto: sale en una línea aparte "confirmadas por la persona dueña (el mapa es correcto)" con el MWh del registro y el confirmado (caso BESS Las Salinas: mapa 200 MW / 800 MWh confirmado, el registro dice 170 MW / 200 MWh); si el MWh confirmado difiere del mapa, se lista como "confirmada, falta corregir" con la instrucción de `corregir-capacidad` (caso Copihue Nuevo).

- [ ] **Step 1: Write the failing tests:** `test_distintas_lista_las_salinas_y_copihue` (mapa 800 frente a registro 200 → razón 4,0; mapa 100 frente a registro 80 → razón 1,25), `test_confirmada_con_el_mapa_correcto_no_se_lista_como_distinta` (Las Salinas con 200 MW / 800 MWh confirmados), `test_confirmada_distinta_del_mapa_sale_como_falta_corregir` (Copihue 20 MW / 80 MWh), `test_cargar_confirmadas_rechaza_id_inexistente`, `test_distintas_ignora_error_de_unidad` (3,01 frente a 3010 no aparece), `test_distintas_ignora_los_que_no_cruzan`, `test_distintas_usa_el_mes_mas_reciente`, `test_resumen_lista_capacidades_distintas_y_no_sale_vacia`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_capacidades.py tests/test_resumen.py -q` → FAIL.
- [ ] **Step 3: Implement** `distintas` y la sección (tope `MAX_LISTA`, respeta `MAX_CARACTERES`).
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests && git commit -m "resumen del PR: capacidades distintas entre el mapa y el registro"`.

### Task 8: Corrección confirmada por la persona dueña (factor libre)

**Files:**
- Modify: `src/acera/capacidades.py` (`validar_correccion`, `ejecutar` de `corregir-capacidad`), `src/acera/entradas.py` (validar suma los errores de `capacidades_confirmadas.csv` si no estaban), `tests/test_capacidades.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `capacidades.cargar_confirmadas` (Task 7), `cruces.cargar` (cruce fuerte), `registro.cargar`.
- Produces: `validar_correccion(c: Correccion, mw: float | None, config: dict, confirmadas: dict[str, tuple[float | None, float]] | None = None) -> list[str]`: el factor sigue siendo 1000 o 1/1000 salvo cuando el id está en `confirmadas` y su MWh confirmado coincide con `c.mwh_corregido` (±1 %) Y la fuente es el registro del Ministerio con cruce fuerte (`tipo_fuente == "oficial"`); en ese caso se acepta cualquier factor, pero la duración final sigue entre `duracion_min` y `duracion_max` y la cifra del registro debe coincidir con `mwh_corregido` (±`tolerancia`). `correcciones_mwh.csv` no cambia de columnas (el factor se guarda tal cual, por ejemplo 0.8). Además `validar_correccion` rechaza una `fuente_url` que no sea `http(s)://` con host (hoy solo la CLI lo exige: una fila editada a mano con `javascript:` pasaría `validar`).

- [ ] **Step 1: Write the failing tests:** `test_correccion_con_fuente_url_no_http_se_rechaza` (`javascript:alert(1)`, `data:text/html,x`, `ftp://x`, vacía, sin host → fallo de `validar`), `test_factor_libre_solo_con_confirmacion_de_la_dueña_y_registro` (Copihue Nuevo: mapa 100 MWh, 20 MW, confirmado 80, registro 80 → factor 0.8, duración 4 h, se acepta); `test_factor_08_sin_confirmacion_se_rechaza`; `test_factor_libre_con_confirmacion_pero_fuente_prensa_se_rechaza`; `test_factor_libre_rechaza_si_el_registro_no_coincide_con_lo_confirmado`; `test_factor_libre_rechaza_duracion_fuera_de_banda`; `test_cli_corregir_capacidad_copihue_de_punta_a_punta` (cruce fuerte, confirmada, `corregir-capacidad --mwh 80` guarda y `procesar` muestra 80 en dashboard y `pendientes.json`, estado crudo con 100); `test_las_salinas_confirmada_sin_correccion` (no hay fila en `correcciones_mwh.csv` y el PR la pone en "confirmadas").
- [ ] **Step 2: Run** `python3 -m pytest tests/test_capacidades.py tests/test_cli.py -q` → FAIL.
- [ ] **Step 3: Implement** la excepción del factor libre y el mensaje de rechazo que explica "factor distinto de 1000: falta confirmación de la persona dueña en datos/capacidades_confirmadas.csv".
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests && git commit -m "correcciones: factor libre cuando la persona dueña confirma y el registro oficial coincide"`.

### Task 9: Matriz instalada del boletín (potencia total y por tecnología)

**Pedido de la persona dueña (2026-12-02):** la tarjeta de la matriz debe mostrar la capacidad total instalada de la matriz eléctrica chilena (alrededor de 40 GW), considerando térmica, ERNC, hidráulica, ERNC + H2 y almacenamiento. Hoy la tarjeta solo sabe la generación de BESS en GWh del boletín y sin boletines muestra "sin dato".

**Files:**
- Modify: `src/acera/boletin.py`, `src/acera/pipeline.py` (`_actualizar_matriz` y el `dict` de la matriz que llega a `_ensamblar`), `src/acera/render.py` (`"matriz"` en el JSON del dashboard y `hash_entradas`: excluir también `matriz_potencia.csv`, que se deriva de los boletines como `matriz_energia.csv`), `plantilla/app.js` (`dibujarMatriz`), `plantilla/dashboard.css`, `plantilla/dashboard.html` si hace falta
- Create: `tests/fixtures/boletin_tabla_potencia_2026-10.txt` (extracto de la tabla "Potencia Neta [MW]" del boletín de octubre 2026: de la línea `ERNC` a `Total General`, con las notas [1] y [2]; el texto completo convertido está en `/tmp/claude-0/-home-user-ACERA-Dashboard/bff7f1a3-6058-5752-8ddf-4fd136e2c3f0/scratchpad/acera.txt`, líneas 248-310)
- Test: `tests/test_boletin.py`, `tests/test_render_datos.py`, `tests/test_render_html.py`, `plantilla/tests/*.test.*`

**Interfaces:**
- Produces:
  - `boletin.leer_potencia(texto: str) -> dict | None` con `{"periodo": "AAAA-MM", "mw": {"termica": float, "ernc": float, "hidraulica": float, "ernc_h2": float, "almacenamiento": float}, "mw_total": float, "mwh_almacenamiento": float}` (MW netos de las filas de nivel superior `Térmica`, `ERNC`, `Hidráulica Convencional`, `ERNC + H2`, `Almacenamiento` y `Total General`; `mwh_almacenamiento` es el MWh de la fila `Total General` de la última columna o de `Almacenamiento`); `None` si falta una fila o si la suma de las cinco categorías difiere del total en más de 0,5 % (se avisa, nunca se adivina).
  - `boletin.actualizar_potencia(dir_boletines: Path, csv_salida: Path) -> list[str]` (avisos; mismo patrón que `actualizar_matriz`: un periodo por fila, el boletín más reciente gana, aviso si dos boletines dan cifras distintas para el mismo periodo) y `boletin.ultima_potencia(csv_entrada: Path) -> dict | None`; CSV `datos/matriz_potencia.csv` con columnas `periodo,mw_termica,mw_ernc,mw_hidraulica,mw_ernc_h2,mw_almacenamiento,mw_total,mwh_almacenamiento`.
  - El `dict` de matriz de `render` gana `"potencia": {"periodo", "total_mw", "por_tecnologia": [{"clave","nombre","mw","pct"}...], "almacenamiento_mwh"}` o `None` si no hay (`nombre` en español: "Térmica", "ERNC", "Hidráulica", "ERNC + H2", "Almacenamiento"; `pct` = mw / total, en 0-1).
- Dashboard (decisiones de diseño del controlador): la tarjeta pasa a titularse "Matriz eléctrica instalada": valor grande `40,6 GW` (más `(40.552 MW)` en el detalle), una fila por tecnología con barra proporcional (MW, % del total), la fila de almacenamiento marcada y con su MWh (`758 MW / 3.438 MWh`), y una línea "Boletín ACERA de octubre 2026. No depende de los filtros." La línea previa de generación BESS en GWh (`gwh`, `pct`) se conserva como segunda línea pequeña cuando existe. Sin boletín o sin potencia: "sin dato" y "Falta el boletín mensual de ACERA." Todo el texto entra con `textContent`.

- [ ] **Step 1: Write the failing tests:** Python: `test_leer_potencia_del_boletin_de_octubre` (periodo `2026-10`; térmica 11993, ERNC 20941, hidráulica 6857, ERNC + H2 3, almacenamiento 758, total 40552, MWh 3438), `test_leer_potencia_rechaza_suma_que_no_cuadra` (se altera el total a 41.200 → `None`), `test_leer_potencia_rechaza_fila_faltante`, `test_leer_potencia_acepta_punto_de_miles` (`"3.438 MWh"`, `"40.552"`), `test_actualizar_potencia_un_periodo_por_fila_y_el_mas_reciente_gana`, `test_actualizar_potencia_avisa_cifras_distintas_para_el_mismo_periodo`, `test_matriz_potencia_no_entra_al_hash_de_entradas`, `test_render_datos_trae_potencia_con_porcentajes_que_suman_uno`, `test_html_sin_interno_muestra_la_matriz_instalada`; Node/Playwright: la tarjeta muestra `40,6 GW`, 5 filas (Térmica, ERNC, Hidráulica, ERNC + H2, Almacenamiento) con los MW exactos y `758 MW / 3.438 MWh`, y sin potencia muestra "sin dato"; una `nombre` hostil (`<img onerror=1>`) no inyecta HTML.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_boletin.py tests/test_render_datos.py tests/test_render_html.py -q` y `node --test plantilla/tests/*.test.*` → FAIL.
- [ ] **Step 3: Implement** el lector, el CSV derivado, el cableado del `dict` de matriz y la tarjeta.
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src plantilla tests config && git commit -m "dashboard: matriz instalada del boletin (potencia total y por tecnologia)"`.

### Task 10: `fragmentos` encuentra proyectos por nombre núcleo y nombre comercial

**Pedido de la persona dueña (2026-12-02):** lo más importante del dashboard es saber qué fabricante de baterías (BESS) tiene cada proyecto; solo `bateria`, no EPC ni BoP. Hallazgo: `fragmentos` busca el nombre completo del mapa ("BESS Gran Teno", "Parque Fotovoltaico Monte Águila") y la prensa escribe "Gran Teno" o "Monte Águila"; un artículo de ess-news que dice que BYD suministra Gran Teno, Planchón, Tamango y Monte Águila no produjo ningún fragmento.

**Files:**
- Modify: `src/acera/fragmentos.py` (y `src/acera/cli.py` si el comando necesita `--raiz` o leer `config/pais.json`), `.claude/skills/investigar-pendientes-bess/referencias/cruces-y-capacidades.md` (una frase de uso)
- Test: `tests/test_fragmentos.py`, `tests/test_skill.py` si hace falta

**Interfaces:**
- Consumes: `cruces.nombre_nucleo(texto: str, config: dict) -> frozenset[str]` y la lista de palabras de tipo y genéricas de `config/pais.json`; `cruces.cargar(raiz)` para `nombre_comercial` guardados; `datos/alias.csv` como hoy.
- Produces: `fragmentos` busca por proyecto, además del nombre completo y los alias de hoy: (a) el nombre núcleo como frase contigua ("gran teno", "monte aguila") cuando tiene al menos una palabra distintiva no genérica y la frase mide 5 caracteres o más, y (b) cada `nombre_comercial` guardado en `datos/cruces.csv` para ese proyecto. El campo `por` de cada fragmento dice `nombre`, `titular`, `nucleo` o `comercial`. Un nombre núcleo que sea de más de un proyecto pendiente (p. ej. "Algarrobal" de dos proyectos) no se usa (evita atribuir el fragmento a ambos) y el resumen impreso lo dice; los ordinales se respetan ("Arica" no encuentra "Arica II", como en `verificar_fila`).

- [ ] **Step 1: Write the failing tests:** `test_encuentra_gran_teno_por_nombre_nucleo` (pendiente `BESS Gran Teno`, texto "...BYD ... Gran Teno has 939 MWh of storage..." → fragmento con `id`, `por == "nucleo"`), `test_encuentra_monte_aguila_sin_prefijo_de_tipo` (pendiente `Parque Fotovoltaico Monte Águila`), `test_nombre_generico_no_genera_fragmentos` (`Solar Norte`), `test_nucleo_ambiguo_entre_dos_pendientes_no_se_usa_y_se_avisa`, `test_ordinal_no_se_mezcla_en_fragmentos` (`Arica` frente a `Arica II`), `test_encuentra_por_nombre_comercial_guardado` (cruces.csv con `Aurora` para P0099), `test_el_comportamiento_por_nombre_completo_no_cambia` (los tests existentes siguen verdes) y el test de rendimiento existente sigue verde.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_fragmentos.py -q` → FAIL.
- [ ] **Step 3: Implement** la búsqueda por núcleo y por nombre comercial con la misma ventana de frase (300 a 500 caracteres) y sin cambiar las reglas de acceso (`red.py`).
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests .claude && git commit -m "fragmentos: busca por nombre nucleo y por nombre comercial guardado"`.

### Task 11: Proyectos con BESS en el registro pero sin MWh en el mapa

**Hallazgo:** Observatorio del Verano (P0841, Verano Energy, BESS 607 MWh en construcción según el Ministerio, Sungrow confirmado por la prensa) y Los Maitenes (P0695) están en el mapa como "Aprobado" sin MWh, así que `pendientes.json` no los lista, el dashboard los muestra sin capacidad y la tabla de proveedores no puede contarlos.

**Files:**
- Modify: `src/acera/capacidades.py`, `src/acera/pipeline.py`, `src/acera/pendientes.py` si el umbral lo filtra, `src/acera/resumen.py`, `config/pais.json` si hace falta
- Test: `tests/test_capacidades.py`, `tests/test_pendientes.py`, `tests/test_cli.py`, `tests/test_resumen.py`

**Interfaces:**
- Produces: una corrección "capacidad completada": cuando el MWh del mapa falta (vacío o 0), el proyecto tiene un cruce FUERTE con una fila del registro del Ministerio y la fuente es esa fila, `corregir-capacidad` registra `mwh_mapa = 0`, `factor` vacío y `mwh_corregido` = MWh del registro (sin confirmación de la persona dueña: es un dato que el mapa no trae, no una discrepancia); `validar` la acepta solo con fuente oficial del reporte del Ministerio (misma regla de URL), duración (MWh / MW del registro) entre 0,5 y 12 h y `mwh_corregido` > 0. `aplicar` la aplica solo mientras el mapa siga sin MWh; si el mapa ya trae uno, queda "el mapa cambió". Con la capacidad completada el proyecto entra a `pendientes.json` (ordenado como cualquier otro) y a las tablas del dashboard con la marca †. El PR la lista en "Capacidades corregidas (revisar)" como "completada desde el registro".

- [ ] **Step 1: Write the failing tests:** `test_completa_capacidad_faltante_con_cruce_fuerte` (P0841 con MWh vacío, registro 607 → corrección aplicada, MWh 607), `test_no_completa_sin_cruce_fuerte`, `test_no_completa_si_el_mapa_ya_trae_mwh`, `test_proyecto_completado_entra_a_pendientes`, `test_completada_se_marca_en_el_dashboard`, `test_validar_rechaza_completada_con_url_que_no_es_del_registro`, `test_resumen_dice_completada_desde_el_registro`.
- [ ] **Step 2: Run** los tests nuevos → FAIL.
- [ ] **Step 3: Implement** la corrección con `mwh_mapa = 0`/factor vacío y su lectura/validación sin romper las columnas del CSV.
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests config && git commit -m "correcciones: capacidad completada desde el registro cuando el mapa no trae MWh"`.

### Task 12: Cifras distintas son aviso (no rechazo) cuando la cita nombra el proyecto

**Decisión de la persona dueña (2026-12-02, "sí"):** si la cita nombra el proyecto (por el nombre del mapa, un alias o un nombre comercial guardado en `cruces.csv`) y nombra al proveedor, una diferencia de cifras entre la fuente y el mapa deja de ser un fallo y pasa a ser un aviso que ella revisa en el PR. Si la cita NO nombra el proyecto (se identifica solo por la ventana o por titular + región), la regla de cifras sigue bloqueando como hoy. Caso real: "The deal covers 468 batteries of BYD’s MC Cube T model ... Gran Teno, Planchón, Tamango, and Monte Águila." (prensa 939/402/168 MWh frente a 800/300/140 en el mapa) debe confirmar BYD en los cuatro.

**Files:**
- Modify: `src/acera/verificar.py` (`verificar_fila`, `verificar_publicos`, salida y resumen de `verificar-datos`), `src/acera/resumen.py` y `src/acera/pipeline.py` (sección del PR), `src/acera/cli.py` si hace falta, `.claude/skills/investigar-pendientes-bess/referencias/cruces-y-capacidades.md` (una frase), `docs/PR-plantilla.md`
- Create: nada en el repo; `verificar-datos` escribe el archivo derivado `datos/avisos_verificacion.csv`
- Test: `tests/test_verificar.py`, `tests/test_resumen.py`, `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `verificar_fila(dato, texto_fuente, reg, alias, *, conocidos=(), hermanos_en_region=0, nombres_extra=(), avisos: list[str] | None = None) -> list[str]`: si se pasa `avisos`, el aviso de cifras distintas se agrega ahí y NO a los fallos cuando el proyecto aparece nombrado dentro de la cita; la firma anterior sigue funcionando (sin `avisos` el comportamiento es el actual para todo lo demás, y la discrepancia de cifras con proyecto nombrado en la cita se descarta en silencio solo si `avisos` es None? NO: sin `avisos`, se conserva el rechazo de hoy para no cambiar a llamadores desconocidos).
  - `verificar-datos` escribe `datos/avisos_verificacion.csv` con columnas `id_proyecto,campo,valor,fuente_url,aviso,fecha`, reemplazando las filas de las filas verificadas en esa corrida (las filas que ya no tienen aviso se quitan; las de filas no verificadas en esta corrida se conservan), escritura atómica; la salida imprime `aviso: P0102 bateria BYD: cifras de la fuente (939 MWh, 402 MWh...) distintas de las del mapa (200,0 MW, 800,0 MWh)` y el resumen cuenta `N fila(s) con aviso de cifras`.
  - Sección condicional del PR "Filas con cifras distintas a las del mapa (revisar)" (fuera de `TITULOS`, con límite propio) que lista id, nombre del proyecto, proveedor, fuente y el texto del aviso; `validar` revisa el formato del archivo (ids existentes, columnas).

- [ ] **Step 1: Write the failing tests:** `test_cifras_distintas_con_proyecto_nombrado_en_la_cita_son_aviso` (cita real de BYD y Gran Teno con nombre comercial guardado; sin fallos y con un aviso que menciona 939 MWh y 800), `test_cifras_distintas_sin_nombre_en_la_cita_siguen_siendo_fallo` (proyecto solo por ventana o por titular + región), `test_sin_parametro_avisos_conserva_el_rechazo`, `test_verificar_datos_escribe_el_archivo_de_avisos_y_lo_reemplaza`, `test_las_filas_ya_sin_aviso_se_quitan_del_archivo`, `test_resumen_del_pr_lista_las_cifras_distintas`, `test_validar_rechaza_un_archivo_de_avisos_con_id_inexistente`, `test_el_aviso_no_oculta_otros_fallos` (si además falta el proveedor en la cita, sigue fallando).
- [ ] **Step 2: Run** `python3 -m pytest tests/test_verificar.py tests/test_resumen.py tests/test_cli.py -q` → FAIL.
- [ ] **Step 3: Implement.** Reutiliza el cálculo de cifras existente; el único cambio de regla es dónde cae el mensaje de cifras cuando el proyecto está nombrado en la cita.
- [ ] **Step 4: Run** `python3 -m pytest -q` y `node --test plantilla/tests/*.test.*` → todo pasa.
- [ ] **Step 5: Commit** `git add -A src tests docs .claude && git commit -m "verificar: cifras distintas son aviso cuando la cita nombra el proyecto; archivo de avisos y seccion del PR"`.
