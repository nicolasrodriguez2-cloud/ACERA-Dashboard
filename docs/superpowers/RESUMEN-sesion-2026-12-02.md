# Resumen para la sesión nueva (2026-12-02)

Lee esto, `CLAUDE.md`, el spec `specs/2026-12-02-puente-de-nombres-design.md` y el plan `plans/2026-12-02-puente-de-nombres.md`. El libro de decisiones completo (rulings R1-R13, menores diferidos) está en `docs/superpowers/ledger-puente-de-nombres.md`. Responder en modo caveman (skill `caveman:caveman`).

## Dueña y reglas
- La dueña es BYD: **solo le importan los proveedores de baterías (campo `bateria`)**, no EPC ni BoP. Quiere ver en el dashboard cuántos y en qué proyectos está cada fabricante.
- Reglas de `CLAUDE.md`: nunca fusionar ni push a `main`; solo `robots.txt`-respetuoso; excepción de copias archivadas solo si `robots.txt` bloquea; no estimar (URL + cita literal + clase); no leer el CSV del mapa. PR solo si ella lo pide.
- Decisiones de ella: cruces automáticos con revisión en el PR; corrección automática de capacidades con fuente; **cifras distintas son aviso (no rechazo) cuando la cita nombra el proyecto** ("sí", 2026-12-02); Las Salinas = 200 MW / 800 MWh (el mapa está bien, el registro está mal); Copihue Nuevo = 20 MW / 80 MWh (el mapa dice 100: corregir a 80); matriz = capacidad instalada total (~40 GW).

## Ramas
- Código: `claude/dashboard-bess-chile-design` (HEAD con la Task 12 parte 1: `7229b42`). Datos: `datos/2026-12` (HEAD `d78c7f0`+; tiene las 3 filas de proveedor Coya/Librillo/Capricornio, 7 correcciones ×1000, registro del Ministerio, cruces, copias en `datos/fuentes/`). La rama de datos NO tiene el código nuevo: hay que hacer `git merge claude/dashboard-bess-chile-design` en ella.
- Último conteo de tests: 1500 pytest / 48 node (con Task 12 y R13).

## Lo que está hecho (tareas 1-10 aprobadas; arreglo final y su re-revisión hechos)
Registro del Ministerio (PDF → `datos/registro_ministerio.csv`), cruces de nombres (`cruzar-nombres`, tiering por nombre idéntico), correcciones de capacidad (×1000 y factor libre con confirmación de la dueña vía `datos/capacidades_confirmadas.csv`, solo con la URL del reporte del Ministerio), marca † en el dashboard, matriz instalada del boletín (40.552 MW), secciones del PR, `fragmentos` por nombre núcleo/comercial, normalización del posesivo ("BYD’s"), CI que commitea los CSV derivados.

## Pendiente, en este orden
1. ~~Task 12 parte 1 (commit 7229b42)~~ y ~~R13~~: **hechos (2026-12-02, sesión nueva)**. R13 se aplicó desde el patch y se cerraron los 14 tests que contradecían la regla (la regla vieja: `validar` bloqueaba ante deriva; ahora la deriva va al PR). Los tests que guardaban un cruce a mano "fuerte"/"debil" ahora arman un cruce evaluado de verdad (`cruzar`, `_cruzar`, `copihue_en_disco(cruce_fuerza="debil")`). Añadidos: tests de manipulación (editar `fuerza` en `cruces.csv` no sube un cruce débil), `misma_cita`, `tipo_fuente` oficial con URL del Ministerio, sección del PR con deriva y e2e `validar`/`procesar`. Mutación comprobada: con `vigentes_de` devolviendo lo guardado fallan 8 tests; sin la comprobación de `tipo_fuente` fallan 2. Revisión acotada (sonnet) hecha: 1 Important y 1 Minor arreglados; quedan diferidos 2 minors y un cosmético (ver ledger). 1500 pytest / 48 node. El minor "3 (mutación real en test_workflow)" del ledger no dice qué prueba pedía: `test_workflow.py` ya tiene pruebas de mutación; no se tocó, decidir si hace falta.
2. ~~R13 en curso~~ (ver 1; `docs/superpowers/wip/r13-parcial.patch` ya se aplicó y se borró).
3. **Task 11** (en el plan): proyectos con BESS en el registro pero sin MWh en el mapa (P0841 Observatorio, P0695 Los Maitenes): capacidad completada desde el registro para que entren a `pendientes.json`.
4. **Datos en `datos/2026-12`** (tras fusionar el código): copiar `/root/.claude/uploads/.../87e6ce3f-2026-10-Boletin-Estadisticas-ACERA.pdf` (si ya no existe, pedírselo) a `entrada/boletines/`; escribir `datos/capacidades_confirmadas.csv` (P0109 200 MW/800 MWh; P0088 20 MW/80 MWh, `confirmado_por` dueña, 2026-12-02); `corregir-capacidad --id P0088 --mwh 80 --fuente-url <reporte de octubre>`; `procesar`/`render`; enviar el dashboard (`SendUserFile`, `dashboard_sin_interno.html`).
5. **Investigación de proveedores (lo más importante)**, solo `bateria`:
   - Ya con fuente accesible: BYD en Gran Teno, Planchón, Tamango, Monte Águila (ess-news 2026-03-30, cita "The deal covers 468 batteries of BYD’s MC Cube T model ... Gran Teno, Planchón, Tamango, and Monte Águila."); correr `cruzar-nombres` con cada nombre de la fuente antes de escribir la fila.
   - Sungrow en Estela (=Aurora, Zelestra; fuente `sungrowpower.com/en/newsdetail/6455`, cruce "Aurora" funciona) y en Observatorio (P0841; Sungrow 2026-08; falta Task 11).
   - Elena Fase I: BYD (fuente en energyinst.org bloqueada por robots; buscar otra accesible o copia archivada).
   - e-STORAGE (Canadian Solar) en Diego de Almagro Sur II: la prensa dice "Diego de Almagro Sur" sin "II" (hay dos proyectos con ese nombre): no confirmar sin una fuente que diga "II".
   - Sin proveedor público (dejar `sin_dato`): Engie Lile/Libélula, AES (Cristales, Pampas, Arenales), Enel, CIP.
   - Búsquedas usadas en esta tanda: 51 de 60 (`tope_busquedas`). Verificadores independientes: haiku (probado con control negativo).
6. Después: revisión final acotada si cambió código, y un PR solo si ella lo pide.

## Trampas conocidas
- `cruzar-nombres` GUARDA el cruce: usarlo solo con nombres comerciales que aparecen en una fuente, nunca con nombres del mapa.
- Dos implementadores no deben editar el mismo árbol a la vez; los hooks de "commit y push" pidan lo que pidan, no se commitea trabajo a medias de un agente.
- El libro de decisiones de `.superpowers/` es efímero; este documento y el ledger copiado son la copia durable.
