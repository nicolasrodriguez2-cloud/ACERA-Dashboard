"""Textos en markdown de la corrida: resumen del PR y alerta (Issue `alerta-dashboard`).

Las secciones de `resumen_pr` y `texto_alerta` están documentadas en docs/PR-plantilla.md; una
prueba exige que ambos listados de títulos coincidan.
"""
import math
import random
import re
from datetime import date

from acera.capacidades import Correccion
from acera.capacidades import formato as formato_cifra
from acera.cruces import Cruce
from acera.datos import AvisoCifras, Dato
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
    "Avisos de los datos",
    "Avisos del boletín",
    "Muestra para auditar",
)
TITULO_COPIAS = "Fuentes archivadas (revisar a mano)"  # solo si hay copias: no está en TITULOS
TITULO_CORRECCIONES = "Capacidades corregidas (revisar)"  # solo si hay correcciones: no está en TITULOS
TITULO_SOSPECHAS = "Sospechas sin confirmar"  # solo si hay sospechas: no está en TITULOS
TITULO_CRUCES_NUEVOS = "Cruces nuevos (revisar)"  # solo si hay cruces nuevos: no está en TITULOS
TITULO_CRUCES_PERDIDOS = "Cruces que ya no se sostienen"  # solo si los hay: no está en TITULOS
TITULO_DISTINTAS = "Capacidades distintas (mapa frente a registro)"  # solo si las hay: no está en TITULOS
TITULO_CIFRAS = "Filas con cifras distintas a las del mapa (revisar)"  # solo si las hay: no está en TITULOS
TITULO_DEDUCIDOS = "Deducidos del titular (revisar)"  # solo si hay filas deducido: no está en TITULOS
TITULO_CANDIDATOS = "Candidatos por orden de la dueña (revisar)"  # solo si los hay: no está en TITULOS
TITULOS_ALERTA = ("Errores", "Qué hacer")
TAMANO_MUESTRA = 10
MAX_GRANDES = 20
MAX_LISTA = 200
MIN_REVISION = 20  # lo que la dueña debe revisar (correcciones, cruces) no baja de esto al acortar
MAX_CARACTERES = 60000  # el cuerpo de un PR admite 65 536; este tope deja margen
MAX_CITA = 500
MOTIVOS_SIN_ASOCIAR = {
    "sin_coincidencia": "ningún proyecto del mapa tiene ese nombre",
    "ambiguo": "más de un proyecto del mapa coincide",
    "retirado": "el único proyecto que coincide está retirado",
}
NINGUNO = "_Ninguno._"


def md(texto) -> str:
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
    return f"{id_} {md(r.nombre)}" if r else id_


def _lista(items: list[str], tope: int = MAX_LISTA, resto: str | None = " (están en "
           "estado/proyectos.csv)") -> str:
    """Viñetas; pasado `tope` se resume el resto (el cuerpo de un PR admite 65 536 caracteres
    y el primer mes todos los proyectos son nuevos). `resto` es lo que sigue a "… y N más": por
    defecto dice dónde está el resto de los proyectos; las listas que no son de proyectos lo
    cambian ("")."""
    if not items:
        return NINGUNO
    visibles = [f"- {i}" for i in items[:tope]]
    if len(items) > tope:
        visibles.append(f"- … y {len(items) - tope} más{resto or ''}")
    return "\n".join(visibles)


def _url(texto: str) -> str:
    """URL para una celda de tabla: una `|` partiría la fila (no se escapa nada más: un
    backslash dentro de una URL la rompería)."""
    return " ".join(str(texto).split()).replace("|", "\\|")


def _corto(texto: str, tope: int = MAX_CITA) -> str:
    una_linea = " ".join(str(texto).split())
    return una_linea if len(una_linea) <= tope else una_linea[:tope - 1] + "…"


def _seccion(titulo: str, cuerpo: str, n: int | None = None) -> str:
    return f"## {titulo}" + (f" ({n})" if n is not None else "") + f"\n\n{cuerpo}\n"


