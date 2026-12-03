# Dashboard BESS Chile — diseño

Fecha: 2026-11-30. Repo: `nicolasrodriguez2-cloud/ACERA-Dashboard` (privado). Dueño: Nicolás (BYD).

Convención: lo que dijo o decidió Nicolás va como decisión suya. Lo que propuso Claude va marcado **[mi llamada]** y Nicolás puede cambiarlo.

## 1. Intención y por qué

Nicolás necesita mostrar a su jefatura (BYD) el mercado BESS de Chile: quiénes son los jugadores, quiénes construyen (EPC/BoP), qué tamaño tiene el BESS, cuánto pesa en la matriz y cuál es la situación de BYD. También quiere tenerlo como referencia para cuando le pregunten. Se actualiza cada mes y debe gastar pocos tokens y ser lo más automático posible.

El modelo es un dashboard de otra persona (imagen de referencia: `Proyectos Renovables y BESS en Chile`, hecho con datos de ACERA). Se copia todo **menos** los proveedores solares y eólicos.

## 2. Qué se muestra

Un solo HTML autocontenido (sin red, abre offline), con:

1. Tarjetas: proyectos, MW generación, MW almacenamiento, MWh almacenamiento.
2. Filtros por estado (En Operación, En Pruebas, En Construcción, Aprobado, En Calificación). **[mi llamada]** Por defecto En Operación + En Pruebas, como en la imagen: con ese filtro el CSV da 5.802 MW de almacenamiento, la misma cifra de la imagen.
3. Participación por tecnología (dona, filtra al hacer clic).
4. Generadoras por capacidad (barras apiladas por tecnología).
5. Proveedores de baterías (dona, con **% de cobertura**: MW/MWh con proveedor identificado sobre el total).
6. Constructoras EPC/BoP (barras, con N° de proyectos con constructora identificada).
7. Mapa de Chile con los proyectos.
8. Tabla de proyectos: proyecto, estado, tecnología, MW, MW almac., MWh, titular, proveedor de baterías, EPC/BoP, región; con búsqueda.
9. **Panel BYD** (no al centro): % de MWh de baterías de BYD y sus proyectos.
10. Peso del BESS en la matriz: energía GWh del mes y % de la electricidad (boletín agosto 2026: 562 GWh = 7,2%).

## 3. Metas, no-metas y anti-metas

**Metas**
- Cifras de ACERA que cuadran con el CSV y con el boletín.
- Cada dato de proveedor/EPC con URL y tipo de fuente.
- Una corrida mensual con CSV sin cambios gasta 0 tokens.
- Nicolás revisa y aprueba en minutos; no edita código.

**No-metas**
- Proveedores solares y eólicos.
- Otros países (después; ver §9).
- Datos en tiempo real, hosting con link, Energía Abierta, tocar `.pptx`.

**Anti-metas** (fallo aunque "funcione")
- Mostrar un proveedor, EPC o cifra inventada o estimada.
- Rastrear `mapa.acera.cl` (su `robots.txt` dice `Disallow: /`).
- Que Claude fusione solo a `main`.
- Que los datos "interno" de BYD salgan en una versión que no los declara.
- Que el gasto de tokens crezca con los meses.

## 4. Restricciones

