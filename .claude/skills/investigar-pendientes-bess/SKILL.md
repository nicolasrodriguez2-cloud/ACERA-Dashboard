---
name: investigar-pendientes-bess
description: Use when pendientes.json lists BESS projects to research, when the user says "investiga pendientes", or when asked who supplies the batteries or who is the EPC/BoP contractor of a storage project and the answer must be saved in datos/proveedores.csv.
---

# Investigar pendientes BESS

## Principio

Un dato falso en el dashboard es peor que "sin dato público". Cada fila confirmada lleva una frase
literal de una fuente que se pudo descargar y que dice, del mismo proyecto, quién suministra o
construye. Si falta cualquier eslabón, la fila es `sin_dato`. Violar la letra de estas reglas es
violar su espíritu.

## Antes de empezar

1. `git branch --show-current` debe dar `datos/AAAA-MM`. Si es `main` u otra, detente y avisa:
   nunca se trabaja ahí. Nunca fusionar, nunca `push` a `main`, nunca `--force`.
2. Lee solo `pendientes.json` (id, nombre, titular, mwh, region, motivo; ya viene de mayor a menor
   MWh) y `datos/buscar.csv` (proveedores/EPC a buscar). El tope de búsquedas por corrida es
   `tope_busquedas` de `config/pais.json`; la fecha de hoy sale de `date +%F`.
3. No leas el CSV del mapa, `estado/`, `datos/proveedores.csv` entero ni ningún HTML: gastan
   tokens y no aportan. Para un alias comercial de un proyecto usa `grep -i` sobre
   `datos/alias.csv` (filas `proyecto`). Si no hay pendientes, termina diciéndolo.

## Cómo se busca

Dos direcciones, con la búsqueda web integrada en modo estándar (el extendido solo para un
proyecto de ≥ 500 MWh que quedó sin ningún resultado):

- **Por proveedor o EPC:** una consulta por cada término de `buscar.csv`, p. ej. `BYD Chile
  almacenamiento baterías proyecto`. Un resultado sirve para varios pendientes a la vez.
- **Por proyecto + titular**, solo para pendientes de ≥ 500 MWh: nombre del proyecto (y su alias
  `proyecto` si existe) junto al titular y `baterías` o `EPC`.

Cada consulta cuenta contra el tope. Llegado al tope, para: lo que falta queda `sin_dato`.

Preferencia de fuentes y clase que se anota en `tipo_fuente`:

| Fuente | `tipo_fuente` |
|---|---|
| Hechos esenciales de la CMF; documentos de la autoridad (SEIA, Coordinador, CNE, Ministerio de Energía) | `oficial` |
| Memoria o presentación a inversionistas del titular; comunicado o sitio del titular, del proveedor o del EPC | `empresa` |
| Prensa del sector o general | `prensa` |
| Dos fuentes que juntas implican el dato sin afirmarlo (todas las URL, separadas por espacio) | `inferencia` |

`interno` no existe aquí: los datos internos de BYD los escribe solo la persona dueña en
`datos/byd_interno.csv`; nunca se infieren, copian ni completan. Entre fuentes iguales gana la
de mayor clase. Prefiere `sin_dato` a una `inferencia`.

## Leer un artículo: solo con `fragmentos`

El texto de un artículo se baja únicamente con el script (respeta `robots.txt`, para en
401/403/429, no reintenta). Lo único que lees son sus fragmentos de ~300 caracteres:

```bash
printf '%s\n' URL1 URL2 | PYTHONPATH=src python3 -m acera.cli fragmentos --urls - --pendientes pendientes.json
PYTHONPATH=src python3 -m acera.cli fragmentos --urls entrada/links.txt --pendientes pendientes.json
```

Devuelve `[{url, id, por, fragmento}]` (`por` = nombre, alias o titular; hasta 5 por proyecto y
URL). `entrada/links.txt` son los links que pegó la persona dueña (puede estar vacío). El resumen
final en stderr lista los hosts omitidos (robots, bloqueo, PDF): esas URL no se pueden usar, y no
se buscan otras vías para leerlas. Un fragmento con `por: titular` es señal débil.

## Regla de confirmación

Un fragmento confirma una fila solo si contiene a la vez:

1. el proyecto (nombre o alias `proyecto`), o su titular **junto a** su ubicación (región o comuna);
2. el proveedor o EPC;
3. un verbo que los relaciona: suministrará/suministra, proveerá, entregará, contrató a,
   adjudicó a, firmó con, será el EPC, construirá. Mencionarlos cerca no basta;
4. cifras de MW/MWh, si las trae, dentro de ±15 % de las del proyecto (`mwh` de
   `pendientes.json`). Si no coinciden, es otro proyecto: no confirma.

Si el fragmento no alcanza, no pidas más texto del artículo ni lo leas por otra vía: la fila es
`sin_dato` (o espera otra fuente).

## Escribir las filas

Una fila por `(id_proyecto, campo)`, con `campo` = `bateria`, `epc` o `bop`. Columnas de
`datos/proveedores.csv`: `id_proyecto,campo,valor,fuente_url,tipo_fuente,fecha,estado,revisar_desde,cita,fecha_fuente`.

- **confirmado:** `valor` = proveedor con su nombre canónico; `fuente_url` = la URL del
  fragmento; `tipo_fuente` según la tabla; `fecha` = hoy; `revisar_desde` vacío; `cita` = la
  **frase literal** copiada del fragmento (sin parafrasear, sin puntos suspensivos);
  `fecha_fuente` = fecha de publicación de la fuente (vacía si no se sabe).
- **sin_dato:** `valor`, `fuente_url`, `tipo_fuente`, `cita` y `fecha_fuente` vacíos; `fecha` = hoy;
  `revisar_desde` = hoy + `dias_revision` (90) días, **nunca vacío**.