def _fuente(d: Dato) -> str:
    url = "sin URL (dato interno)" if d.interno else (d.fuente_url or "sin URL")
    return f"«{md(d.valor)}» ({d.tipo_fuente}, {url})"


def _discrepancia(disc: dict, por_id: dict[str, Registro]) -> str:
    otros = "; ".join(_fuente(d) for d in disc["otros"])
    return (f"{_proyecto(disc['id_proyecto'], por_id)} · {disc['campo']}: "
            f"**ganó** {_fuente(disc['ganador'])} frente a {otros}")


def _sin_asociar(fila: dict) -> str:
    quien = md(fila["proyecto"]) + (f" ({md(fila['titular'])})" if fila["titular"] else "")
    candidatos = f"; candidatos: {', '.join(fila['candidatos'])}" if fila["candidatos"] else ""
    return (f"fila {fila['fila']} de byd_interno.csv: {quien}, {fila['rol']} · "
            f"`{fila['motivo']}` ({MOTIVOS_SIN_ASOCIAR.get(fila['motivo'], fila['motivo'])})"
            f"{candidatos}")


def _seccion_copias(copiadas: dict[str, list[Dato]],
                    alteradas: dict[str, tuple[list[Dato], str]],
                    por_id: dict[str, Registro]) -> str:
    """Filas cuya fuente tiene copia archivada (la transcribió Claude), más las que tienen una
    copia inválida. Se listan TODAS las URL: es el control de la persona dueña."""
    def quienes(ds: list[Dato]) -> str:
        return ", ".join(f"{_proyecto(d.id_proyecto, por_id)} ({md(d.campo)})" for d in ds)

    items = [f"{_url(url)} · {quienes(ds)}" for url, ds in copiadas.items()]
    items += [f"{_url(url)} · {quienes(ds)} · **copia alterada: no verificable** "
              f"({md(motivo)})" for url, (ds, motivo) in alteradas.items()]
    filas = sum(len(ds) for ds in copiadas.values()) + sum(len(v[0]) for v in alteradas.values())
    return (f"{filas} fila(s) en {len(items)} fuente(s) tienen copia archivada en "
            "`datos/fuentes/`: el texto lo transcribió Claude porque robots.txt bloquea la "
            "descarga, y `verificar-datos` compara la cita contra esa copia solo cuando eso "
            "ocurre. Abre cada URL y compara la cita a mano.\n\n"
            + _lista(items, len(items)))


def _mwh(valor: float) -> str:
    return f"{formato_cifra(valor)} MWh"


def _horas(valor: float) -> str:
    return f"{valor:.3g}".replace(".", ",") + " h"


def _correccion(c: Correccion, por_id: dict[str, Registro]) -> str:
    return (f"{_proyecto(c.id_proyecto, por_id)} · antes {_mwh(c.mwh_mapa)} ({_horas(c.duracion_antes)}) "
            f"→ después {_mwh(c.mwh_corregido)} ({_horas(c.duracion_despues)}) · "
            f"×{f'{c.factor:g}'.replace('.', ',')} · fuente: {md(c.tipo_fuente)}, {_url(c.fuente_url)} · "
            f"cita: «{md(_corto(c.cita))}»")


def _obsoleta(c: Correccion, por_id: dict[str, Registro]) -> str:
    """Corrección que no se aplicó: el mapa ya trae el MWh corregido, trae otro valor, o el
    proyecto ya no está."""
    r = por_id.get(c.id_proyecto)
    if r is None or r.retirado or r.mwh is None:
        motivo = "el proyecto ya no está en el mapa"
    elif math.isclose(r.mwh, c.mwh_corregido, rel_tol=1e-9):
        motivo = "ya corregido en el mapa"
    else:
        motivo = f"el mapa cambió: ahora trae {_mwh(r.mwh)}"
    return (f"{_proyecto(c.id_proyecto, por_id)} · corrección de {_mwh(c.mwh_mapa)} a "
            f"{_mwh(c.mwh_corregido)}: **no se aplica** ({motivo}); revisa si hay que borrarla de "
            "datos/correcciones_mwh.csv")


