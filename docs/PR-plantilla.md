# Plantillas del PR mensual y del Issue de alerta

El comando `procesar` escribe `docs/resumen-pr.md` con la estructura de la primera plantilla;
la Action lo usa como cuerpo del PR `datos/AAAA-MM`. Si `procesar` o `validar` fallan por un
problema en los datos, el CLI imprime el texto de la segunda plantilla (sin escribir nada en el
repo) y la Action lo publica como Issue con la etiqueta `alerta-dashboard`.

Entradas mensuales de la persona dueña: el CSV del mapa en `entrada/`, los boletines en
`entrada/boletines/` y el "Reporte de proyectos" del Ministerio (PDF, con el mes en español y el
año en el nombre) en `entrada/ministerio/`.

Los títulos de cada plantilla están definidos en `src/acera/resumen.py` (`TITULOS` y
`TITULOS_ALERTA`); una prueba exige que este documento los nombre todos.

## Plantilla del PR

Cada sección lleva entre paréntesis la cantidad de elementos y, si no hay ninguno, `_Ninguno._`.
Los ids son los definitivos (`estado/proyectos.csv`).

```markdown
# Resumen de la corrida AAAA-MM-DD

## Totales

- Proyectos: N
- Capacidad de almacenamiento: N MWh

## Proyectos nuevos (N)

- Pxxxx Nombre · Titular · Región · N MWh

## Proyectos retirados (N)

- Pxxxx Nombre

## Cambios de estado (N)

- Pxxxx Nombre: Estado anterior → Estado nuevo

## Posibles renombres por confirmar (N)

Mientras no se confirmen no se reinvestigan.

- Pxxxx Nombre viejo (retirado) → Pyyyy Nombre nuevo (nuevo)

## Proyectos reactivados (N)

- Pxxxx Nombre (estaba retirado y volvió a aparecer en el CSV)

## Filas de BYD sin asociar (N)

- fila N de byd_interno.csv: proyecto (titular), rol · `motivo` (explicación)

## Discrepancias entre fuentes (N)

- Pxxxx Nombre · campo: **ganó** «valor» (tipo, URL) frente a «otro valor» (tipo, URL)

## Proyectos grandes sin proveedor (N)

Los primeros 20 pendientes que llegan al umbral de MWh de config/pais.json, en el orden de
`pendientes.json` (primero En Operación, En Pruebas y En Construcción; luego Aprobado y En
Calificación; dentro de cada etapa de mayor a menor MWh).

- Pxxxx Nombre · Titular · Región · N MWh

## Capacidades corregidas (revisar) (N)

Solo aparece si hay correcciones de MWh (`datos/correcciones_mwh.csv`). El mapa no se toca: el
dashboard usa el MWh corregido y el resumen muestra antes, después, factor, fuente y cita.

- Pxxxx Nombre · antes N MWh (N h) → después N MWh (N h) · ×1000 · fuente: tipo, URL · cita: «…»
- Pxxxx Nombre · corrección de N MWh a N MWh: **no se aplica** (el mapa cambió: ahora trae N MWh, o
  ya corregido en el mapa); revisa si hay que borrarla de datos/correcciones_mwh.csv

## Sospechas sin confirmar (N)

Solo aparece si hay proyectos con duración (MWh / MW) fuera de lo plausible y sin corrección
registrada. Quedan a la espera de una fuente (`corregir-capacidad`).

- Pxxxx Nombre · N MWh · duración N h

## Cruces nuevos (revisar) (N)

Solo aparece si este mes `cruzar-nombres` unió un nombre comercial con un proyecto del mapa a
través del reporte del Ministerio (`datos/cruces.csv`). Un cruce débil coincide solo por región,
cifra y grupo; «estado distinto» marca que el mapa y el registro no están en la misma etapa.

- «Nombre comercial» → Pxxxx Nombre · anclas: … · fuerza: fuerte|debil · fuente: URL · registro: «…»

## Cruces que ya no se sostienen (N)

Solo aparece si un cruce guardado ya no cumple con el registro y el mapa de ahora. No se tocó
ninguna fila de proveedor: la persona dueña decide si lo quita de `datos/cruces.csv`.

- «Nombre comercial» → Pxxxx Nombre (cruzado el AAAA-MM-DD con «Nombre del registro» del registro
  de AAAA-MM): **ya no se sostiene**

## Capacidades distintas (mapa frente a registro) (N)

Solo aparece si el MWh del mapa difiere (más de `tolerancia`) del MWh del registro del Ministerio
para un proyecto que cruza con él, sin ser un error de unidad ×1000 (esos van en las correcciones y
las sospechas). El MWh del mapa es el ya corregido (un proyecto corregido sale cuando coincide con el
registro). No cambia el dashboard. El número del título cuenta solo lo que pide acción. Lo que la persona dueña confirmó en
`datos/capacidades_confirmadas.csv` sale aparte: «el mapa es correcto» (el confirmado coincide con
el mapa) o «falta corregir» (el confirmado difiere del mapa: `corregir-capacidad`).

- Pxxxx Nombre · mapa N MWh · registro N MWh · razón N (mapa/registro)
- Cruzados por dos filas del registro (no se comparan cifras): Pxxxx Nombre · mapa N MWh · dos filas
  del registro: «A» N MWh, «B» N MWh · sin comparar cifras
- Capacidades confirmadas por la persona dueña (el mapa es correcto): Pxxxx Nombre · registro N MWh ·
  confirmado N MWh
- Capacidad confirmada, falta corregir (usa `corregir-capacidad`): Pxxxx Nombre · mapa N MWh ·
  registro N MWh · confirmado N MWh

## Filas con cifras distintas a las del mapa (revisar) (N)

Solo aparece si `verificar-datos` dejó avisos en `datos/avisos_verificacion.csv`: una fila de
proveedor cuya cita nombra al proyecto (por su nombre, un alias o un nombre comercial con cruce) y al
proveedor, pero cuya fuente trae cifras de MW o MWh distintas de las del mapa (más de
`tolerancia_cifras`). No es un fallo: la fila se confirma y la persona dueña compara la fuente con el
mapa. Si el proyecto solo se identifica por la ventana de la cita o por titular y región, la
diferencia de cifras sigue bloqueando.

- Pxxxx Nombre · campo valor · fuente: URL · cifras de la fuente (N MWh, …) distintas de las del mapa (N MW, N MWh)

## Avisos de los datos (N)

- Estado desconocido «X» en N proyecto(s) del CSV (no está en `estados` de config/pais.json)
- datos/proveedores.csv: N fila(s) con id_proyecto `Pxxxx`, que no existe en el mapa

## Avisos del boletín (N)

- boletin.pdf: lo que no se pudo leer

## Fuentes archivadas (revisar a mano)

Solo aparece si alguna fila pública confirmada tiene su fuente en `datos/fuentes/` (hosts cuyo
`robots.txt` bloquea al descargador: el texto lo transcribió Claude y `verificar-datos` compara la
cita contra esa copia solo cuando la descarga falla por robots.txt). Es el control de la persona
dueña: abrir cada URL y comparar la cita a mano. Se listan todas las URL, sin "… y N más".

- URL · Pxxxx Nombre (campo), Pyyyy Nombre (campo)
- URL · Pxxxx Nombre (campo) · **copia alterada: no verificable** (motivo)

## Deducidos del titular (revisar) (N)

Solo aparece si hay filas públicas confirmadas con `tipo_fuente` `deducido`: el proveedor sale del
titular o la apertura de la nota, no de una frase que lo diga. Va justo antes de «Muestra para
auditar». La persona dueña abre cada URL; para rechazar una, lo dice en el PR y la fila pasa a
`sin_dato` (y el par se anota en `datos/rechazos.csv`).

- Pxxxx Nombre · campo proveedor · URL · «cita acortada»

## Candidatos por orden de la dueña (revisar) (N)

Solo aparece si hay filas públicas confirmadas con `tipo_fuente` `candidato`: filas que Claude
escribió únicamente porque la dueña lo ordenó en el chat para proyectos nombrados, con cita
literal y URL de una fuente que nombra al proveedor pero que las reglas mecánicas no confirman.
Cuentan en la cobertura (≈) y llevan `revisar_desde` a 90 días. Va justo antes de «Muestra para
auditar». La persona dueña abre cada URL; para rechazar una, lo dice en el PR.

- Pxxxx Nombre · campo proveedor · URL · «cita acortada»

## Muestra para auditar

10 filas públicas confirmadas elegidas al azar (semilla = la fecha de la corrida).

| Proyecto | Campo | Valor | Tipo de fuente | URL | Cita |
|---|---|---|---|---|---|

N pendientes por investigar
```

