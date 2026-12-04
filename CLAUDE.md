# ACERA Dashboard (BESS Chile)

Dashboard mensual de almacenamiento con baterías (BESS) de Chile, a partir del "Mapa de Proyectos
ACERA" (CSV) y del boletín mensual. Un pipeline Python (solo biblioteca estándar) hace lo
mecánico; Claude solo investiga qué proveedor de baterías y qué EPC/BoP tiene cada proyecto grande.
La persona dueña del repo revisa cada PR y lo fusiona; Claude nunca.

Para ahorrar tokens: cargar siempre la skill `/caveman:caveman` y responder con ella (código y citas
literales no cambian); se apaga solo si la persona dueña dice "stop caveman" o "talk normal".

## Reglas que no se negocian

- Nunca fusionar ni hacer push a `main`, nunca `--force`. Se trabaja y se hace commit solo en la
  rama `datos/AAAA-MM` del PR.
- Acceso respetuoso: obedecer `robots.txt`, parar ante 401/403/429 sin reintentar, no saltarse
  paywalls ni bloqueos, sin User-Agent falso, proxies ni navegadores sigilosos. El texto de los
  artículos se baja solo con `fragmentos`, salvo la excepción de las fuentes archivadas. Lectura
  web y redes con herramienta extra: solo a orden de la dueña (`referencias/agent-reach.md`). Un post de red social que la dueña teclea (URL y frase) se registra solo como `candidato`, sin abrirlo (`referencias/candidato.md`).
- Excepción única, solo si `robots.txt` bloquea la URL (no un 401/403/429 de la página, ni un
  error de red, 404 o 5xx): Claude lee esa página solo con Firecrawl (`proxy: "basic"`, nunca
  stealth) y guarda el texto sin editarlo con `archivar-fuente` en `datos/fuentes/`. Nada de
  contenido de pago ("Premium"); si Firecrawl da 401/403/429, parar; máximo `tope_copias_mes`
  por mes. La copia es literal y la persona dueña la revisa en el PR.
- No estimar: toda cifra lleva URL, cita literal y clase de fuente (oficial, empresa, prensa,
  inferencia). Sin fuente verificable: `sin_dato` ("sin dato público") con `revisar_desde` a 90 días.
- Tokens: no leer el CSV del mapa ni los HTML generados. Claude ve `pendientes.json`,
  `datos/buscar.csv`, los fragmentos y, en las excepciones, el texto de la página bloqueada.
- Datos internos de BYD: solo en `datos/byd_interno.csv`, que edita la persona dueña; nunca se
  infieren. `dashboard.html` es interno; `dashboard_sin_interno.html` es el que se puede compartir.
- El país vive en `config/pais.json`; no escribir "Chile" en el código de `src/`.

## Comandos

```
PYTHONPATH=src python3 -m acera.cli validar|procesar|render [--raiz R] [--fecha AAAA-MM-DD]
PYTHONPATH=src python3 -m acera.cli fragmentos --urls ARCHIVO_O_- --pendientes pendientes.json
PYTHONPATH=src python3 -m acera.cli verificar-datos [--desde AAAA-MM-DD]
PYTHONPATH=src python3 -m acera.cli archivar-fuente --url URL --texto ARCHIVO_O_-
python3 -m pytest -q
```

`validar`, `procesar` y `render` los corre la GitHub Action; `fragmentos`, `verificar-datos` y
`archivar-fuente` son las herramientas de la investigación (solo dentro de las reglas de acceso de
arriba y de su excepción).

## Dónde está cada cosa

- `src/acera/`: pipeline y herramientas (`red.py` descarga respetuosa, `fragmentos.py`,
  `verificar.py`, `cli.py`); `tests/`: pytest; `plantilla/`: HTML del dashboard (`ejecutivo.js` cuentas del Resumen, `resumen.js` su dibujo).
- `entrada/`: CSV y boletines que sube la persona dueña; `entrada/links.txt`: links opcionales.
- `datos/`: `proveedores.csv` (lo que escribe Claude), `byd_interno.csv`, `alias.csv`, `grupos_titular.csv` (sociedades de una misma marca que suman como un grupo de generadoras; solo por nombre),
  `buscar.csv` (proveedores a buscar), `matriz_energia.csv`, `fuentes/` (copias de texto de fuentes
  bloqueadas, tope `tope_copias_mes`). `estado/`: último mes aprobado.
- `pendientes.json`: lo que hay que investigar (generado). `docs/superpowers/`: diseño y plan.

## Investigar

Ante "investiga pendientes" o `pendientes.json` con elementos, cargar primero la skill
`investigar-pendientes-bess` (`.claude/skills/investigar-pendientes-bess/SKILL.md`): trae el
protocolo completo (búsqueda, confirmación, filas, verificadores, tope de búsquedas).
