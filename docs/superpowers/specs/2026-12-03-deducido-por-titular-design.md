# Clase `deducido`: proveedor deducido del titular de una nota

Fecha: 2026-12-03. Decidido con la persona dueña en la conversación; lo marcado «(mi decisión)» es de Claude y se puede corregir.

## Intención y por qué

La regla de confirmación exige proveedor, proyecto y verbo de suministro en una misma frase. La prensa suele separarlos: el titular dice «Transelec y Clou Electronics firman acuerdo…» y el nombre del proyecto aparece en la bajada o el primer párrafo. Resultado: muchas notas válidas terminan en `sin_dato` y la cobertura de proveedores de baterías queda lejos del ~95 % del dashboard de referencia (hoy 36 % de los MWh de la selección por defecto).

La persona dueña pidió ser más flexible con esos casos y eligió: la fila **se muestra con «≈», cuenta en la cobertura**, y el criterio es estricto.

## Metas

- Aceptar como evidencia una sola nota donde el proveedor y el verbo de compra o suministro están en el titular (o en la primera frase) y el proyecto se nombra en su apertura.
- Que esas filas cuenten en el % de cobertura de baterías y de EPC/BoP, pero siempre se vean marcadas («≈») y separadas en el PR para revisión.
- Que `verificar-datos` las compruebe con una regla propia, igual de mecánica que la de hoy.

## No metas

- No se combinan varias notas ni se «completa» un proveedor por cercanía: eso sigue siendo `inferencia`, que Claude no escribe.
- No cambia la regla de `confirmado` (cita literal en una frase), ni `byd_interno.csv`, ni los alias.
- No se estima ninguna cifra.

## Anti-metas (fracaso aunque «funcione»)

- Un titular que habla de una cartera o de varios proyectos y que el pipeline asigna a uno solo.
- Un dato `deducido` que figure como `confirmado` en cualquier vista, o que gane a una cita directa.
- Subir la cobertura a costa de datos que la dueña no puede revisar en el PR.

## Restricciones

- Pipeline Python solo con biblioteca estándar; el país vive en `config/pais.json`; sin «Chile» en `src/`.
- Claude no fusiona; la dueña revisa cada PR.
- Acceso respetuoso a las fuentes (`robots.txt`, 401/403/429 se paran); la nota se baja con `fragmentos`/`red.py`, o por la excepción de fuentes archivadas.
- `SKILL.md` ≤ 270 líneas y `referencias/cruces-y-capacidades.md` ≤ 125 líneas (lo comprueban las pruebas): el detalle va en un archivo de referencia nuevo.

## Enfoques considerados

- **A. Reusar `inferencia` y hacer que cuente.** Cambio mínimo, pero mezcla dos significados bajo «≈» y `verificar-datos` hoy ignora las inferencias: no habría control.
- **B. Clase nueva `deducido` (elegida).** Sube la cobertura con marca visible, con verificación propia y sección propia en el PR. Toca datos, verificador, plantilla, skill y pruebas.
- **C. Solo texto de skill (cita larga titular + párrafo).** Funciona hoy en notas contiguas, pero queda como `prensa` confirmada sin marca: es la opción que la dueña descartó.

## Diseño (enfoque B)

### Datos (`src/acera/datos.py`)

- Nuevo `tipo_fuente` válido: `deducido`. `RANGO` pasa a `oficial 4, empresa 3, prensa 2, deducido 1, inferencia 0` (mi decisión): una cita directa siempre gana a un deducido, y un deducido gana a una inferencia.
- Mismas 10 columnas de `proveedores.csv`. `fuente_url` es una sola URL. `cita` es el texto literal y contiguo de la nota donde están el proveedor y el verbo (titular y, si hace falta, el comienzo de la bajada).
- A diferencia de `inferencia`, un `deducido` sí entra en discrepancias con otras fuentes (aparece en el PR si contradice a una cita directa) y en la leyenda de fuentes (`fuentes.py`, `con_copia`).

### Verificación (`src/acera/verificar.py`)

Para una fila `deducido`, `verificar-datos` exige, además de que la nota se pueda bajar y la cita sea literal en ella:

