# ACERA Dashboard (BESS Chile)

Dashboard mensual de almacenamiento con baterías (BESS) de Chile, a partir del "Mapa de Proyectos
ACERA" (CSV) y del boletín mensual. Un pipeline Python (solo biblioteca estándar) hace lo
mecánico; Claude solo investiga qué proveedor de baterías y qué EPC/BoP tiene cada proyecto grande.
La persona dueña del repo revisa cada PR y lo fusiona; Claude nunca.

## Reglas que no se negocian

- Nunca fusionar ni hacer push a `main`, nunca `--force`. Se trabaja y se hace commit solo en la
  rama `datos/AAAA-MM` del PR.
- Acceso respetuoso: obedecer `robots.txt`, parar ante 401/403/429 sin reintentar, no saltarse
  paywalls ni bloqueos, sin User-Agent falso, proxies ni navegadores sigilosos. El texto de los
  artículos se baja solo con `fragmentos`. Excepción única: si `fragmentos` o `verificar-datos`
  fallan por `robots.txt` o 401/403/429, Claude puede guardar el texto principal como copia en
  `datos/fuentes/` con `archivar-fuente` (protocolo en la skill); la persona dueña la revisa en el PR.
- No estimar: toda cifra lleva URL, cita literal y clase de fuente (oficial, empresa, prensa,
  inferencia). Sin fuente verificable: `sin_dato` ("sin dato público") con `revisar_desde` a 90 días.
- Tokens: no leer el CSV del mapa ni los HTML generados. Claude ve `pendientes.json`,
  `datos/buscar.csv` y los fragmentos que imprime `fragmentos`.
- Datos internos de BYD: solo en `datos/byd_interno.csv`, que edita la persona dueña; nunca se
  infieren. `dashboard.html` es interno; `dashboard_sin_interno.html` es el que se puede compartir.
- El país vive en `config/pais.json`; no escribir "Chile" en el código de `src/`.

## Comandos

```
PYTHONPATH=src python3 -m acera.cli validar|procesar|render [--raiz R] [--fecha AAAA-MM-DD]
PYTHONPATH=src python3 -m acera.cli fragmentos --urls ARCHIVO_O_- --pendientes pendientes.json
PYTHONPATH=src python3 -m acera.cli verificar-datos [--desde AAAA-MM-DD]
PYTHONPATH=src python3 -m acera.cli archivar-fuente --url URL --texto ARCHIVO_O_- [--fecha AAAA-MM-DD]
python3 -m pytest -q
```

`validar`, `procesar` y `render` los corre la GitHub Action; `fragmentos`, `verificar-datos` y
`archivar-fuente` son las herramientas de la investigación (solo dentro de las reglas de acceso de
arriba y de su excepción).

## Dónde está cada cosa

- `src/acera/`: pipeline y herramientas (`red.py` descarga respetuosa, `fragmentos.py`,
  `verificar.py`, `cli.py`); `tests/`: pytest; `plantilla/`: HTML del dashboard.
- `entrada/`: CSV y boletines que sube la persona dueña; `entrada/links.txt`: links opcionales.
- `datos/`: `proveedores.csv` (lo que escribe Claude), `byd_interno.csv`, `alias.csv`,
  `buscar.csv` (proveedores a buscar), `matriz_energia.csv`, `fuentes/` (copias de texto de fuentes
  bloqueadas, tope `tope_copias_mes`). `estado/`: último mes aprobado.
- `pendientes.json`: lo que hay que investigar (generado). `docs/superpowers/`: diseño y plan.

## Investigar

Ante "investiga pendientes" o `pendientes.json` con elementos, cargar primero la skill
`investigar-pendientes-bess` (`.claude/skills/investigar-pendientes-bess/SKILL.md`): trae el
protocolo completo (búsqueda, confirmación, filas, verificadores, tope de búsquedas).
