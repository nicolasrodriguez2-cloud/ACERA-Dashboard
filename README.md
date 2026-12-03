# Dashboard BESS Chile (ACERA)

Este repo arma cada mes el dashboard de almacenamiento (BESS) de Chile a partir del
"Mapa de Proyectos ACERA" y del boletín mensual de ACERA. Una GitHub Action hace el trabajo
mecánico sin gastar tokens; Claude solo investiga lo nuevo, y tú revisas y fusionas.

## Cada mes

1. En GitHub, sube `entrada/Mapa de Proyectos ACERA.csv` (reemplaza el anterior) y el PDF del
   boletín en `entrada/boletines/`; sube también el PDF "Reporte de proyectos" del Ministerio de
   Energía en `entrada/ministerio/` (cualquier `.pdf` con el mes en español y el año de 4 dígitos
   en el nombre, p. ej. `reporte_de_proyectos_-_octubre_2026.pdf`; `procesar` arma con él
   `datos/registro_ministerio.csv`). Se hace desde la web: **Add file → Upload files**, a la rama
   `main`. El orden da igual y pueden ser dos subidas separadas: cada vez que cambia el CSV o un
   boletín, la Action vuelve a correr y actualiza el mismo PR (sin perder lo que Claude ya
   haya hecho en la rama). El nombre del archivo debe ser EXACTO, con mayúsculas y espacios
   (`Mapa de Proyectos ACERA.csv`); un `.xlsx` o un nombre distinto no dispara nada. Exporta el
   CSV desde el botón del mapa como CSV UTF-8 separado por comas.
2. Espera unos minutos. La Action valida el CSV y abre un PR llamado `Datos AAAA-MM` con el
   resumen de cambios y un comentario "N pendientes por investigar".
   - Si algo está mal en los datos, en vez del PR abre un Issue `alerta-dashboard` que dice qué
     corregir. Corrige el archivo, súbelo de nuevo y cierra el Issue.
   - Si la alerta dice que un total salió de ±15 % del mes anterior y el salto es real (ACERA
     agregó o quitó muchos proyectos), sube `tolerancia` en `config/pais.json` (por ejemplo
     `0.3`) y vuelve a subir el CSV. Esa clave solo controla los totales mensuales; la
     comparación de cifras de MWh (cruces, citas de las correcciones, `verificar-datos`,
     capacidades distintas) usa `tolerancia_cifras` (0,15), que no hay que tocar para esto.
   - Si no hay nada nuevo (mismo CSV y mismos boletines que lo ya aprobado), no hace nada.
   - Si el PR nació solo de un boletín, espera a subir el CSV antes de fusionarlo.
   - Si un push de la Action es rechazado, la corrida queda en rojo y no abre Issue: vuelve a
     ejecutarla (**Actions → la corrida → Re-run all jobs**).
   - Los nombres de rama y carpeta (`datos/AAAA-MM`, `historial/AAAA-MM`) usan la hora de Chile.
   - Si el PR menciona un "posible renombre" (un proyecto retirado y uno nuevo que parecen el
     mismo), ese proyecto no se investiga hasta que lo resuelvas: añade una fila en
     `datos/alias.csv` con `tipo` = `proyecto`, `variante` = nombre nuevo y `canonico` = nombre
     viejo; así el proyecto recupera su id anterior.
   - Al investigar, Claude puede agregar filas `proyecto` a `datos/alias.csv` cuando una fuente
     nombra un proyecto distinto del mapa (mismo titular, MW/MWh dentro de ±15 %). Las lista en el
     PR con su URL: si alguna no te convence, bórrala.
3. En Claude Code pide: **"investiga pendientes"**. La sesión de Claude debe estar trabajando en
   la rama `datos/AAAA-MM` del PR. Si tu sesión empezó en otra rama, Claude se detendrá y te lo
   dirá; en ese caso pídele que cree `datos/AAAA-MM` (confirmando tú) y que continúe allí, o
   abre la sesión sobre esa rama. ⚠️ Pendiente de comprobar en el primer mes real cuál de las dos
   vías permite tu entorno. Claude busca solo lo que falta y guarda cada dato con su fuente, en
   commits sobre esa rama. El HTML, `pendientes.json` y el resumen del PR se rehacen solos.
   La primera vez, `fragmentos` imprime un resumen de hosts omitidos en stderr; si TODOS salen
   como «no resuelve», avisa: el entorno no tiene DNS local.
   Con el registro, Claude cruza los nombres comerciales de la prensa con los proyectos del mapa
   (`cruzar-nombres`) y corrige los MWh con error de unidad solo con fuente
   (`corregir-capacidad`); el mapa nunca se edita, las correcciones van en
   `datos/correcciones_mwh.csv`.