def _sospecha(s: tuple[str, str, float, float]) -> str:
    id_, nombre, mwh, duracion = s
    return f"{id_} {md(nombre)} · {_mwh(mwh)} · duración {_horas(duracion)}"


def _razon(valor: float) -> str:
    texto = f"{valor:.2f}"
    return (texto[:-1] if texto.endswith("0") else texto).replace(".", ",")


def _distinta(d: tuple[str, str, float, float, float]) -> str:
    id_, nombre, mwh_mapa, mwh_registro, razon = d
    return (f"{id_} {md(nombre)} · mapa {_mwh(mwh_mapa)} · registro {_mwh(mwh_registro)} · "
            f"razón {_razon(razon)} (mapa/registro)")


def _confirmada_correcta(c: tuple[str, str, float, float]) -> str:
    id_, nombre, mwh_registro, mwh_confirmado = c
    return (f"{id_} {md(nombre)} · registro {_mwh(mwh_registro)} · confirmado "
            f"{_mwh(mwh_confirmado)} (el mapa es correcto)")


def _confirmada_por_corregir(c: tuple[str, str, float, float, float]) -> str:
    id_, nombre, mwh_mapa, mwh_registro, mwh_confirmado = c
    return (f"{id_} {md(nombre)} · mapa {_mwh(mwh_mapa)} · registro {_mwh(mwh_registro)} · "
            f"confirmado {_mwh(mwh_confirmado)}")


def _dos_filas(d: tuple[str, str, float | None, tuple[tuple[str, float], ...]]) -> str:
    id_, nombre, mwh_mapa, filas = d
    quienes = ", ".join(f"«{md(n)}» {_mwh(m)}" for n, m in filas)
    mapa = _mwh(mwh_mapa) if mwh_mapa is not None else "sin MWh"
    return (f"{id_} {md(nombre)} · mapa {mapa} · dos filas del registro: {quienes} · "
            "sin comparar cifras")


def _seccion_distintas(distintas: list, correctas: list, por_corregir: list, dos_filas: list,
                       tope: int) -> str:
    """Cuerpo de "Capacidades distintas": las sin confirmar, los proyectos cruzados por dos filas
    del registro, las confirmadas que faltan corregir y, al final, las confirmadas por la persona
    dueña (el mapa es correcto). Cada grupo con su tope y solo los que traen algo."""
    partes = []
    if distintas or dos_filas or por_corregir:
        partes.append("MWh del mapa frente al del registro del Ministerio, solo para proyectos que "
                      "cruzan con él (los errores de unidad van en las correcciones y las "
                      "sospechas).")
    if distintas:
        partes.append(_lista([_distinta(d) for d in distintas], tope))
    if dos_filas:
        partes.append("Cruzados por dos filas del registro (no se comparan cifras):\n\n"
                      + _lista([_dos_filas(d) for d in dos_filas], tope))
    if por_corregir:
        partes.append("Capacidad confirmada, falta corregir (usa `corregir-capacidad`):\n\n"
                      + _lista([_confirmada_por_corregir(c) for c in por_corregir], tope))
    if correctas:
        partes.append("Capacidades confirmadas por la persona dueña (el mapa es correcto):\n\n"
                      + _lista([_confirmada_correcta(c) for c in correctas], tope))
    return "\n\n".join(partes)


def _cruce_nuevo(c: Cruce, por_id: dict[str, Registro]) -> str:
    distinto = (" · **estado distinto** (el mapa y el registro no están en la misma etapa)"
                if c.estado_distinto else "")
    return (f"«{md(c.nombre_comercial)}» → {_proyecto(c.id_proyecto, por_id)} · anclas: "
            f"{md(', '.join(c.anclas))} · fuerza: {md(c.fuerza)}{distinto} · fuente: "
            f"{_url(c.fuente_url)} · registro: «{md(_corto(c.cita))}»")