Notas:

- El texto completo no pasa de 60.000 caracteres (el cuerpo de un PR admite 65.536): si hace
  falta, las listas se acortan con "… y N más". Las URL y el texto de las celdas de la muestra
  van con `|` escapado.

- "Discrepancias entre fuentes": gana la fuente de mayor clase (interno, oficial, empresa,
  prensa). Un dato interno no tiene URL.
- "Muestra para auditar" nunca incluye datos internos.
- "Fuentes archivadas (revisar a mano)" no lleva número de elementos ni "_Ninguno._": si no hay
  copias, la sección no se imprime. Son las filas confirmadas cuya URL tiene una copia en
  `datos/fuentes/`; si la copia es inválida (cabecera, https, via, fecha, texto vacío o grande, o
  `sha256_texto` que no coincide) la fila sale con "copia alterada: no verificable", y `validar`
  falla además si hay una copia inválida o un mes con más copias que `tope_copias_mes`.
- "Capacidades corregidas (revisar)", "Sospechas sin confirmar", "Cruces nuevos (revisar)",
  "Cruces que ya no se sostienen", "Capacidades distintas (mapa frente a registro)" y "Filas con cifras
  distintas a las del mapa (revisar)" son condicionales como "Fuentes archivadas": no están en
  `TITULOS`, llevan número de elementos y, si no hay ninguno, no se imprimen. Van entre
  "Proyectos grandes sin proveedor" y "Avisos de los datos".