- **Entrada ACERA: opción A.** Nicolás exporta el CSV con el botón del mapa y lo sube al repo. No se consulta `mapa.acera.cl` por script. Tampoco SEIA (bloquea con un desafío de JavaScript).
- **[mi llamada] Acceso respetuoso:** no se evaden bloqueos (anti-bot, captcha, user-agent falso, proxies, navegador sigiloso) ni se rastrean sitios cuyo `robots.txt` lo prohíbe. Ante 401, 403 o 429 se para, sin reintentos. Es criterio de Claude para proteger a Nicolás; no viene de otro repo.
- El CSV **no trae coordenadas**: solo `Región`. El mapa ubica cada proyecto de forma referencial dentro de su región (tamaño = MW), como la imagen.
- Reglas de datos de Nicolás: toda cifra con URL; clases `oficial / empresa / prensa / inferencia` (+ `interno` para BYD); sin fuente verificable se deja vacío ("sin dato público"), no se estima.
- Archivos con nombre fijo; historial con fecha en `historial/`.
- Repo privado. Nicolás no tiene presupuesto para Firecrawl: no se usa (salvo la enmienda del 2026-12-01 al final de «Cómo se investiga»). Si algún día se agrega una clave de API, va como secreto de GitHub, nunca en el repo.
- Este repo parte de cero. Decisión de Nicolás: no hereda reglas, datos ni código de otros repos.
- Antes de cargar todo, piloto con los 10 proyectos más grandes con almacenamiento (decisión de Nicolás). **[mi llamada]** El piloto termina con una parada: Nicolás revisa las filas (valor, URL, clase de fuente) y da el OK; solo entonces se carga el resto. Referencia, no regla: que al menos 7 de los 10 tengan algún dato verificable.

## 5. Hechos del CSV (leído el 2026-11-30)

- 1.829 filas, UTF-8 con BOM. Columnas: Nombre, Estado, Titular, Fecha Estado, Tecnología, Segmento, Incluye Almacenamiento, Proyecto Relacionado, Sistema Eléctrico, Región, Clasificación, Potencia Neta [MW], Potencia Almacenamiento [MW], Capacidad Almacenamiento [MWh], Url SEIA, Socio ACERA, Url Socio ACERA.
- Números con formatos mezclados: `"19,06"` (coma decimal), `"560.00000"` (punto decimal), `".00000"`, vacío.
- `Titular` (propietario) sí viene, con variantes de nombre (`ENGIE Energía Chile S.A.` / `Engie Energía Chile S.A.`); 2 filas sin titular.
- **No hay clave única:** `Url SEIA` vacía en 507 filas y repetida en 40; `Nombre` repetido en 8; `Nombre+Titular` repetido en 5.
- Con almacenamiento (MW>0, MWh>0 o tecnología BESS): 405 proyectos; 24 con MW pero sin MWh.
- Umbral de investigación: ≥100 MWh = 185 proyectos y 94 % del MWh; ≥200 = 159 y 91 %; ≥500 = 82 y 68 %.
- Región con 16 nombres, algunos largos o con abreviatura (`Gral. Bdo O'higgins`).
- BYD no aparece en el CSV (es proveedor, no titular ni socio).
- El CSV no trae fecha de actualización de ACERA; el mapa mostraba "agosto 2026".

## 6. Enfoques considerados

| | Qué es | Contra |
|---|---|---|
| **1. Scripts + Claude solo en lo nuevo** (elegido) | GitHub Action sin tokens hace validar, comparar, generar HTML y la lista de pendientes. Claude investiga solo los pendientes y guarda cada dato con fuente. PR para aprobar. | Hay que disparar "investiga pendientes" a mano. |
| 2. Rutina mensual de Claude Code lo hace todo | Una sesión programada corre todo. | Corre aunque no haya cambios, gasta más, menos predecible. |
| 3. La Action investiga con la API de Anthropic | Más automático. | Requiere clave con facturación aparte; investigación sin revisión previa. Se puede agregar después sobre el 1. |

Nicolás eligió el 1.

## 7. Diseño elegido (enfoque 1)

### Flujo mensual

```
Nicolás sube el CSV ──► Action (0 tokens)
                          · valida columnas y totales (±15 % vs. mes aprobado)
                          · compara contra el último estado aprobado
                          · genera pendientes.json (proyectos nuevos, cambios
                            de estado, ≥ umbral sin proveedor, "sin dato"
                            con 90 días)
                          · genera dashboard.html con lo ya conocido
                          · abre PR con resumen de cambios
                                 │
              "investiga pendientes" ──► Claude
                          · lee solo pendientes.json
                          · busca por proveedor/EPC y confirma fragmentos
                          · escribe filas en datos/proveedores.csv
                                 │
                          Action rehace el HTML ──► Nicolás aprueba y fusiona
```