def _cruce_perdido(c: Cruce, por_id: dict[str, Registro]) -> str:
    return (f"«{md(c.nombre_comercial)}» → {_proyecto(c.id_proyecto, por_id)} (cruzado el "
            f"{md(c.fecha)} con «{md(c.nombre_registro)}» del registro de {md(c.mes_registro)}): "
            "**ya no se sostiene** con el registro y el mapa de ahora; no se tocó ninguna fila de "
            "proveedor. Revisa si hay que quitarlo de datos/cruces.csv")


def _cifras_distintas(a: AvisoCifras, por_id: dict[str, Registro]) -> str:
    return (f"{_proyecto(a.id_proyecto, por_id)} · {md(a.campo)} {md(a.valor)} · fuente: "
            f"{_url(a.fuente_url)} · {md(_corto(a.aviso))}")


def _deducido(d: Dato, por_id: dict[str, Registro]) -> str:
    return (f"{_proyecto(d.id_proyecto, por_id)} · {md(d.campo)} {md(d.valor)} · {_url(d.fuente_url)}"
            f" · «{md(_corto(d.cita))}»")


def _candidato(d: Dato, por_id: dict[str, Registro]) -> str:
    return _deducido(d, por_id)


def _cruce_cambiado(c: Cruce, motivo: str, por_id: dict[str, Registro]) -> str:
    return (f"«{md(c.nombre_comercial)}» → {_proyecto(c.id_proyecto, por_id)} (cruzado el "
            f"{md(c.fecha)} con «{md(c.nombre_registro)}» del registro de {md(c.mes_registro)}): "
            f"**sigue cruzando, pero cambió**: {md(motivo)}. No se tocó nada; revisa si hay que "
            "rehacerlo con `cruzar-nombres`")


def _tabla_muestra(filas: list[Dato], por_id: dict[str, Registro],
                   max_filas: int = TAMANO_MUESTRA) -> str:
    if not filas:
        return NINGUNO
    lineas = ["| Proyecto | Campo | Valor | Tipo de fuente | URL | Cita |",
              "|---|---|---|---|---|---|"]
    for d in filas[:max_filas]:
        lineas.append(f"| {_proyecto(d.id_proyecto, por_id)} | {md(d.campo)} | {md(d.valor)} | "
                      f"{md(d.tipo_fuente)} | {_url(d.fuente_url)} | {md(_corto(d.cita))} |")
    if len(filas) > max_filas:
        lineas.append(f"\n… y {len(filas) - max_filas} fila(s) más de la muestra")
    return "\n".join(lineas)


