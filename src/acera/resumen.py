"""Textos en markdown de la corrida: resumen del PR y alerta (Issue `alerta-dashboard`).

Las secciones de `resumen_pr` y `texto_alerta` están documentadas en docs/PR-plantilla.md; una
prueba exige que ambos listados de títulos coincidan.
"""
import random
import re
from datetime import date

from acera.datos import Dato
from acera.identidad import Registro

TITULOS = (
    "Totales",
    "Proyectos nuevos",
    "Proyectos retirados",
    "Cambios de estado",
    "Posibles renombres por confirmar",
    "Proyectos reactivados",
    "Filas de BYD sin asociar",
    "Discrepancias entre fuentes",
    "Proyectos grandes sin proveedor",
    "Avisos del boletín",
    "Muestra para auditar",
)
TITULOS_ALERTA = ("Errores", "Qué hacer")
TAMANO_MUESTRA = 10
MAX_GRANDES = 20
MAX_LISTA = 200
MOTIVOS_SIN_ASOCIAR = {
    "sin_coincidencia": "ningún proyecto del mapa tiene ese nombre",
    "ambiguo": "más de un proyecto del mapa coincide",
    "retirado": "el único proyecto que coincide está retirado",
}
NINGUNO = "_Ninguno._"


def _md(texto) -> str:
    """Texto de una sola línea y sin marcado: los nombres vienen del CSV."""
    una_linea = " ".join(str(texto).split())
    return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", una_linea)


def _num(valor: float | None) -> str:
    if valor is None:
        return "sin MWh"
    return f"{valor:,.1f} MWh".translate(str.maketrans(",.", ".,"))  # 1.620,0: formato chileno


def muestra(publicos: list[Dato], hoy: date, n: int = TAMANO_MUESTRA) -> list[Dato]:
    """`n` filas públicas confirmadas al azar; la semilla es la fecha de la corrida (texto ISO)."""
    candidatos = [d for d in publicos if d.estado == "confirmado" and not d.interno]
    return random.Random(hoy.isoformat()).sample(candidatos, min(n, len(candidatos)))


def _proyecto(id_: str, por_id: dict[str, Registro]) -> str:
    r = por_id.get(id_)
    return f"{id_} {_md(r.nombre)}" if r else id_


def _lista(items: list[str]) -> str:
    """Viñetas; pasadas MAX_LISTA se resume el resto (el cuerpo de un PR admite 65 536 caracteres
    y el primer mes todos los proyectos son nuevos)."""
    if not items:
        return NINGUNO
    visibles = [f"- {i}" for i in items[:MAX_LISTA]]
    if len(items) > MAX_LISTA:
        visibles.append(f"- … y {len(items) - MAX_LISTA} más (están en estado/proyectos.csv)")
    return "\n".join(visibles)


def _seccion(titulo: str, cuerpo: str, n: int | None = None) -> str:
    return f"## {titulo}" + (f" ({n})" if n is not None else "") + f"\n\n{cuerpo}\n"


def _fuente(d: Dato) -> str:
    url = "sin URL (dato interno)" if d.interno else (d.fuente_url or "sin URL")
    return f"«{_md(d.valor)}» ({d.tipo_fuente}, {url})"


def _discrepancia(disc: dict, por_id: dict[str, Registro]) -> str:
    otros = "; ".join(_fuente(d) for d in disc["otros"])
    return (f"{_proyecto(disc['id_proyecto'], por_id)} · {disc['campo']}: "
            f"**ganó** {_fuente(disc['ganador'])} frente a {otros}")


def _sin_asociar(fila: dict) -> str:
    quien = _md(fila["proyecto"]) + (f" ({_md(fila['titular'])})" if fila["titular"] else "")
    candidatos = f"; candidatos: {', '.join(fila['candidatos'])}" if fila["candidatos"] else ""
    return (f"fila {fila['fila']} de byd_interno.csv: {quien}, {fila['rol']} · "
            f"`{fila['motivo']}` ({MOTIVOS_SIN_ASOCIAR.get(fila['motivo'], fila['motivo'])})"
            f"{candidatos}")