Si el CSV es idéntico al último aprobado, la Action termina sin hacer nada.

### Uso de GitHub

- **Disparador [mi llamada]:** push a `main` que cambie `entrada/Mapa de Proyectos ACERA.csv`. La Action nunca escribe en `main`: abre una rama `datos/AAAA-MM` y un PR con lo generado. Así Nicolás sube el CSV por la web de GitHub sin tocar ramas.
- **Comparación [mi llamada]:** contra `estado/` (snapshot del último mes aprobado), que solo se actualiza al fusionar el PR.
- Al fusionar: `dashboard.html` (nombre fijo) y `historial/AAAA-MM/` con CSV y HTML con fecha.
- **Cierre del ciclo de investigación [mi llamada]:** Claude trabaja y hace commit **en la misma rama `datos/AAAA-MM` del PR** (nunca en `main`). La Action corre también con `push` a `datos/**` y rehace `dashboard.html` solo si cambiaron sus entradas (se compara un hash de las entradas). Los commits que hace la propia Action con `GITHUB_TOKEN` no disparan otra corrida, así que no hay bucle. El disparador de `main` solo mira el CSV de `entrada/`; un push a `main` que no lo toque no hace nada. La Action deja un comentario en el PR: "N pendientes por investigar".
- Fallos (columnas cambiadas, totales fuera de rango) abren un Issue `alerta-dashboard`.
- Claude no fusiona PR. Setup que Nicolás debe activar una vez: Settings → Actions → permitir que las Actions creen PRs.

### Datos del repo (nombres [mi llamada])

```
entrada/Mapa de Proyectos ACERA.csv     lo sube Nicolás cada mes
datos/proveedores.csv                   id_proyecto, campo (bateria|epc|bop), valor,
                                        fuente_url, tipo_fuente, fecha, estado
                                        (confirmado|sin_dato), revisar_desde
datos/byd_interno.csv                   lista de Nicolás, tipo_fuente = interno
datos/alias.csv                         unifica titulares y proveedores
entrada/boletines/                      PDF mensual de ACERA (lo sube Nicolás)
datos/matriz_energia.csv                periodo, GWh BESS, % de la electricidad (lo escribe el script)
estado/                                 último snapshot aprobado
pendientes.json                         lo que Claude debe investigar (generado)
dashboard.html                          salida
historial/AAAA-MM/                      CSV y HTML de cada mes
```

### Cómo se investiga (decidido por Nicolás: A, con B de respaldo; sin Firecrawl)

