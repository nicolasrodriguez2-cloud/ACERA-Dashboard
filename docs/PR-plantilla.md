# Plantillas del PR mensual y del Issue de alerta

El comando `procesar` escribe `docs/resumen-pr.md` con la estructura de la primera plantilla;
la Action lo usa como cuerpo del PR `datos/AAAA-MM`. Si `procesar` o `validar` fallan por un
problema en los datos, el CLI imprime el texto de la segunda plantilla (sin escribir nada en el
repo) y la Action lo publica como Issue con la etiqueta `alerta-dashboard`.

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
- La última línea es siempre `N pendientes por investigar`; la Action la repite en un
  comentario del PR.

## Plantilla del Issue `alerta-dashboard`

Título del Issue: `alerta-dashboard` (si ya hay uno abierto con ese título, la Action lo
actualiza en vez de abrir otro). Etiqueta `alerta-dashboard`, si existe en el repo.

```markdown
# Alerta del dashboard: la corrida del AAAA-MM-DD no generó nada

El pipeline encontró errores en los datos de entrada y **no escribió ningún archivo**: el
dashboard anterior sigue vigente.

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
