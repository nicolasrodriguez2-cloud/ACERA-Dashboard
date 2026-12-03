# Deducido del titular, página propia del proveedor y PDF

Lo carga `SKILL.md` cuando la prensa pone al proveedor en el titular y el proyecto en la bajada,
cuando la fuente es la ficha de un fabricante, o cuando la fuente es un PDF. Todo corre con las
reglas de acceso de la skill; nada de esto amplía el tope de búsquedas ni de copias.

## `deducido`: la regla estricta

`deducido` es la única clase nueva que puedes escribir en `tipo_fuente` (nunca `inferencia` ni
`interno`). Reemplaza a `prensa` o `empresa` en esa columna; la URL sigue visible en la tabla del
dashboard, que lo muestra con «≈». Se escribe solo si se cumple **todo** esto:

1. Pasaste la URL por `fragmentos --apertura`: imprime `[{url, titular, apertura}]` (titular de
   la nota y ~900 caracteres que le siguen). Es el único texto extra que lees. Si no hay titular
   (PDF, página sin `<title>` ni `<h1>`), no hay `deducido`. Una copia archivada sirve si su
   primera línea `# ` es el titular; sin ese encabezado, no.
2. El proveedor y el verbo de suministro están en el titular o primera frase («Transelec y Clou
   Electronics firman acuerdo para suministrar…»), y el proyecto está en la bajada o el primer
   párrafo de la apertura.
3. La nota nombra un solo proyecto con ese nombre: nada de carteras, plurales ni nombres paraguas.
   Los titulares que hablan de una cartera, un portafolio o «N proyectos» no sirven (la lista
   exacta es `palabras_cartera` de `config/pais.json`; si la cita o su ventana traen una, la fila
   falla). Titular y región nunca son el único vínculo con el proyecto. Un proveedor por fila.
4. Es prensa o sitio de empresa: nunca para documentos oficiales (esos se confirman con su frase).
5. Segundo verificador independiente (subagente barato): recibe solo el titular y la apertura
   (los que imprimió `--apertura`), nunca la URL, ni la cita, ni tu razonamiento, más los datos
   del proyecto. Pregunta: «¿El titular, con su bajada, dice que <proveedor> es <rol del campo>
   de <proyecto>?». Responde `no` o `sí: <proveedor>, <rol>`; su respuesta manda. Si dice `no`, otro
   proveedor u otro rol distinto del `campo`, la fila es `sin_dato`.

La fila: `tipo_fuente` = `deducido`, una sola URL, `cita` = el titular tal cual (≥ 6 palabras,
literal, ≤ 400 caracteres), `estado` = `confirmado`, `valor` = proveedor canónico. `verificar-datos` exige que la cita
empiece dentro del titular (o a ≤ 300 caracteres de él), que la ventana (700 caracteres) caiga en
los primeros 2.500 caracteres, y que no haya palabras de cartera. Si falla, la fila se arregla o pasa a `sin_dato`.

Combinar dos notas (proveedor en una, proyecto en otra) o heredar el proveedor de otro proyecto del
mismo titular no es `deducido`: es `sin_dato`.

## Rechazos de la persona dueña

En el PR, el resumen trae la sección «Deducidos del titular (revisar)» con cada fila `deducido`,
su cita y su URL. Si la dueña rechaza una (te lo dice en el PR o en el chat):

1. Pasa esa fila a `sin_dato` (misma edición en el lugar del «Orden de trabajo por fila»).
2. Agrega el par a `datos/rechazos.csv` (`id_proyecto,fuente_url`). `verificar-datos` falla
   cualquier `deducido` cuyo par esté ahí, y tú no vuelves a proponerlo.

## Página propia del proveedor

Muchas fichas de proyecto de un fabricante no nombran al proveedor en la frase porque la página
entera es suya. `hosts_proveedor` de `config/pais.json` mapea host (sin `www.`; vale el host y sus
subdominios) a proveedor
(hoy: Sungrow, Fluence, Wärtsilä, Tesla). Una fila `confirmado`, `tipo_fuente` = `empresa`, campo
`bateria`, con `fuente_url` en uno de esos hosts y `valor` = el proveedor de ese host:

- **No** necesita nombrar al proveedor en la `cita`.
- Sí debe nombrar el proyecto (nombre del mapa o alias `proyecto`), traer cifras de MW/MWh dentro
  de ±15 % (obligatorias; si UNA cifra de MW o MWh de la cita se aleja, la fila falla), hablar de
  baterías o del sistema, tener ≥ 6 palabras y no nombrar otro proyecto conocido ni a otro
  proveedor de baterías (`proveedores_bateria` de `config/pais.json`). Los MW etiquetados como
  PCS / inversor («PCS capacity of 201 MW») se ignoran al comparar cifras; los MWh deben coincidir.
  «cells»/«celdas» sueltas ya no cuentan como batería. Si la cita habla de PCS / inversores /
  «power conversion», solo sirve si además nombra un producto de batería del proveedor del host
  (`productos_bateria`: Sungrow PowerTitan/PowerStack, Fluence Gridstack/Smartstack, Tesla
  Megapack, Wärtsilä Quantum); si no, la fila falla.
- Si las cifras de la página del proveedor difieren de las del mapa, busca el tamaño en la web
  oficial del titular (generador) con `fragmentos`, respetando robots y 401/403/429. Si confirma
  la cifra del mapa, el error de cifras de la página no obliga a `sin_dato`; un MWh que difiera
  más de ±15 % sigue fallando.
- Tú compruebas que la ubicación de la cita coincide con la región del mapa (`pendientes.json`):
  si difiere, o la cita no trae ubicación, la fila es `sin_dato`. La dueña lo revisa en el PR; el
  código no lo comprueba.
- Nunca para `epc` ni `bop`.
- Segundo verificador: no le preguntes quién suministra (la cita no lo dice y no ve la URL). Dale
  la cita y los datos del proyecto, y pregunta exactamente: «¿El texto describe las baterías
  (no el PCS ni los inversores) de <proyecto>, de ~X MW / Y MWh?». Responde `no` si el texto solo
  habla de PCS / inversores, o `sí`; el proveedor sale del host.
  Su `no` manda: `sin_dato`. La región la compruebas tú, como arriba.

## PDF

`fragmentos` y `verificar-datos` leen `application/pdf` con `pdftotext -layout`, hasta 10 MB
(2 MB para HTML). Sirve para informes del Coordinador, SEIA y otros documentos `oficial` con
tablas de equipos: la regla de confirmación y su cita literal valen igual. Si `pdftotext` no está,
el motivo es «pdftotext no disponible» y la fila es «no verificable»: `sin_dato`. Un PDF no tiene
titular, así que nunca sirve para `deducido`. Un PDF que `robots.txt` bloquea sigue la misma
regla que cualquier página (única excepción de «Fuentes archivadas»).

## Retoma después del merge

Con las URL de la sesión a mano, vuelve a pasarlas por `fragmentos --apertura` para convertir los
`sin_dato` que ahora cumplan la regla. No cuenta como búsqueda y no se guardan URL de filas
`sin_dato`.