1. La cita contiene el proveedor y un verbo o sustantivo de suministro/compra/contrato, y habla del rol del campo (vocabulario existente de `ROLES`).
2. El proyecto (nombre del mapa o alias `proyecto`) aparece en la **ventana de apertura**: el texto desde el inicio de la cita hasta N caracteres después (N = 700, mi decisión; el valor queda en `config/pais.json`).
3. Ni la cita ni la ventana nombran otro proyecto conocido (misma comprobación de «otro proyecto» que hoy) ni un nombre paraguas.
4. Si la ventana trae cifras MW/MWh, caen dentro de ±15 % de las del proyecto. Para `deducido` **no** vale el vínculo titular + región: el nombre del proyecto en la ventana es obligatorio.
5. La cita tiene como máximo 400 caracteres (mi decisión): un titular y su bajada, no un párrafo largo.

Una fila `deducido` cuya nota no se pueda bajar da «no verificable», igual que hoy.

### Dashboard (`plantilla/`)

- `metricas.js`: `identificado` ya cuenta todo lo que no sea `inferencia`; `deducido` entra solo. Se agrega una cifra aparte, «de los cuales deducidos», para que la cobertura no oculte cuánto es deducción.
- `app.js`: marca «≈» y leyenda «deducido del titular de una nota; cuenta en la cobertura». La nota de pie del panel de cobertura se corrige para no decir que todas las «≈» quedan fuera.
- Pruebas de plantilla y fixtures actualizadas.

### PR y resumen (`docs/resumen-pr.md`, generado)

Sección nueva «Deducidos del titular (revisar)»: por fila, id y nombre del proyecto, campo, proveedor, URL y la cita (acortada a una línea). La ventana no se imprime: la dueña abre la URL para ver la bajada. La dueña puede rechazar uno con una línea en el PR; la fila se pasa a `sin_dato` y el par se anota en `datos/rechazos.csv`.

### Skill (`.claude/skills/investigar-pendientes-bess/`)

- `SKILL.md` gana una línea que autoriza `deducido` solo bajo la regla estricta y remite a `referencias/deducido.md` (nuevo).
- Regla estricta para Claude: la nota nombra un solo proyecto con ese nombre; el proveedor y el verbo están en el titular o en la primera frase; el proyecto está en la bajada o el primer párrafo; sin nombres paraguas; sin titular+región como único vínculo; un proveedor por fila.
- El verificador independiente (subagente barato) recibe el titular y la apertura, no la URL, y responde `no` o `sí: <proveedor>, <rol>`; su respuesta manda.
- Nunca escribe `inferencia` ni toca `byd_interno.csv`; el tope de búsquedas y de copias sigue igual.

### Retoma de lo ya buscado

Al merge, Claude vuelve a pasar `fragmentos` por las URL ya halladas de los proyectos en `sin_dato` (no cuenta como búsqueda) para convertir los que ahora cumplan.

## Decisiones que cierran las preguntas del revisor (mis decisiones, la dueña puede cambiarlas)

1. **Cómo ve Claude la apertura.** `fragmentos` gana un modo `--apertura`: imprime el titular de la nota (`<title>`/`<h1>`, o la primera línea con `#` en una copia archivada) y los primeros 900 caracteres que le siguen. Es el único texto extra que Claude lee, y es corto. El verificador independiente recibe exactamente ese texto, nunca la URL.
2. **Posición mecánica.** `red.py` extrae el titular de la página. La cita debe empezar dentro del titular o a ≤ 300 caracteres después de él, y toda la ventana cae dentro de los primeros 2.500 caracteres del texto principal (si no se encuentra titular, la fila no es verificable). Así un `deducido` no puede ser una frase cualquiera del medio de la nota.
3. **Carteras y plurales.** `config/pais.json` gana `palabras_cartera` (cartera, portafolio, portfolio, proyectos, projects, plantas, parques, y números seguidos de «proyectos/projects»); si la cita o la ventana las traen, la fila falla. Además sigue valiendo la prohibición de nombres paraguas de la skill.
4. **Titular + región** queda apagado para `deducido` (ver punto 4 arriba).
5. **Clase de fuente.** `deducido` reemplaza la clase de la fuente en `tipo_fuente` (el esquema sigue en 10 columnas). Vale para prensa y para sitios de empresa, nunca para documentos oficiales (esos se confirman con su frase). La URL sigue visible en la tabla.
6. **Rechazos.** Archivo nuevo `datos/rechazos.csv` (`id_proyecto,fuente_url`). Si la dueña rechaza un `deducido` en el PR, Claude pasa la fila a `sin_dato` y anota el par aquí; `verificar-datos` falla cualquier `deducido` cuyo par esté en esa lista, y la skill no lo vuelve a proponer.
7. **Retoma de lo ya buscado.** No es parte del código de este plan. Después del merge Claude vuelve a pasar `fragmentos --apertura` por las URL que tenga a mano de las búsquedas de esta sesión (no cuenta como búsqueda). No se guardan URL de filas `sin_dato`.
8. **Alcance de la cobertura.** Un `deducido` cuenta en todo lo que hoy cuenta un dato identificado: cobertura, MWh por proveedor, participación de BYD y matrices, siempre con «≈», y el panel de cobertura muestra aparte cuánto es deducido.