def _tabla_muestra(filas: list[Dato], por_id: dict[str, Registro]) -> str:
    if not filas:
        return NINGUNO
    lineas = ["| Proyecto | Campo | Valor | Tipo de fuente | URL | Cita |",
              "|---|---|---|---|---|---|"]
    for d in filas:
        lineas.append(f"| {_proyecto(d.id_proyecto, por_id)} | {d.campo} | {_md(d.valor)} | "
                      f"{d.tipo_fuente} | {d.fuente_url} | {_md(d.cita)} |")
    return "\n".join(lineas)


def resumen_pr(hoy: date, *, regs: list[Registro], cmp: dict, revividos: list[str],
               sin_asociar: list[dict], discrepancias: list[dict], pendientes: list[dict],
               avisos: list[str], publicos: list[Dato], totales: dict,
               umbral_mwh: float) -> str:
    """Texto del PR. `cmp` y `revividos` ya vienen con los ids definitivos de `regs`.

    "Proyectos grandes sin proveedor": los pendientes de al menos `umbral_mwh` sea cual sea su
    motivo (uno nuevo y grande también es un lugar donde un link ayudaría)."""
    por_id = {r.id: r for r in regs}
    nuevos = [f"{_proyecto(i, por_id)} · {_md(por_id[i].titular)} · {_md(por_id[i].region)} · "
              f"{_num(por_id[i].mwh)}" for i in cmp["nuevos"] if i in por_id]
    retirados = [_proyecto(i, por_id) for i in cmp["retirados"]]
    cambios = [f"{_proyecto(c['id'], por_id)}: {_md(c['de'])} → {_md(c['a'])}"
               for c in cmp["cambios_estado"]]
    renombres = [f"{_proyecto(r['retirado'], por_id)} (retirado) → "
                 f"{_proyecto(r['nuevo'], por_id)} (nuevo)" for r in cmp["posibles_renombres"]]
    reactivados = [_proyecto(i, por_id) for i in revividos]
    grandes = [p for p in pendientes if (p["mwh"] or 0) >= umbral_mwh]
    lineas_grandes = [f"{p['id']} {_md(p['nombre'])} · {_md(p['titular'])} · {_md(p['region'])}"
                      f" · {_num(p['mwh'])}" for p in grandes[:MAX_GRANDES]]
    if len(grandes) > MAX_GRANDES:
        lineas_grandes.append(f"… y {len(grandes) - MAX_GRANDES} más en pendientes.json")

    cuerpos = (
        (_lista([f"Proyectos: {totales['proyectos']}",
                 f"Capacidad de almacenamiento: {_num(totales['mwh_alm'])}"]), None),
        (_lista(nuevos), len(nuevos)),
        (_lista(retirados), len(retirados)),
        (_lista(cambios), len(cambios)),
        ("Mientras no se confirmen no se reinvestigan.\n\n" + _lista(renombres)
         if renombres else NINGUNO, len(renombres)),
        (_lista(reactivados), len(reactivados)),
        (_lista([_sin_asociar(f) for f in sin_asociar]), len(sin_asociar)),
        (_lista([_discrepancia(d, por_id) for d in discrepancias]), len(discrepancias)),
        (_lista(lineas_grandes), len(grandes)),
        (_lista(avisos), len(avisos)),
        (_tabla_muestra(muestra(publicos, hoy), por_id), None),
    )
    secciones = [_seccion(t, c, n) for t, (c, n) in zip(TITULOS, cuerpos, strict=True)]
    return (f"# Resumen de la corrida {hoy.isoformat()}\n\n" + "\n".join(secciones)
            + f"\n{len(pendientes)} pendientes por investigar\n")


def texto_alerta(errores: list[str], hoy: date) -> str:
    """Texto del Issue `alerta-dashboard`: los errores, uno por línea."""
    lista = "\n".join(f"- {e}" for e in errores)
    return (f"# Alerta del dashboard: la corrida del {hoy.isoformat()} no generó nada\n\n"
            "El pipeline encontró errores en los datos de entrada y **no escribió ningún "
            "archivo**: el dashboard anterior sigue vigente.\n\n"
            f"## {TITULOS_ALERTA[0]}\n\n{lista}\n\n"
            f"## {TITULOS_ALERTA[1]}\n\n"
            "1. Corrige el archivo que indica cada error (el CSV de `entrada/` o un CSV de "
            "`datos/`).\n"
            "2. Súbelo de nuevo: la Action vuelve a correr sola.\n"
            "3. Cuando la corrida termine bien, cierra este Issue.\n")
