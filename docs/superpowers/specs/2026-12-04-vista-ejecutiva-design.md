# Vista ejecutiva del dashboard BESS Chile: diseño

Fecha: 2026-12-04. Estado: borrador para aprobación de la dueña.

## Intención y por qué

Quien lo lee es el gerente del área de energía de BYD a cargo del mercado chileno, con poco
tiempo. Tras dos minutos debe tener claro: (1) quiénes son los proveedores principales y dónde
está BYD, (2) qué generadoras son los actores clave, (3) cómo se ve el panorama de Chile hoy y
hacia adelante. Usa el dashboard para dos decisiones, dichas por la dueña: **a quién abordar**
(oportunidades) y **cómo va BYD frente a la competencia** (cuota). Hoy la página mide ~9.000 px, no
tiene titular ni conclusión, abre con cifras sueltas y mezcla calidad del dato con mercado.

## Metas

- Una vista **Resumen** que cabe en una pantalla de escritorio, abierta por defecto, con titular,
  oportunidades, cuota de proveedores (BYD destacado), panorama por estado y generadoras clave.
- Una vista **Detalle** que conserva todo lo actual (filtros por estado, tecnología, búsqueda,
  gráficos, mapa, tabla, conciliación) sin perder interactividad.
- El Resumen también es interactivo: el selector de estados (En Operación, En Pruebas, En
  Construcción, Aprobado, En Calificación) recalcula sus cifras; un clic en una barra o proveedor
  lleva al Detalle ya filtrado.
- Visualmente cuidado, en claro y oscuro, legible a 390 px.

## No metas / antimetas

- No estimar ni inferir: toda cifra nueva sale de datos ya verificados. Ninguna conclusión del
  titular puede afirmar algo que los datos no digan.
- No tendencias en el tiempo hasta que `historial/` tenga al menos dos meses (hoy solo uno): sin
  gráfico de evolución con un solo punto.
- No mezclar datos internos de BYD en `dashboard_sin_interno.html`.
- Antimeta: que "sin proveedor identificado" se lea como "proveedor abierto". Es el mayor riesgo
  de engaño del bloque de oportunidades.

## Restricciones

- Python stdlib para el pipeline; front en `plantilla/` (JS sin librerías, funciones puras en
  `metricas.js` con pruebas node, humo con playwright). Las dos versiones (con/sin interno) siguen
  saliendo del mismo render.
- "Chile" solo en `config/pais.json`, nunca en `src/`.
- Cada cifra del Resumen debe coincidir con la misma cifra del Detalle bajo el mismo filtro.

## Enfoques considerados

- **A. Reordenar la página actual.** Barato, pero sigue larga y el gerente scrollea.
- **B. Dos vistas, Resumen y Detalle.** Elegido por la dueña: una pantalla pensada para quien
  tiene poco tiempo y el detalle a un clic.
- **C. Resumen imprimible/PDF aparte.** Útil para reuniones, pero duplica formatos; se deja para
  después.

## Decisiones tomadas (las de la dueña)

- Enfoque B, con el Detalle interactivo como hoy y filtros por estado también en el Resumen.
- Oportunidades arriba y cuota de BYD en el Resumen.
- Aspecto visual atractivo es un objetivo explícito.

## Mis llamadas (la dueña puede corregirlas)

- **Oportunidad** = proyecto En Construcción, Aprobado o En Calificación con MWh informado y sin
  proveedor de baterías identificado (sin fila confirmada, ni candidato, ni deducido). Se agrupa
  por generadora con `grupo`. Se rotula «sin proveedor público identificado» y, en Aprobado y En
  Calificación, una nota: en esas etapas todavía no hay proveedor identificado en ningún proyecto
  (cobertura 0 %), por lo que la lista es la cartera a investigar y no prueba de que esté abierta.
- **Cuota** = MWh con proveedor identificado, por proveedor, en los estados seleccionados; BYD
  resaltado; muestra su % sobre lo identificado y la cobertura. Con interno cuenta lo interno,
  como hoy, y se rotula igual que hoy.
- **Titular del Resumen**: 3 a 4 frases generadas por reglas fijas a partir de las cifras
  (instalado, en camino, puesto de BYD y cobertura), sin adjetivos ni predicciones. Sin dato
  suficiente, la frase se omite.
- **Panorama**: barra apilada por estado (En Operación, En Pruebas, En Construcción, Aprobado,
  En Calificación) en MW de generación y MWh de almacenamiento, con el aviso de que el boletín
  mide solo lo instalado.
- **Generadoras clave**: top 5 por grupo, MW de generación y tecnología, más MWh de almacenamiento
  propio.
- La calidad del dato (cobertura, conciliación con el boletín, candidatos ≈) pasa al Detalle, en
  una sección "Cómo leer estas cifras".
- La vista activa va en el hash de la URL (`#resumen`, `#detalle`) para enlazar y para el botón
  atrás; abre en Resumen.
- El estado de filtros se comparte entre vistas.

## Qué queda para quien construya

Disposición exacta, tipografía, colores y animaciones; nombres de ids y clases; cómo se escribe
el generador de frases; cómo se maneja el teclado y el foco al cambiar de vista; las pruebas
(node para las funciones puras, humo para la navegación y el recálculo).