## Ampliaciones aprobadas el 2026-12-03 (después del diseño original)

### Página propia del proveedor (clase `empresa`, verificación relajada)

Muchas fichas de proyecto de un fabricante (p. ej. la lista «ongoing project» de Sungrow) no nombran al proveedor en la frase porque la página entera es suya. Regla:

- `config/pais.json` gana `hosts_proveedor`: host (sin `www.`; se comparan el host y sus subdominios, no dominios parecidos) → proveedor canónico. Valores iniciales: `sungrowpower.com` → Sungrow, `fluenceenergy.com` → Fluence, `wartsila.com` → Wärtsilä, `tesla.com` → Tesla (el constructor puede agregar más con la misma forma).
- Una fila `confirmado`, `tipo_fuente` = `empresa`, campo `bateria`, cuyo `fuente_url` está en uno de esos hosts y cuyo `valor` es el proveedor de ese host, **no necesita nombrar al proveedor en la cita**. Sí debe: nombrar el proyecto (nombre del mapa o alias `proyecto`) en la cita, traer cifras MW/MWh dentro de ±15 % (obligatorias; TODA cifra de MW o MWh de la cita debe caer dentro, no basta con que una coincida), hablar de baterías y no solo de PCS/inversores (si habla de PCS/inversores/«power conversion», debe nombrar un producto de batería del proveedor del host: `productos_bateria`; «cells»/«celdas» sueltas no cuentan; los MW etiquetados como PCS se ignoran, los MWh no), no nombrar a otro proveedor de baterías (`proveedores_bateria`), hablar de baterías o del sistema (vocabulario de `ROLES`), tener ≥ 6 palabras y no nombrar otro proyecto conocido.
- Que la ubicación de la cita coincida con la región del mapa lo comprueba Claude (y lo revisa la dueña en el PR): si difiere, la fila es `sin_dato`. No se verifica mecánicamente (mi decisión: no hay lista de regiones en `src/`).
- No vale para `epc` ni para `bop`.

### Lectura de PDF

`red.py` acepta `application/pdf`: el texto sale de `pdftotext -layout` (subproceso, como ya hace `boletin.py`; si `pdftotext` no existe la descarga da el motivo «pdftotext no disponible» y la fila es «no verificable»). Tope de tamaño 10 MB para PDF (2 MB para HTML, como hoy). Un PDF no tiene titular, por lo que no sirve para filas `deducido`; sí para `confirmado` normal. Es la vía para informes del Coordinador, SEIA y otros documentos `oficial` con tablas de equipos.

## Queda al constructor

Nombres de funciones, dónde vive N (ventana) en la configuración, textos exactos de las leyendas, y la forma de partir el trabajo en pruebas.

Notas de la segunda ronda de arreglos: `titular_de_html` elige entre el `<h1>` y el segmento más largo de `<title>` (un `<h1>` de ≥ 4 palabras que no coincide con ningún segmento, con un segmento más largo, es el logo); «sistemas»/«systems» en `palabras_cartera` solo cuentan tras un número o cuantificador; si las cifras de la página del proveedor difieren del mapa, se busca el tamaño en la web oficial del titular.