- "Deducidos del titular (revisar)" es condicional (no está en `TITULOS`, lleva número) y va justo
  antes de "Muestra para auditar".
- "Candidatos por orden de la dueña (revisar)" es condicional (no está en `TITULOS`, lleva número)
  y va justo antes de "Muestra para auditar".
- La última línea es siempre `N pendientes por investigar`; la Action la repite en un
  comentario del PR.

## Plantilla del Issue `alerta-dashboard`

Título del Issue: `alerta-dashboard` (si ya hay uno abierto con ese título, la Action lo
actualiza en vez de abrir otro). Etiqueta `alerta-dashboard`, si existe en el repo.

```markdown
# Alerta del dashboard: la corrida del AAAA-MM-DD no generó nada

El pipeline encontró errores en los datos de entrada y **no actualizó el dashboard** (HTML,
estado, pendientes ni resumen): el dashboard anterior sigue vigente. Lo único que pudo cambiar es
`datos/registro_ministerio.csv`, que se rehace desde el PDF de `entrada/ministerio/`.

## Errores

- Un error por línea (columnas faltantes, totales fuera de ±15 % del mes anterior, región
  desconocida, fila de proveedores inválida…)

## Qué hacer

1. Corrige el archivo que indica cada error (el CSV de `entrada/` o un CSV de `datos/`).
2. Súbelo de nuevo: la Action vuelve a correr sola.
3. Cuando la corrida termine bien, cierra este Issue.
```

## Nota para la Action

- En una rama `datos/AAAA-MM`, `procesar` debe recibir **`--base-diff` con el `estado/` de `main`**
  (la Action descarga `main` en `base/` y pasa `--base-diff base/estado`). Si se usara el
  `estado/` de la propia rama, el resumen compararía contra lo ya procesado y mostraría "sin
  cambios" aunque el PR siga abierto.
- `--base-ids` es el `estado/` de la rama si ya existe (así los ids no cambian entre corridas del
  mismo mes) y, si no, el de `main`.
- `render` (workflow `render`, tras cada push de Claude a la rama) acepta los mismos `--base-diff`
  y `--base-ids` y rehace también `pendientes.json` y `docs/resumen-pr.md`; la Action actualiza el
  cuerpo del PR y el comentario "N pendientes por investigar" con lo investigado. Sin `--base-diff`
  los motivos «nuevo» y «cambio_estado» no se pueden recalcular.
- La Action nunca escribe en `main`, nunca fusiona ni fuerza un push: si la rama `datos/AAAA-MM`
  ya existe (el CSV se subió dos veces el mismo mes) solo se le trae `entrada/` desde `main`, así
  que los commits de la investigación se conservan.