- **A, automático:** el script mantiene una lista corta de ~20 proveedores/EPC (`datos/buscar.csv`). Claude busca por cada uno con la búsqueda web de Claude Code (sin créditos de terceros). El script baja el texto de cada artículo con HTTP normal (respetando `robots.txt`), lo cruza con los nombres de proyectos y titulares (cero tokens) y a Claude solo le pasa fragmentos de ~300 caracteres con coincidencias posibles. Claude confirma, y guarda el dato con URL y clase de fuente.
- **B, respaldo opcional:** Nicolás pega links que conozca en `entrada/links.txt` (una URL por línea) cuando quiera. Pasan por el mismo filtro y confirmación. Si no pega nada, todo sigue funcionando. El PR lista "proyectos grandes sin proveedor" para que sepa dónde un link ayudaría.
- Lo que no está en internet queda "sin dato público". No se estima.
- **[mi llamada] No se usan:** navegador sigiloso ni anti-bot (Scrapling StealthyFetcher y similares), Agent-Reach (accesos a redes sociales con cuentas del usuario) ni el feed RSS de Google Noticias (su `robots.txt` lo prohíbe).
- **Enmienda 2026-12-01 (decisión de Nicolás, opción 1): fuentes archivadas.** Hosts como energy-storage.news dan 403 en `robots.txt` al descargador respetuoso y `verificar-datos` marcaba sus filas «no verificable». Única excepción a «el texto solo con `fragmentos`», y solo cuando `robots.txt` bloquea la URL (prohíbe a nuestro agente o no se puede leer por HTTP 4xx; un 401/403/429 de la página, un error de red, un 404 o 5xx o un tipo no soportado NO la activan): Claude lee esa página con Firecrawl, solo en su sesión (nunca en el pipeline ni en la Action; `formats: ["markdown"]`, `onlyMainContent: true`, `proxy: "basic"`, nunca contenido de pago, parar ante 401/403/429 de Firecrawl) y guarda el texto principal sin editarlo en `datos/fuentes/<sha256(url)[:16]>.txt` con `archivar-fuente` (cabecera `url`, `via`, `fecha_descarga`, `sha256_texto`; máximo 200 KB; tope `tope_copias_mes` = 30 por mes en `config/pais.json`). `verificar-datos` usa la copia solo si la descarga en vivo falló por ese bloqueo de robots.txt y la copia es válida (https, via firecrawl, fecha ISO, texto no vacío de a lo más 200 KB, sha256 correcto), con la misma lógica de comparación que para el texto web; `validar` falla ante una copia inválida o un mes con más copias que `tope_copias_mes`, y `archivar-fuente` no acepta `--fecha`. Como la copia la transcribe Claude, el resumen del PR añade «Fuentes archivadas (revisar a mano)» con la URL y los proyectos de esas filas (y alerta si la copia es inválida). Sigue vigente el resto de «Acceso respetuoso»: sin stealth, sin paywalls, sin usar la copia si la página se puede descargar. La cláusula de Firecrawl de «Restricciones» queda así: sin clave de API en el repo, y solo este uso.
- Cuánto cubre A no se sabe; lo mide el piloto de 10 proyectos. Una API de búsqueda con capa gratuita (Brave, Tavily, Exa; planes sin verificar) se puede sumar después si la cobertura queda corta.

### Cómo se minimizan los tokens

- Claude nunca lee el CSV ni el HTML; los lee el script. Claude ve solo `pendientes.json` (id, nombre, titular, MWh, región).
- Lo confirmado no se vuelve a buscar. "Sin dato" se guarda con fecha y se reintenta a los 90 días **[mi llamada]**.
- Se busca por proveedor/EPC y no por proyecto (ver "Cómo se investiga"), y el texto de los artículos lo filtra un script antes de que Claude lea nada.
- Carga inicial en tandas de 10, de mayor a menor MWh, con subagentes baratos que devuelven filas compactas.
- La plantilla del dashboard se escribe una vez; Claude no edita el HTML a mano.
- Tope de búsquedas por corrida **[mi llamada]**: se fija en el plan, con lo que mida el piloto.

### Panel BYD (decisión de Nicolás: las dos fuentes)

- Base: lo público, con fuente y cobertura visibles.
- Encima: `datos/byd_interno.csv` confirma o corrige lo que falta, con etiqueta **"interno"** en el HTML.
- **[mi llamada]** El script puede generar una segunda versión sin datos "interno" por si el HTML sale de la jefatura inmediata. El repo es privado, así que el CSV interno ya vive ahí; lo que se controla es el HTML (`dashboard.html` con interno, `dashboard_sin_interno.html` sin él).
- **[mi llamada] Formato de `datos/byd_interno.csv`** (lo edita Nicolás, sin ids): `proyecto`, `titular` (opcional), `rol` (`proveedor_baterias` o `epc`), `MWh_BYD` (opcional), `estado`, `nota`. El script lo asocia al proyecto por nombre normalizado + titular y, si no hay una sola coincidencia, lo deja listado en el PR como "sin asociar" en vez de adivinar.
- **[mi llamada]** Si lo interno contradice una fuente pública (incluso oficial), en la versión con interno **gana lo interno**, con etiqueta, y el PR lista la discrepancia con ambas URL; la versión sin interno usa solo lo público.
- **[mi llamada]** El % de BYD se muestra con dos denominadores rotulados: sobre el MWh total del filtro (piso conservador) y sobre el MWh con proveedor identificado.

