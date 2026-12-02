# Puente de nombres: del nombre de la prensa al proyecto del mapa

Fecha: 2026-12-02. Estado: Implementado (secciones 1 a 6). Amplía el diseño base
(`2026-11-30-dashboard-bess-chile-design.md`); no cambia nada de lo ya aprobado salvo lo que se
dice en "Reglas que cambian".

## Intención y por qué

El mapa de ACERA nombra cada proyecto con el nombre del permiso (por ejemplo "Layla del Verano",
titular "LAYLA DE VERANO SPA"). La prensa y las empresas usan el nombre comercial ("Observatorio",
"Aurora", "Oasis de Atacama"). Hoy Claude no puede unir los dos sin que la persona dueña le dicte
cada nombre. Eso no escala, y adivinar rompe la regla de no estimar.

Meta: que Claude encuentre solo, con fuente, el nombre comercial y la capacidad de cada proyecto, y
que las filas de proveedor puedan escribirse sobre el proyecto correcto sin que nadie dicte nombres.
La persona dueña revisa los cruces en el PR, después de que ya pasaron (decisión suya del
2026-12-02: "que pase solo y lo revisas en el PR").

Éxito (pruebas de aceptación con los datos reales de octubre 2026):
- "Aurora" → P0099 "BESS Estela" (Zelestra, Tarapacá, 935 MWh), por el nombre anterior del
  registro. Cruce fuerte.
- "BESS Elena Fase I", "Algarrobal 200 MW", "Gran Teno", "Planchón", "Tamango" y "Monte Águila"
  (fases de Grenergy) se cruzan por nombre idéntico y región, sin intervención. Cruces fuertes.
- "Observatorio del Verano" → P0806 "Layla del Verano" (Verano Energy, O'Higgins, 607 frente a 600
  MWh) pasa como cruce **débil** y sale marcado (además con "estado distinto": el mapa lo tiene
  Aprobado y el registro en construcción).
- Un nombre que da dos candidatos no cruza nada.
- "Oasis de Atacama" es un nombre paraguas, no un proyecto: no cruza. Una fuente que solo nombra el
  paraguas no confirma el proveedor de ninguna fase; solo sirven las fuentes que nombran la fase.

## Metas, no metas y anti-metas

Metas
- Leer el "Reporte de proyectos" mensual del Ministerio de Energía (PDF) y guardar sus filas BESS
  como registro estructurado: nombre, nombres anteriores, grupo dueño, región, comuna, MW, MWh,
  estado (operación, pruebas, construcción) y fecha prevista.
