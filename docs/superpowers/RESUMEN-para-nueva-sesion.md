# Resumen para continuar en una sesión nueva (2026-11-30)

Repo: `nicolasrodriguez2-cloud/ACERA-Dashboard` (privado). Rama de trabajo: `claude/dashboard-bess-chile-design`. Este repo parte de cero: no usa reglas, datos ni código de otros repos (decisión de Nicolás).

## Qué se quiere
Un dashboard HTML autocontenido del mercado BESS de Chile, para la jefatura de Nicolás (BYD) y como referencia cuando pregunten. Copia el modelo de una imagen que Nicolás mostró (Proyectos Renovables y BESS en Chile), sin los proveedores solares y eólicos. Se actualiza cada mes, gasta pocos tokens y es lo más automático posible.

## Qué se decidió (Nicolás)
- **Datos de proyectos:** CSV que Nicolás exporta a mano del mapa de ACERA y sube al repo (opción A). `mapa.acera.cl/robots.txt` dice `Disallow: /`, así que no se rastrea.
- **Enfoque 1:** una GitHub Action sin tokens valida, compara con el mes aprobado, genera `pendientes.json` y `dashboard.html`, y abre un PR. Claude investiga solo los pendientes. Nicolás aprueba; Claude nunca fusiona.
- **Panel BYD:** lo público como base y la lista interna de Nicolás encima, con etiqueta "interno".
- **Entrega:** archivo HTML (no link).
- **Investigación sin Firecrawl** (no hay presupuesto): A = búsqueda por proveedor/EPC con la búsqueda web de Claude Code, un script filtra el texto de los artículos y Claude solo confirma fragmentos. B (respaldo opcional) = Nicolás pega links en `entrada/links.txt`.
- **Piloto** con los 10 proyectos más grandes antes de la carga completa.
- Toda cifra con URL y clase (oficial / empresa / prensa / inferencia / interno). Sin fuente: "sin dato público", no se estima.

## Hechos del CSV (`Mapa de Proyectos ACERA.csv`, en la raíz de `main`)
- 1.829 filas, 17 columnas, `Titular` (propietario) sí viene. 405 proyectos con almacenamiento.
- En Operación + En Pruebas con almacenamiento = 5.802 MW y 19.176 MWh (la misma cifra de MW de la imagen).
- No hay clave única (`Url SEIA` vacía en 507 filas, repetida en 40) ni coordenadas (solo `Región`).
- Números con formatos mezclados (`19,06`, `560.00000`, `.00000`).
- BYD no aparece en el CSV.
- Peso en la matriz: boletín mensual de ACERA, "Tabla 1", fila BESS (agosto 562 GWh = 7,2 %).

## Criterio de acceso (de Claude, para proteger a Nicolás)
No evadir bloqueos (anti-bot, captcha, user-agent falso, proxies, navegador sigiloso) ni rastrear sitios cuyo `robots.txt` lo prohíbe. No se usan Scrapling stealth, Agent-Reach, Google News RSS ni Firecrawl.

## Estado
- Diseño completo escrito y revisado por un revisor independiente: `docs/superpowers/specs/2026-11-30-dashboard-bess-chile-design.md` (rama `claude/dashboard-bess-chile-design`). Las "[mi llamada]" son propuestas de Claude que Nicolás puede cambiar.
- **Falta:** que Nicolás apruebe el diseño. Luego, invocar `superpowers:writing-plans` y recién después construir. No se ha escrito código.