def resumen_pr(hoy: date, *, regs: list[Registro], cmp: dict, revividos: list[str],
               sin_asociar: list[dict], discrepancias: list[dict], pendientes: list[dict],
               avisos: list[str], publicos: list[Dato], totales: dict,
               umbral_mwh: float, avisos_datos: list[str] | None = None,
               copiadas: dict[str, list[Dato]] | None = None,
               copias_alteradas: dict[str, tuple[list[Dato], str]] | None = None,
               correcciones: list[Correccion] | None = None,
               correcciones_obsoletas: list[Correccion] | None = None,
               sospechas: list[tuple[str, str, float, float]] | None = None,
               cruces_nuevos: list[Cruce] | None = None,
               cruces_perdidos: list[Cruce] | None = None,
               cruces_cambiados: list[tuple[Cruce, str]] | None = None,
               capacidades_distintas: list[tuple[str, str, float, float, float]] | None = None,
               capacidades_confirmadas: list[tuple[str, str, float, float]] | None = None,
               capacidades_por_corregir: list[tuple[str, str, float, float, float]] | None = None,
               capacidades_dos_filas: list | None = None,
               cifras_distintas: list[AvisoCifras] | None = None,
               deducidos: list[Dato] | None = None,
               candidatos: list[Dato] | None = None) -> str:
    """Texto del PR. `cmp` y `revividos` ya vienen con los ids definitivos de `regs`.

    "Proyectos grandes sin proveedor": los pendientes de al menos `umbral_mwh` sea cual sea su
    motivo (uno nuevo y grande también es un lugar donde un link ayudaría). El texto total no
    pasa de MAX_CARACTERES: si hace falta se acortan las listas ("… y N más") hasta que quepa.

    `copiadas` (url -> filas públicas confirmadas cuya fuente tiene una copia archivada válida) y
    `copias_alteradas` (url -> (filas, motivo) si la copia es inválida) añaden la sección
    "Fuentes archivadas (revisar a mano)" antes de la muestra; sin ninguna no se imprime.

    `correcciones` (aplicadas) y `correcciones_obsoletas` arman "Capacidades corregidas (revisar)":
    antes, después, factor, fuente y cita, y "no se aplica" para las obsoletas. `sospechas`
    (id, nombre, MWh, duración) arma "Sospechas sin confirmar". Las dos van después de "Proyectos
    grandes sin proveedor" y solo se imprimen si traen algo.

    `cruces_nuevos` (nombres comerciales cruzados este mes: nombre, proyecto del mapa, anclas,
    fuerza, "estado distinto" y fuente) y `cruces_perdidos` (cruces guardados que el registro y el
    mapa de ahora ya no sostienen) arman "Cruces nuevos (revisar)" y "Cruces que ya no se
    sostienen", justo después de las sospechas; tampoco se imprimen vacías. `cruces_cambiados`
    ((cruce, motivo): siguen cruzando al mismo proyecto pero con otra fuerza u otras anclas, por
    ejemplo porque el MWh del mapa cambió) van en la misma sección que los perdidos.

    `capacidades_distintas` (id, nombre, MWh del mapa, MWh del registro, razón), `capacidades_confirmadas`
    (id, nombre, MWh del registro, MWh confirmado: la persona dueña dijo que el mapa es correcto) y
    `capacidades_por_corregir` (id, nombre, MWh del mapa, MWh del registro, MWh confirmado: falta
    `corregir-capacidad`) arman "Capacidades distintas (mapa frente a registro)", tras los cruces y
    solo si alguna lista trae algo (ver `capacidades.distintas` y `capacidades.separar_confirmadas`).

    `cifras_distintas` (los `AvisoCifras` de `datos/avisos_verificacion.csv`: filas de proveedor
    cuya cita nombra al proyecto pero cuya fuente trae cifras distintas de las del mapa) arma "Filas
    con cifras distintas a las del mapa (revisar)" tras las capacidades distintas; con límite propio
    (no baja de MIN_REVISION) y sin imprimirse vacía.

    `deducidos` (filas públicas confirmadas con tipo_fuente `deducido`: el proveedor sale del
    titular de la nota) arma "Deducidos del titular (revisar)" justo antes de la muestra, con
    límite propio (no baja de MIN_REVISION) y sin imprimirse vacía."""
    for tope in (MAX_LISTA, 100, 50, 25, 10, 5, 2, 1, 0):
        texto = _resumen(hoy, regs, cmp, revividos, sin_asociar, discrepancias, pendientes,
                         avisos, publicos, totales, umbral_mwh, avisos_datos or [], tope,
                         copiadas or {}, copias_alteradas or {}, correcciones or [],
                         correcciones_obsoletas or [], sospechas or [], cruces_nuevos or [],
                         cruces_perdidos or [], cruces_cambiados or [],
                         capacidades_distintas or [],
                         capacidades_confirmadas or [], capacidades_por_corregir or [],
                         capacidades_dos_filas or [], cifras_distintas or [], deducidos or [],
                         candidatos or [])
        if len(texto) < MAX_CARACTERES:
            return texto
    corte = texto[:MAX_CARACTERES - 200].rsplit("\n", 1)[0]
    return corte + f"\n\n… resumen recortado por tamaño\n\n{len(pendientes)} pendientes por investigar\n"


