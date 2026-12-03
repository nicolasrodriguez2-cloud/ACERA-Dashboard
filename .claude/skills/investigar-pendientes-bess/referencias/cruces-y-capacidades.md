# Cruces de nombres y correcciones de capacidad

Lo carga `SKILL.md` cuando una fuente nombra un proyecto con un nombre comercial ("Aurora",
"Observatorio") o cuando un MWh del mapa parece estar en otra unidad. Todo corre con las reglas de
acceso de la skill; estos dos comandos no usan red.

## Entrada mensual

La persona dueña sube el PDF "Reporte de proyectos" del Ministerio a `entrada/ministerio/`
(cualquier `*.pdf` cuyo nombre tenga el mes en español y el año de 4 dígitos, por ejemplo
`reporte_de_proyectos_-_octubre_2026.pdf`). `procesar` y `render` arman
`datos/registro_ministerio.csv`. Tú no descargas ese PDF ni lo lees: sin registro, `cruzar-nombres`
sale con error y la fila queda `sin_dato`.

## Cruzar un nombre comercial: `cruzar-nombres`

```
PYTHONPATH=src python3 -m acera.cli cruzar-nombres --nombre "Aurora" [--mwh N] [--region R]
```

- Úsalo SOLO con un nombre comercial que aparece en una fuente (prensa o empresa). Nunca con el
  nombre del mapa ni con el de `pendientes.json`: si pasa, guarda el cruce en `datos/cruces.csv`, y
  un nombre del mapa guardaría un cruce que nadie pidió. Tampoco con un nombre paraguas (abajo).
- `--mwh` y `--region` son los que da la fuente; la fila del registro debe coincidir con ellos.
- Imprime el cruce guardado o `no cruza: <motivo>` (salida 0 en ambos casos). Leerlo basta; no
  edites `cruces.csv`.
