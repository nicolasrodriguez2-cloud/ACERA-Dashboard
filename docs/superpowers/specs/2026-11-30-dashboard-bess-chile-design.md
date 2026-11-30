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
- No evadir bloqueos: ante `robots.txt`, 401, 403, 429 o captcha se para, sin reintentos ni user-agent falso.
- El CSV **no trae coordenadas**: solo `Región`. El mapa ubica cada proyecto de forma referencial dentro de su región (tamaño = MW), como la imagen.
- Reglas de datos de Nicolás: toda cifra con URL; clases `oficial / empresa / prensa / inferencia` (+ `interno` para BYD); sin fuente verificable se deja vacío ("sin dato público"), no se estima.
- Archivos con nombre fijo; historial con fecha en `historial/`.
- Repo privado. Clave de Firecrawl solo como variable de entorno/secreto, nunca en el repo.
- Antes de cargar todo, piloto con los 10 proyectos más grandes con almacenamiento (decisión de Nicolás).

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
                          · busca prensa/empresa por titular
                          · escribe filas en datos/proveedores.csv
                                 │
                          Action rehace el HTML ──► Nicolás aprueba y fusiona
```

Si el CSV es idéntico al último aprobado, la Action termina sin hacer nada.

### Uso de GitHub

- **Disparador [mi llamada]:** push a `main` que cambie `entrada/Mapa de Proyectos ACERA.csv`. La Action nunca escribe en `main`: abre una rama `datos/AAAA-MM` y un PR con lo generado. Así Nicolás sube el CSV por la web de GitHub sin tocar ramas.
- **Comparación [mi llamada]:** contra `estado/` (snapshot del último mes aprobado), que solo se actualiza al fusionar el PR.
- Al fusionar: `dashboard.html` (nombre fijo) y `historial/AAAA-MM/` con CSV y HTML con fecha.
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
datos/matriz_energia.csv                periodo, GWh BESS, % de la electricidad
estado/                                 último snapshot aprobado
pendientes.json                         lo que Claude debe investigar (generado)
dashboard.html                          salida
historial/AAAA-MM/                      CSV y HTML de cada mes
```

### Cómo se minimizan los tokens

- Claude nunca lee el CSV ni el HTML; los lee el script. Claude ve solo `pendientes.json` (id, nombre, titular, MWh, región).
- Lo confirmado no se vuelve a buscar. "Sin dato" se guarda con fecha y se reintenta a los 90 días **[mi llamada]**.
- Búsquedas agrupadas por titular (una búsqueda puede cubrir varios proyectos). Firecrawl: preferir búsqueda (~2 créditos) y leer solo la URL elegida con extracción dirigida, no HTML completo.
- Carga inicial en tandas de 10, de mayor a menor MWh, con subagentes baratos que devuelven filas compactas.
- La plantilla del dashboard se escribe una vez; Claude no edita el HTML a mano.
- Tope de búsquedas por corrida **[mi llamada]**: el valor lo fija el presupuesto de créditos (ver §10).

### Panel BYD (decisión de Nicolás: las dos fuentes)

- Base: lo público, con fuente y cobertura visibles.
- Encima: `datos/byd_interno.csv` confirma o corrige lo que falta, con etiqueta **"interno"** en el HTML.
- **[mi llamada]** El script puede generar una segunda versión sin datos "interno" por si el archivo sale de la jefatura inmediata.
- **[mi llamada]** El % de BYD se muestra con dos denominadores rotulados: sobre el MWh total del filtro (piso conservador) y sobre el MWh con proveedor identificado.

### Reglas de calidad

- **[mi llamada]** Clave de proyecto = hash de (Nombre, Titular, Región, Tecnología) + desempate por orden dentro del grupo; `Url SEIA` no sirve de clave.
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
- Cómo leer los boletines mensuales de ACERA para el peso en la matriz (hoy el repo `BESS-Chile-Report` extrae capacidad de la Tabla 6, no los GWh). **[mi llamada]** Empezar con `datos/matriz_energia.csv` llenado a mano, y automatizar la lectura después.
- Presupuesto de créditos Firecrawl por corrida y tope de búsquedas (pendiente de Nicolás).
- Protocolo de investigación en el `CLAUDE.md` del repo (qué buscar, qué fuentes valen, cómo clasificar).
- Pruebas: lectura del CSV, clave de proyecto, comparación mes a mes, cobertura, reconciliación con 5.802 MW.