def _resumen(hoy: date, regs: list[Registro], cmp: dict, revividos: list[str],
             sin_asociar: list[dict], discrepancias: list[dict], pendientes: list[dict],
             avisos: list[str], publicos: list[Dato], totales: dict, umbral_mwh: float,
             avisos_datos: list[str], tope: int, copiadas: dict[str, list[Dato]],
             alteradas: dict[str, tuple[list[Dato], str]], correcciones: list[Correccion],
             obsoletas: list[Correccion], sospechas: list[tuple[str, str, float, float]],
             cruces_nuevos: list[Cruce], cruces_perdidos: list[Cruce],
             cruces_cambiados: list[tuple[Cruce, str]],
             distintas: list, confirmadas_ok: list, por_corregir: list,
             dos_filas: list, cifras_distintas: list[AvisoCifras],
             deducidos: list[Dato], candidatos: list[Dato]) -> str:
    por_id = {r.id: r for r in regs}
    nuevos = [f"{_proyecto(i, por_id)} · {md(por_id[i].titular)} · {md(por_id[i].region)} · "
              f"{_num(por_id[i].mwh)}" for i in cmp["nuevos"] if i in por_id]
    retirados = [_proyecto(i, por_id) for i in cmp["retirados"]]
    cambios = [f"{_proyecto(c['id'], por_id)}: {md(c['de'])} → {md(c['a'])}"
               for c in cmp["cambios_estado"]]
    renombres = [f"{_proyecto(r['retirado'], por_id)} (retirado) → "
                 f"{_proyecto(r['nuevo'], por_id)} (nuevo)" for r in cmp["posibles_renombres"]]
    reactivados = [_proyecto(i, por_id) for i in revividos]
    grandes = [p for p in pendientes if (p["mwh"] or 0) >= umbral_mwh]
    max_grandes = min(MAX_GRANDES, tope)
    lineas_grandes = [f"{p['id']} {md(p['nombre'])} · {md(p['titular'])} · {md(p['region'])}"
                      f" · {_num(p['mwh'])}" for p in grandes[:max_grandes]]
    if len(grandes) > max_grandes:
        lineas_grandes.append(f"… y {len(grandes) - max_grandes} más en pendientes.json")

    cuerpos = (
        (_lista([f"Proyectos: {totales['proyectos']}",
                 f"Capacidad de almacenamiento: {_num(totales['mwh_alm'])}"]), None),
        (_lista(nuevos, tope), len(nuevos)),
        (_lista(retirados, tope), len(retirados)),
        (_lista(cambios, tope), len(cambios)),
        ("Mientras no se confirmen no se reinvestigan.\n\n" + _lista(renombres, tope)
         if renombres else NINGUNO, len(renombres)),
        (_lista(reactivados, tope), len(reactivados)),
        (_lista([_sin_asociar(f) for f in sin_asociar], tope), len(sin_asociar)),
        (_lista([_discrepancia(d, por_id) for d in discrepancias], tope), len(discrepancias)),
        (_lista(lineas_grandes, MAX_GRANDES + 1), len(grandes)),
        (_lista(avisos_datos, tope), len(avisos_datos)),
        (_lista(avisos, tope), len(avisos)),
        (_tabla_muestra(muestra(publicos, hoy), por_id, min(TAMANO_MUESTRA, max(tope, 1))), None),
    )
    secciones = [_seccion(t, c, n) for t, (c, n) in zip(TITULOS, cuerpos, strict=True)]
    nuevas = []  # tras "Proyectos grandes sin proveedor", antes de "Avisos de los datos"
    tope_revision = max(tope, MIN_REVISION)  # límite propio: el de "nuevos" baja hasta 0
    if correcciones or obsoletas:
        items = [_correccion(c, por_id) for c in correcciones]
        items += [_obsoleta(c, por_id) for c in obsoletas]
        nuevas.append(_seccion(TITULO_CORRECCIONES, _lista(items, tope_revision, ""), len(items)))
    if sospechas:
        nuevas.append(_seccion(
            TITULO_SOSPECHAS,
            "Duración (MWh / MW) fuera de lo plausible y sin corrección registrada: "
            "ver `corregir-capacidad`.\n\n" + _lista([_sospecha(s) for s in sospechas], tope),
            len(sospechas)))
    if cruces_nuevos:
        nuevas.append(_seccion(
            TITULO_CRUCES_NUEVOS,
            "Nombres comerciales cruzados con un proyecto del mapa a través del reporte del "
            "Ministerio (`datos/cruces.csv`). Un cruce débil solo coincide por región, cifra y "
            "grupo.\n\n"
            + _lista([_cruce_nuevo(c, por_id) for c in cruces_nuevos], tope_revision, ""),
            len(cruces_nuevos)))
    if cruces_perdidos or cruces_cambiados:
        items = [_cruce_perdido(c, por_id) for c in cruces_perdidos]
        items += [_cruce_cambiado(c, m, por_id) for c, m in cruces_cambiados]
        nuevas.append(_seccion(TITULO_CRUCES_PERDIDOS, _lista(items, tope_revision, ""),
                               len(items)))
    if distintas or confirmadas_ok or por_corregir or dos_filas:
        accion = len(distintas) + len(por_corregir) + len(dos_filas)  # las confirmadas no piden nada
        nuevas.append(_seccion(
            TITULO_DISTINTAS,
            _seccion_distintas(distintas, confirmadas_ok, por_corregir, dos_filas, tope),
            accion or None))
    if cifras_distintas:
        nuevas.append(_seccion(
            TITULO_CIFRAS,
            "La cita nombra al proyecto y al proveedor, pero la fuente trae cifras de MW o MWh "
            "distintas de las del mapa (`datos/avisos_verificacion.csv`, escrito por "
            "`verificar-datos`). Compara la fuente con el mapa.\n\n"
            + _lista([_cifras_distintas(a, por_id) for a in cifras_distintas], tope_revision, ""),
            len(cifras_distintas)))
    secciones[TITULOS.index("Avisos de los datos"):TITULOS.index("Avisos de los datos")] = nuevas
    if copiadas or alteradas:  # entre "Avisos del boletín" y "Muestra para auditar"
        secciones.insert(-1, _seccion(TITULO_COPIAS, _seccion_copias(copiadas, alteradas, por_id)))
    if deducidos:  # justo antes de "Muestra para auditar"
        secciones.insert(-1, _seccion(
            TITULO_DEDUCIDOS,
            "El proveedor sale del titular o la apertura de la nota (`tipo_fuente` deducido), no "
            "de una frase que lo diga. Abre cada URL; para rechazar uno, dilo en el PR.\n\n"
            + _lista([_deducido(d, por_id) for d in deducidos], tope_revision, ""),
            len(deducidos)))
    if candidatos:  # junto a los deducidos, antes de "Muestra para auditar"
        secciones.insert(-1, _seccion(
            TITULO_CANDIDATOS,
            "Filas `candidato`: la dueña ordenó en el chat escribirlas; hay cita literal y URL de "
            "una fuente que nombra al proveedor, pero las reglas mecánicas no la confirman. Cuentan "
            "en la cobertura (≈). Abre cada URL; para rechazar una, dilo en el PR.\n\n"
            + _lista([_candidato(d, por_id) for d in candidatos], tope_revision, ""),
            len(candidatos)))
    return (f"# Resumen de la corrida {hoy.isoformat()}\n\n" + "\n".join(secciones)
            + f"\n{len(pendientes)} pendientes por investigar\n")


def texto_alerta(errores: list[str], hoy: date) -> str:
    """Texto del Issue `alerta-dashboard`: los errores, uno por línea."""
    lista = "\n".join(f"- {e}" for e in errores)
    return (f"# Alerta del dashboard: la corrida del {hoy.isoformat()} no generó nada\n\n"
            "El pipeline encontró errores en los datos de entrada y **no actualizó el "
            "dashboard** (HTML, estado, pendientes ni resumen): el dashboard anterior sigue "
            "vigente. Lo único que pudo cambiar es `datos/registro_ministerio.csv`, que se "
            "rehace desde el PDF de `entrada/ministerio/`.\n\n"
            f"## {TITULOS_ALERTA[0]}\n\n{lista}\n\n"
            f"## {TITULOS_ALERTA[1]}\n\n"
            "1. Corrige el archivo que indica cada error (el CSV de `entrada/` o un CSV de "
            "`datos/`).\n"
            "2. Súbelo de nuevo: la Action vuelve a correr sola.\n"
            "3. Cuando la corrida termine bien, cierra este Issue.\n")