- Un cruce `debil` pasa y se usa igual que uno `fuerte`, pero la `cita` tiene que nombrar el
  proyecto con el nombre comercial guardado, y la persona dueña lo revisa en el PR ("Cruces nuevos
  (revisar)"). Solo la ruta de correcciones del Ministerio exige cruce `fuerte`.
- Si no cruza, la fila de proveedor queda `sin_dato`. No insistas con variantes del nombre ni
  busques otro cruce a mano.
- `fragmentos` ya busca cada proyecto pendiente por su nombre núcleo ("Gran Teno" para "BESS Gran
  Teno": `por` = `nucleo`) y por los nombres comerciales guardados (`por` = `comercial`); un
  núcleo de dos pendientes no se usa y el resumen lo dice, y "Arica" no coincide con "Arica II".
- Con un cruce guardado, `verificar-datos` acepta el nombre comercial como nombre del proyecto; el
  resto de la regla de confirmación no cambia (misma frase, verbo, ±15 %, segundo verificador),
  salvo las cifras: si la cita misma nombra el proyecto (nombre, alias o nombre comercial), una
  diferencia entre la fuente y el mapa es un aviso (`datos/avisos_verificacion.csv`, sección "Filas
  con cifras distintas a las del mapa (revisar)" del PR) y no un fallo; si el proyecto solo está en
  la ventana o se identifica por titular y región, sigue bloqueando.

## Nombres paraguas

Un nombre paraguas ("Oasis de Atacama") agrupa varias fases y no cruza con ninguna. Una fuente que
solo nombra el paraguas no confirma nada de ningún proyecto: no pases un nombre paraguas a
`cruzar-nombres` ni confirmes el proveedor de una fase con una fuente que solo nombra el paraguas.
Solo cuentan las fuentes que nombran la fase (Elena, Algarrobal, Gran Teno, Planchón, Tamango,
Monte Águila...).

## Corregir capacidad: `corregir-capacidad`

Un proyecto con MWh en otra unidad sale en el PR como "Sospechas sin confirmar". El código solo
corrige un factor ×1000 o ÷1000 y solo si la duración (MWh/MW) queda entre 0,5 y 12 h; fuera de eso
sigue siendo una sospecha y no se corrige. Nunca edites el CSV del mapa: las correcciones viven en
`datos/correcciones_mwh.csv` y las escribe este comando.

```
PYTHONPATH=src python3 -m acera.cli corregir-capacidad --id P0098 --mwh 3010 \
  --fuente-url URL --tipo-fuente oficial|empresa|prensa --cita "..." --fecha-fuente AAAA-MM-DD
```

Orden de búsqueda para cada sospecha:

1. Registro (gratis, sin búsquedas). Si el proyecto tiene un cruce `fuerte` y la fuente es el
   reporte del Ministerio, da solo `--id`, `--mwh` y `--fuente-url` del reporte: la cita es la línea
   del registro y no se descarga nada.
2. Prensa o empresa: una cita literal que nombre el proyecto y su MWh, con el mismo protocolo que
   una fila de proveedor: `fragmentos`, tope de búsquedas, `verificar-datos` y segundo verificador
   independiente (puede ser haiku). Prioridad: mayor MWh corregido primero.

El verificador independiente corre ANTES de `corregir-capacidad`: el comando guarda de inmediato la
fila en `datos/correcciones_mwh.csv`. Si el verificador la rechaza, no corras el comando.

`verificar-datos` también revisa las correcciones; si una falla, se corrige o se borra esa fila en
el mismo lugar. Sin fuente, no se escribe nada: la sospecha queda en el PR.

## Capacidad confirmada por la persona dueña

`datos/capacidades_confirmadas.csv` (columnas `id_proyecto,mw,mwh,confirmado_por,fecha,nota`) lo
escribes tú cuando la persona dueña confirma una capacidad en el chat; nunca por tu cuenta.
- Con una confirmación cuyo MWh coincide con el del registro oficial, `corregir-capacidad` acepta un
  factor distinto de 1000 (por ejemplo 0,8), siempre con el registro del Ministerio como fuente.
- Si la confirmación coincide con el mapa, no hay corrección y el PR lo lista como "el mapa es
  correcto".

## Alias de proyecto

Cuando una fuente nombra el proyecto distinto del mapa, puedes agregar una fila a `datos/alias.csv`
(`proyecto,VARIANTE,CANONICO`: la variante es el nombre de la fuente; el canónico, el nombre exacto
del proyecto en el mapa). Solo si se cumplen **todas**:

1. la fuente nombra al mismo titular que `pendientes.json` (o a su matriz o filial evidente);
2. sus MW/MWh, si los trae, caen dentro de ±15 % de los del proyecto;
3. la variante no es un nombre paraguas (una central, un parque o una fase distinta) ni puede
   confundirse con otro proyecto de **almacenamiento** del mapa: si dudas entre dos, no hay alias y
   el proyecto queda `sin_dato`. Si la variante coincide con un proyecto fotovoltaico o eólico del
   mapa (p. ej. «Granja Solar», «Huatacondo»), el alias es válido solo si lleva una marca de
   baterías («Granja Solar PV project» → «BESS Granja Solar») y la fuente da MW/MWh de baterías
   dentro de ±15 %; el titular debe coincidir o estar atado al proyecto por la fuente (registro
   del Ministerio, grupo o filial);
4. la variante aún no está en `alias.csv` (revísalo con `grep -i`).

El alias es solo para el nombre del proyecto: nunca edites `datos/byd_interno.csv` ni agregues
alias `titular` o `region`. Anótalo en el informe con la URL que lo respalda, para que la persona
dueña lo revise en el PR; un alias que ella rechace se borra y la fila que lo usó se corrige.
Después del alias, la fila se verifica igual que cualquier otra (`verificar-datos`).

## En el PR (revisa la persona dueña)

"Cruces nuevos (revisar)", "Cruces que ya no se sostienen", "Capacidades corregidas (revisar)",
"Sospechas sin confirmar" y "Capacidades distintas (mapa frente a registro)". Un cruce que ya no se sostiene no borra filas de proveedor: lo decide la
persona dueña. En el informe de cierre anota los cruces nuevos y las correcciones hechas.
