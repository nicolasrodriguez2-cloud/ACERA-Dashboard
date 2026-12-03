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
4. Si la ventana trae cifras MW/MWh, caen dentro de ±15 % de las del proyecto; si el proyecto es el único de ese titular en la región, la ventana basta sin cifras, como hoy.
5. La cita tiene como máximo 400 caracteres (mi decisión): un titular y su bajada, no un párrafo largo.

Una fila `deducido` cuya nota no se pueda bajar da «no verificable», igual que hoy.

### Dashboard (`plantilla/`)

- `metricas.js`: `identificado` ya cuenta todo lo que no sea `inferencia`; `deducido` entra solo. Se agrega una cifra aparte, «de los cuales deducidos», para que la cobertura no oculte cuánto es deducción.
- `app.js`: marca «≈» y leyenda «deducido del titular de una nota; cuenta en la cobertura». La nota de pie del panel de cobertura se corrige para no decir que todas las «≈» quedan fuera.
- Pruebas de plantilla y fixtures actualizadas.

### PR y resumen (`docs/resumen-pr.md`, generado)

Sección nueva «Deducidos del titular (revisar)»: id, proyecto, proveedor, URL, cita y ventana. La dueña puede rechazar uno con una línea en el PR; la fila se pasa a `sin_dato`.

### Skill (`.claude/skills/investigar-pendientes-bess/`)

- `SKILL.md` gana una línea que autoriza `deducido` solo bajo la regla estricta y remite a `referencias/deducido.md` (nuevo).
- Regla estricta para Claude: la nota nombra un solo proyecto con ese nombre; el proveedor y el verbo están en el titular o en la primera frase; el proyecto está en la bajada o el primer párrafo; sin nombres paraguas; sin titular+región como único vínculo; un proveedor por fila.
- El verificador independiente (subagente barato) recibe el titular y la apertura, no la URL, y responde `no` o `sí: <proveedor>, <rol>`; su respuesta manda.
- Nunca escribe `inferencia` ni toca `byd_interno.csv`; el tope de búsquedas y de copias sigue igual.

### Retoma de lo ya buscado

Al merge, Claude vuelve a pasar `fragmentos` por las URL ya halladas de los proyectos en `sin_dato` (no cuenta como búsqueda) para convertir los que ahora cumplan.

## Queda al constructor

Nombres de funciones, dónde vive N (ventana) en la configuración, textos exactos de las leyendas, y la forma de partir el trabajo en pruebas.