Añade sin leer el archivo (el CSV queda con su cabecera, y `csv` pone las comillas):

```python
import csv
FILAS = [  # id, campo, valor, url, clase, fecha, estado, revisar_desde, cita, fecha_fuente
    ("P0001", "bateria", "BYD", "https://…", "prensa", "2026-12-01", "confirmado", "",
     "BYD suministrará las baterías del proyecto …", "2026-11-20"),
]
with open("datos/proveedores.csv", "a", encoding="utf-8", newline="") as f:
    csv.writer(f).writerows(FILAS)
```

## Verificar antes de dar algo por bueno

1. `PYTHONPATH=src python3 -m acera.cli verificar-datos --desde HOY`. Cada línea es un fallo
   (cita ausente, proyecto o proveedor no mencionado, cifras incoherentes) o "no verificable"
   (la fuente no se pudo bajar). Corrige la fila o conviértela en `sin_dato`; no la dejes.
2. **Segundo verificador independiente.** Un subagente barato, distinto del que buscó, recibe
   solo la `cita` y los datos del proyecto (nombre, alias, titular, región, MWh; el MW solo
   si lo conoces), nunca la
   URL ni el razonamiento del primero, y responde `no` o `sí: <proveedor>, <rol>` a: "¿La frase
   afirma que un proveedor suministra las baterías o es el EPC de ESTE proyecto?". Si responde
   `no`, o nombra a otro, la fila pasa a `sin_dato`. Su respuesta manda sobre la tuya.

## Tandas y subagentes

Trabaja en tandas de 10 pendientes, de mayor a menor MWh, con subagentes baratos. A cada uno
dale: sus 10 proyectos (id, nombre, alias, titular, región, MWh), la lista de
`buscar.csv`, el presupuesto de búsquedas que le queda, la regla de confirmación y la sección
"Acceso respetuoso". Devuelve solo filas compactas, un objeto JSON por proyecto y campo:
`{"id","campo","valor","url","clase","cita","fecha_fuente"}` o `{"id","campo","sin_dato":"motivo"}`.
Tú eres quien escribe `proveedores.csv`, tras los dos verificadores.

## Acceso respetuoso

- Obedece `robots.txt`. Ante 401, 403 o 429 se para: sin reintento, sin otra ruta al mismo
  contenido, sin pedir más a ese host. Un artículo con paywall, login o bloqueo es `sin_dato`.
- El texto de artículos solo por `fragmentos`. La búsqueda web integrada se usa para encontrar
  URL, y su resumen no es una fuente.
- Prohibido (ni como "prueba" ni "solo esta vez"): ver la siguiente sección.

## Prohibido

- Navegadores sigilosos, herramientas anti-bot o de evasión: Scrapling, StealthyFetcher.
- Agent-Reach y cualquier acceso a redes sociales con cuentas del usuario.
- El feed RSS de Google News (su `robots.txt` lo prohíbe).
- Firecrawl y cualquier servicio de scraping de pago o con créditos.
- User-Agent falso o inventado, proxies, cabeceras de otro navegador, cookies o sesiones.
- Saltarse un paywall, un captcha o un bloqueo (cachés, archivos web, copias en otro sitio).
- Estimar, interpolar o "completar" un proveedor; escribir en `datos/byd_interno.csv`.
- Fusionar un PR, escribir en `main`, `git push --force`, tocar `.github/workflows/`.

## Red flags: si piensas esto, para

| Pensamiento | Realidad |
|---|---|
| "El resumen del buscador ya lo dice" | No es fuente: solo cuenta un fragmento de `fragmentos` con su cita literal. |
| "La página con paywall seguro dice X" | Lo que no pudiste leer no existe: `sin_dato`. |
| "Dio 403 o 429, con otra red o más tarde funciona" | Es un no. Para, anótalo, `sin_dato`. |
| "Es el mismo proveedor que el proyecto vecino o del mismo titular" | Cada proyecto con su propia cita. Los vecinos no se heredan. |
| "El proveedor y el proyecto salen en el mismo fragmento" | Sin verbo de suministro entre ellos no confirma. |
| "Las cifras difieren, pero es el mismo proyecto" | Fuera de ±15 % es otro proyecto o una cifra mal leída: `sin_dato`. |
| "Parafraseo la cita, queda más limpia" | `verificar-datos` busca la frase literal; si no está, la fila cae. |
| "Por tamaño y tecnología tiene que ser BYD" | Estimar está prohibido. Interno no se infiere. |
| "El segundo verificador dijo no, pero yo lo vi claro" | Manda el `no`: `sin_dato`. |
| "Leo el CSV o el HTML un momento para ubicarme" | Gasta tokens y no hace falta: `pendientes.json` y fragmentos. |
| "Me paso un poco del tope; solo falta uno" | El tope es duro. Lo que falta queda `sin_dato`. |
| "Cierro y fusiono para dejarlo listo" | Nunca fusionas. Commit en `datos/AAAA-MM` y se acabó. |

## Cierre

1. Commit solo con los archivos tocados (`git add datos/proveedores.csv`), mensaje
   `datos: proveedores AAAA-MM (tanda N)` y, si el entorno lo pide, sus líneas de atribución;
   luego `git push origin datos/AAAA-MM` (sin `--force`). La Action rehace el HTML sola.
2. Informe corto: filas confirmadas por clase, `sin_dato` con su motivo (paywall, robots,
   bloqueo, sin fuente, verificador dijo no), búsquedas usadas del tope, hosts omitidos y los
   nombres comerciales hallados que convendría agregar como alias `proyecto` (no edites
   `alias.csv`). La persona dueña revisa el PR y lo fusiona.