### Reglas de calidad

- **[mi llamada] Identidad del proyecto:** cada proyecto recibe un **id persistente** que se asigna una vez y se guarda en `estado/proyectos.csv` (no se recalcula cada mes). Cada mes las filas nuevas se emparejan con las del mes aprobado en cascada: (1) `Url SEIA` si es única en ambos meses; (2) Nombre y Titular normalizados con `alias.csv` + Región; (3) Nombre normalizado + Región + Tecnología. Una fila sin pareja es "nuevo"; un id sin pareja es "retirado" (se conserva, no se borra). Si desaparece uno y aparece otro con nombre parecido en la misma región, el PR lo propone como "posible renombre" para que Nicolás confirme; mientras tanto no se reinvestiga. `proveedores.csv` y `byd_interno.csv` se asocian por id.
- **[mi llamada] Cobertura:** se calcula en el navegador sobre lo que dejan pasar los filtros. Denominador = MWh (y MW) de los proyectos del filtro que tienen MWh; los proyectos con MW pero sin MWh se excluyen del MWh y se cuentan aparte ("N sin MWh"). "Sin dato" cuenta en el denominador y no en el numerador; las `inferencia` no entran en el numerador principal.
- **[mi llamada] Fechas:** la fecha de corrida es un parámetro inyectable (por defecto, el día de la corrida); `fecha` y `revisar_desde` se calculan con ella, para que las pruebas de los 90 días sean deterministas. En la carga inicial y el piloto se registra la fecha de ese día.
- **[mi llamada]** Si dos fuentes se contradicen, vale la de mayor clase (oficial > empresa > prensa) y el PR lo marca.
- **[mi llamada]** Una `inferencia` lleva las URL en que se apoya, se ve con marca propia y no cuenta en la cobertura principal.
- Proyectos con MW pero sin MWh se muestran "sin dato" y no se estiman.

## 8. Lo que decidió Nicolás

- Entrada por exportación manual del CSV (opción A); el dashboard se entrega como archivo HTML.
- Enfoque 1; panel BYD con lo público como base y su lista interna etiquetada "interno".
- Piloto con los 10 proyectos más grandes antes de la carga completa.
- Todo con URL, sin estimar, PR para su aprobación.

## 9. Después de Chile

Misma estructura de salida y entrada propia por país (fuentes oficiales: CAMMESA, XM/CREG, COES/OSINERGMIN, MIEM/URSEA/UTE/ADME). **[mi llamada]** No se escribe "Chile" a fuego en el script; el país vive en un archivo de configuración. No se construye nada multi-país ahora.

## 10. Lo que queda al constructor

- Plantilla y librería de gráficos (sin CDN, todo inline; peso razonable).
- Polígonos de regiones para el mapa (fuente abierta) y normalización de los 16 nombres de región.
- Esquema exacto de CSV/JSON y de la tabla de alias.
- Peso en la matriz: **ya se sabe de dónde sale.** En el boletín mensual de ACERA, "Tabla 1: Generación de energía eléctrica SEN <Mes-AA>", la fila `BESS` trae GWh y % (agosto: 562 GWh, 7,2 %; septiembre: 584, 7,9 %; octubre: 555, 7,3 %). **[mi llamada]** Nicolás sube el PDF del boletín a `entrada/boletines/` junto con el CSV; el script lee esa fila con `pdftotext` (texto del PDF con `pdftotext`) y escribe `datos/matriz_energia.csv`. El panel rotula el valor con el mes del propio boletín (el CSV de ACERA no trae fecha); si falta el PDF del mes, muestra el último valor con su mes.
- Tope de búsquedas por corrida y lista inicial de ~20 proveedores/EPC a buscar (se ajustan con el piloto).
- Protocolo de investigación en el `CLAUDE.md` del repo (qué buscar, qué fuentes valen, cómo clasificar).
- Pruebas: lectura del CSV, clave de proyecto, comparación mes a mes, cobertura, reconciliación con 5.802 MW.