- Cruzar nombre comercial → registro → proyecto del mapa con una regla determinista y probada.
- Detectar errores de capacidad en el mapa, sobre todo el de unidad MWh/GWh (P0098 Elena Fase I:
  mapa 3,01 frente a 3.010 MWh del Ministerio) y **corregirlos solos** cuando una fuente externa
  lo confirma (decisión de la persona dueña, 2026-12-02: "corrige automáticamente bajo tu criterio,
  buscando en internet").
- Mostrar todo cruce y toda corrección en el resumen del PR.

No metas (en esta fase)
- No se edita nunca el CSV del mapa. Las correcciones viven en un archivo aparte
  (`datos/correcciones_mwh.csv`) y se aplican al construir el dashboard; el mapa queda intacto.
- No se raspa SEIA: su `robots.txt` es un desafío anti-bot de JavaScript; entrar sería saltarse una
  protección.
- No se descarga el PDF desde el pipeline ni desde Claude: `energia.gob.cl` da 403 en `robots.txt`.
  La persona dueña sube el PDF cada mes.
- No se leen las páginas de las empresas para sacar nombres (camino 2 de la conversación): queda
  para una fase posterior, solo si el registro oficial no alcanza.

Anti-metas (fallan aunque "funcionen")
- Un cruce incorrecto que haga escribir una fila de proveedor sobre el proyecto equivocado.
- Un cruce que pase por parecido de cifras entre dos proyectos que se confunden.
- Una corrección de capacidad sin fuente, o que se aplique en silencio (sin salir en el PR).
- Una corrección que tape una cifra que ACERA ya arregló en el mapa.

## Restricciones

- Solo biblioteca estándar; `pdftotext` ya lo usa `boletin.py` (`_pdf_a_texto`), se reutiliza.
- Nada de "Chile" en `src/`; lo propio del país va en `config/pais.json`.
- `CLAUDE.md` no pasa de 60 líneas; las reglas nuevas van en la skill y en el spec.
- El pipeline es determinista y sin red; la CI no cambia de permisos.
- Los archivos nuevos entran al hash de entradas (si no, `render` no regenera).

## Enfoques considerados

1. **Registros oficiales como puente (elegido).** Nombre en la prensa → mismo nombre (o nombre
   anterior) en el reporte del Ministerio → proyecto del mapa por región, capacidad y grupo.
   Fiable y con fuente oficial; cubre proyectos en construcción, pruebas y operación, que son los
   que tienen proveedor. Costo: una subida mensual y un lector de tablas de PDF.
2. **Páginas de las empresas.** Listan sus proyectos con comuna y MW. Cubre más, pero hay un sitio
   distinto por empresa y cada uno puede bloquear. Se deja para una fase posterior.
3. **Solo prensa.** Cruzar por cifras y región. Es lo más débil (dos proyectos de tamaño parecido
   se confunden). Se descarta como mecanismo único; la prensa sigue siendo la fuente del proveedor,
   no del cruce.

Decisión del dueño: cruce automático con revisión posterior en el PR. Mis decisiones (marcadas como
mías): el nombre idéntico cuenta como ancla; la discrepancia de capacidad solo se avisa; la persona
dueña sube el reporte cada mes.

## Diseño

### 1. Lector del reporte (`src/acera/registro.py`)
- Entrada: cualquier `*.pdf` de `entrada/ministerio/` (carpeta propia, para que `boletin.py` no lo
  confunda con un boletín) con nombre de mes en español y año de 4 dígitos, uno por mes; si hay
  dos del mismo mes, gana el último por nombre.
- Texto con `_pdf_a_texto`; se leen solo las tablas de BESS (columna tecnología con "BESS"). Una
  fila entra solo si se puede leer completa (nombre, titular, región, comuna, MW, MWh); las que
  no, se cuentan y se avisan, nunca se adivinan. Nombres partidos en dos líneas se unen.
- "(Ex-…)" en el nombre separa nombre actual y nombre anterior.
- Solo cuentan las filas cuya tecnología dice "BESS". Los proyectos híbridos que aparecen como
  "Solar" en otra tabla se ignoran. Las columnas de MW cambian entre tablas (operación tiene una,
  construcción más de una): el parser lee el encabezado de cada tabla. Los cruces solo usan MWh y
  región, no MW, así que esa ambigüedad no afecta a los cruces. Nombres partidos en 2 o 3 líneas, con
  el número de fila en medio, se unen.
- Salida generada: `datos/registro_ministerio.csv`, con una fila por proyecto y mes, acumulada
  (el mismo mes se reemplaza; los meses anteriores se conservan). Columnas: `mes, nombre,
  nombre_anterior, grupo, region, comuna, mw, mwh, estado, fecha_prevista`. Los números con punto
  de miles ("1.360") se leen con reglas propias del reporte, no con `parse_numero`.
- El PDF se guarda en git como el resto de `entrada/`.
- Si el PDF no trae ninguna fila BESS, o trae un 30 % menos que el mes anterior del registro,
  `validar` falla: el formato cambió y hay que revisar el lector. El primer mes no tiene mes anterior
  y solo exige al menos una fila.

### 2. Regla de cruce (`src/acera/cruces.py`)
Entrada: un nombre comercial (o un nombre del mapa), y opcionalmente MWh, región y grupo dados por
la fuente que lo cita. Candidatos: todos los proyectos del mapa.
- Nombre núcleo (decisión mía): al nombre normalizado de `normalizar.py` se le quitan las palabras
  de tipo (lista en `config/pais.json`: bess, pfv, pmgd, parque, fotovoltaico, proyecto, sistema,
  almacenamiento, energía, central, planta, de, del, la, el, ex y guiones). Quedan las palabras
  distintivas. Dos nombres coinciden si las palabras del nombre buscado están, como palabras
  completas, dentro de las del otro, y el buscado tiene al menos una palabra distintiva que no
  sea genérica (lista aparte: solar, sur, norte, este, oeste, fase, etapa y números solos). Así
  "Aurora" calza con "BESS PFV Aurora Solar" y "Parque Fotovoltaico Planchón" con "BESS Parque
  Fotovoltaico Planchón".
- Paso 1, nombre → registro: coincidencia de nombre núcleo con `nombre` o `nombre_anterior`. Si
  hay más de una fila del registro, no hay cruce.
- Paso 2, registro → mapa. Anclas:
  - A1 nombre del registro igual (normalizado) al del mapa;
  - A2 región igual;
  - A3 MWh dentro de ±15 % (también tras multiplicar el MWh del mapa por 1000, si la razón mapa /
    registro está en 0,001 ±15 %; eso es un error de unidad, y se avisa);
  - A4 grupo: el titular del mapa contiene el grupo del registro, o una palabra distintiva del
    grupo, o está en `datos/grupos.csv` (por ejemplo prefijo "GR " = Grenergy).
- Candidatos: proyectos de la misma región con A1 o A3. Regla de desempate (R8): si exactamente un
  candidato tiene A1, gana aunque otros solo coincidan por cifra (una coincidencia casual de MWh no
  hace ambiguo un nombre idéntico); con 2 o más con A1 no cruza nada; y sin A1, con 2 o más que
  coinciden solo por cifra, tampoco cruza nada.
- Pasa solo si queda un único candidato y cumple (A1 y A2) o (A2 y A3 y A4). Con dos o más
  candidatos del mismo nivel no pasa nada (decisión mía; "débil" no significa "ambiguo"). Es
  "fuerte" si cumple A1 y A2, o A2, A3 y A4 con A4 por grupo conocido; es "débil" si A4 es solo por
  una palabra del nombre. Se agrega la marca "estado distinto" cuando el mapa y el registro no
  están en la misma etapa.
- Un nombre comercial corresponde a un solo proyecto del mapa; un proyecto puede tener varios
  nombres comerciales (una fila por par).
- Cada cruce se guarda en `datos/cruces.csv`: `id_proyecto, nombre_comercial, nombre_registro,
  anclas, fuerza (fuerte|debil), estado_distinto, mes_registro, fuente_url, cita, fecha`. La fuente
  es el reporte del Ministerio: `fuente_url` se arma con la plantilla de URL de `config/pais.json`
  y el mes (por ejemplo `.../reporte_de_proyectos_-_octubre_2026.pdf`), la `cita` es la fila del
  registro tal como sale del PDF y la clase de fuente es "oficial". Lo escribe el comando
  `cruzar-nombres`, no Claude a mano.
- Cada mes `validar` vuelve a evaluar los cruces. Si uno ya no cumple (el registro cambió), no se
  borra ni se cambia ninguna fila de proveedor: sale en el PR como "cruce que ya no se sostiene" y
  la persona dueña decide.
- `cruces.csv` es independiente de `alias.csv`: nunca alimenta a `identidad.py`, así que no puede
  alterar la identidad de un proyecto entre meses. Solo `verificar_fila` lo usa.

### 3. Uso en las filas de proveedor
- `verificar_fila` acepta como nombre del proyecto el del mapa y los nombres comerciales de
  `datos/cruces.csv`. Todo lo demás de la confirmación queda igual: cita literal con proyecto y
  proveedor en la misma frase, cifras ±15 %, verbo, segundo verificador independiente.
- La cifra de la cita se compara contra el MWh del registro si el del mapa tiene error de unidad.

### 4. Resumen del PR
- Sección "Cruces nuevos (revisar)": nombre comercial, proyecto del mapa, anclas, fuerza, fuente.
- Sección "Capacidades distintas (mapa frente a registro)" (implementada, con
  `datos/capacidades_confirmadas.csv`): id, nombre, MWh del mapa, MWh del registro, razón, causa
  probable (unidad, distinto). Lo que la persona dueña confirma en el chat sale aparte ("el mapa es
  correcto" si coincide con el mapa). Sin cambios en el dashboard. Solo se revisan
  los proyectos cruzados con el registro; los que no están en él (por ejemplo los que están en
  calificación) no tienen con qué compararse y quedan fuera.

### 5. Flujo mensual
La persona dueña sube el CSV, el boletín y el reporte del Ministerio. `procesar` genera
`registro_ministerio.csv`. Claude, al investigar, llama `cruzar-nombres` con el nombre de la prensa
y escribe la fila de proveedor con la regla de siempre.

### 6. Correcciones de capacidad (MWh)
Hecho medido sobre el estado de diciembre 2026: de 1829 proyectos solo 332 tienen MW y MWh a la vez;
43 de ellos tienen una duración (MWh / MW) menor de 0,25 h (de 0,004 a 0,2 h), casi todos por un
error de factor 1000 (el mapa trae GWh donde debería haber MWh). Monte Águila (P0836) ya sale bien
(240 MW, 960 MWh); lo que aparece como "960.000.000" es la tabla original de ACERA, no el pipeline.
- Detección (código, sin red): duración = mwh / mw_alm. Es sospechosa si cae fuera de 0,25 a 16 h. La
  sospecha de unidad exige además que multiplicar por 1000 (o dividir) deje la duración entre 0,5 y
  12 h. Si no la deja (por ejemplo BESS Cochrane: 20 MW, 4 MWh), solo se avisa y no se corrige.
- Confirmación externa (obligatoria para corregir): una fuente que dé la capacidad del mismo
  proyecto, con cita literal. Prioridad: (1) el registro del Ministerio, si el proyecto cruza por
  nombre (fuerte) y el MWh del registro coincide con el MWh corregido ±15 %; (2) prensa o empresa
  con cita literal que nombre el proyecto y el MWh (misma verificación y mismo segundo verificador
  que las filas de proveedor). Sin fuente, el proyecto queda como "sospecha sin confirmar" en el PR.
- Archivo `datos/correcciones_mwh.csv`: `id_proyecto, mwh_mapa, mwh_corregido, factor, duracion_antes,
  duracion_despues, fuente_url, tipo_fuente, cita, fecha, fecha_fuente`. Lo escribe el comando
  `corregir-capacidad` (código determinista), que rechaza: factor distinto de 1000 o 1/1000 (salvo
  la extensión de abajo), duración final fuera de 0,5 a 12 h, cifra de la cita que no coincide con
  `mwh_corregido` ±15 %, y fuente que `verificar-datos` no pueda verificar. `validar` rechaza una
  `fuente_url` que no sea http(s) con host.
- Extensión, factor libre con confirmación de la persona dueña (por ejemplo 0,8): solo si el id está
  en `datos/capacidades_confirmadas.csv` con MWh dentro de 1 % del corregido, la fuente es el
  registro oficial con cruce fuerte, el MWh del registro está dentro de la tolerancia y la duración
  queda entre 0,5 y 12 h.
- Aplicación: `procesar` y `render` reemplazan el MWh del proyecto solo si el MWh actual del mapa es
  igual a `mwh_mapa` guardado. Si ACERA ya corrigió el mapa, la corrección sobra: no se aplica y
  sale en el PR como "no se aplica" ("el mapa cambió: ahora trae N MWh" o "ya corregido en el mapa").
  Así nunca se corrige dos veces.
- Efecto: los números del dashboard, el orden de `pendientes.json` y los totales usan el MWh
  corregido. El PR muestra "Capacidades corregidas (revisar)" con antes, después, fuente y cita, y
  "Sospechas sin confirmar".
- Búsqueda: primero el registro (gratis, sin búsquedas). Para el resto, Claude usa el mismo
  protocolo y tope de búsquedas que para proveedores. Prioridad por tamaño de error (MWh corregido
  mayor primero).

## Reglas que cambian
- Skill y spec: el nombre del proyecto en una cita puede ser un nombre comercial con cruce en
  `datos/cruces.csv`.
- Skill: el flujo para corregir capacidades (`corregir-capacidad`) y su tope de búsquedas.
- `entrada/ministerio/` pasa a ser entrada mensual de la persona dueña (README y `docs/PR-plantilla.md`).

## Lo que queda al constructor
Formato exacto de las columnas y del parser de tablas (probar con los reportes de octubre 2026 y de
meses anteriores), nombres de funciones y tests, qué palabras cuentan como distintivas del grupo,
el contenido inicial de `datos/grupos.csv`, redacción de las secciones del PR.

## Preguntas abiertas para la persona dueña
Ninguna. Cerrada el 2026-12-02: las capacidades con error de unidad se corrigen solas cuando una
fuente externa lo confirma, y la persona dueña las revisa en el PR.