4. Revisa el PR (cambios, discrepancias, cruces nuevos, capacidades corregidas y la muestra para
   auditar) y **fusiónalo tú**. Al fusionar, lo que ves en `dashboard.html` queda como el nuevo
   estado aprobado.

Claude nunca fusiona un PR y la Action nunca escribe en `main`.

## Qué archivo compartir y cómo abrirlo

- `dashboard.html`: versión **interna**, con los datos de BYD. No salir de la empresa.
- `dashboard_sin_interno.html`: versión sin datos internos, la que se puede compartir afuera.
  Es la única que se comparte: el cuerpo del PR, `docs/resumen-pr.md` y
  `historial/*/dashboard.html` también contienen datos internos.
- Para abrirlo: en GitHub entra al archivo y usa **Download raw file** (o **Raw** y guardar la
  página). Es un solo HTML autocontenido: se abre con doble clic en el navegador, sin internet.

## Datos internos de BYD

`datos/byd_interno.csv` lo editas tú, en la rama `datos/AAAA-MM` del PR (así corre el render y el
dashboard se rehace). Columnas: `proyecto,titular,rol,MWh_BYD,estado,nota`; `rol` es
`proveedor_baterias` o `epc`; `estado` es `confirmado` (si lo dejas vacío) o `sin_dato`; `titular`
y `MWh_BYD` pueden ir vacíos. Cada fila se asocia al proyecto por su nombre (sin importar mayúsculas ni tildes); el resumen del PR lista las
filas que no se pudieron asociar.

## Otros archivos de datos

- `datos/capacidades_confirmadas.csv` (`id_proyecto,mw,mwh,confirmado_por,fecha,nota`): lo escribe
  Claude cuando tú confirmas una capacidad en el chat. Con un MWh que coincide con el registro del
  Ministerio permite un factor de corrección distinto de 1000; si coincide con el mapa, el PR lo
  lista como "el mapa es correcto".
- `datos/matriz_potencia.csv`: potencia instalada, derivada de los boletines (no se edita; la
  Action la regenera junto con `datos/matriz_energia.csv`).

## Ajuste que se hace una sola vez

En el repo: **Settings → Actions → General → Workflow permissions**:

- Deja marcado **Read repository contents and packages permissions** (el valor por defecto).
- Marca **Allow GitHub Actions to create and approve pull requests**. Sin esto la Action no puede
  abrir el PR (el workflow nunca aprueba nada; es solo el permiso que GitHub exige para crear PRs).

En **Settings → General → Pull Requests**, activa **Automatically delete head branches**: al
fusionar cada PR se borra su rama `datos/AAAA-MM`.

## Las pruebas no corren solas en el PR de la Action

Los commits y PR que crea la Action usan el `GITHUB_TOKEN`, y GitHub no dispara otros workflows
por ellos. Por eso el workflow `pruebas` (que corre en tus propios push y PR) no se ejecuta solo en
el PR `Datos AAAA-MM`. No es un error. Si quieres verlas ahí, haz cualquier commit en la rama o
corre las pruebas en tu computador (abajo).

## Comandos de la investigación

Los usa Claude (sin red; ver `.claude/skills/investigar-pendientes-bess/referencias/`):
```
PYTHONPATH=src python3 -m acera.cli cruzar-nombres --nombre "Nombre de la prensa" [--mwh N] [--region R]
PYTHONPATH=src python3 -m acera.cli corregir-capacidad --id P0098 --mwh N --fuente-url URL \
  --tipo-fuente oficial|empresa|prensa --cita "..." --fecha-fuente AAAA-MM-DD
```

- `fragmentos --apertura`: titular y apertura de una nota, base de las filas `deducido` («≈»). Si
  rechazas una, pasa a `sin_dato` y a `datos/rechazos.csv`; `hosts_proveedor` vale para fichas de fabricante.

En el PR, revisa las secciones "Cruces nuevos (revisar)", "Cruces que ya no se sostienen",
"Capacidades corregidas (revisar)" y "Sospechas sin confirmar".

## Correr en tu computador

```
PYTHONPATH=src python3 -m acera.cli procesar --base-diff <estado de main> --base-ids <estado de la rama>
python3 -m pytest -q && node --test plantilla/tests/*.test.*
```

Necesita Python 3.13 y `pdftotext` (paquete `poppler-utils`). Detalle de los textos del PR y de la
alerta: `docs/PR-plantilla.md`. Diseño completo: `docs/superpowers/specs/`.
