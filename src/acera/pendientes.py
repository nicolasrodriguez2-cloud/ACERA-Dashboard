"""pendientes.json: lo único que Claude ve para investigar proveedores de batería."""
from collections.abc import Sequence
from datetime import date

from acera.datos import Dato, vencidos
from acera.identidad import Registro

CAMPO_PREGUNTA = "bateria"


def _tiene_almacenamiento(r: Registro) -> bool:
    return (r.mwh or 0) > 0 or (r.mw_alm or 0) > 0


def _renombre_pendiente(r: Registro, por_id: dict[str, Registro]) -> bool:
    """Marcado como posible renombre de un id que sigue retirado: no se reinvestiga."""
    previo = por_id.get(r.posible_renombre_de)
    return bool(r.posible_renombre_de) and previo is not None and previo.retirado


def generar_pendientes(regs: list[Registro], datos_publicos: list[Dato], cmp: dict, hoy: date,
                       umbral_mwh: float = 100, *,
                       orden_estados: Sequence[str] = ()) -> list[dict]:
    """Proyectos con almacenamiento a investigar este mes, uno por id.

    Orden: primero la etapa del proyecto según `orden_estados` (los que existen, como En
    Operación, antes que los tempranos; un estado que no está en la lista va al final), luego
    `mwh` descendente y luego id. Con `orden_estados` vacío todos tienen la misma etapa y solo
    cuentan `mwh` e id.

    `datos_publicos` son SOLO los datos públicos de `proveedores.csv`: un dato interno de BYD no
    cubre un proyecto (nunca recibiría proveedor público y `pendientes.json`, que es público,
    delataría con los proyectos que desaparecen el contenido de la lista interna). Si llega una
    fila interna, se ignora.

    Un id con varios motivos conserva el primero en el orden
    nuevo, cambio_estado, sin_dato_vencido, sin_proveedor_grande. Quedan fuera los retirados, los
    posibles renombres aún sin resolver (según `regs`), los que ya tienen batería pública
    confirmada y los `sin_dato` de batería con revisión futura.
    """
    por_id = {r.id: r for r in regs}
    bateria = [d for d in datos_publicos if d.campo == CAMPO_PREGUNTA and not d.interno]
    por_revisar = vencidos(bateria, hoy)
    confirmados = {d.id_proyecto for d in bateria if d.estado == "confirmado"}
    sin_dato = {d.id_proyecto for d in bateria if d.estado == "sin_dato"}
    vigentes = {d.id_proyecto for d in bateria
                if d.estado == "sin_dato" and d not in por_revisar}
    nuevos = set(cmp["nuevos"])
    cambiaron = {c["id"] for c in cmp["cambios_estado"]}

    rango = {e: k for k, e in enumerate(orden_estados)}
    items, claves = [], []
    for r in regs:
        if (r.retirado or not _tiene_almacenamiento(r) or _renombre_pendiente(r, por_id)
                or r.id in confirmados or r.id in vigentes):
            continue
        if r.id in nuevos:
            motivo = "nuevo"
        elif r.id in cambiaron:
            motivo = "cambio_estado"
        elif r.id in sin_dato:  # sin_dato sin ninguno vigente: todos vencidos
            motivo = "sin_dato_vencido"
        elif (r.mwh or 0) > 0 and r.mwh >= umbral_mwh:
            motivo = "sin_proveedor_grande"
        else:
            continue
        etapa = rango.get(r.estado, len(rango))
        claves.append((etapa, -(r.mwh or 0), r.id))
        items.append({"id": r.id, "nombre": r.nombre, "titular": r.titular, "mwh": r.mwh,
                      "region": r.region, "motivo": motivo})
    return [i for _, i in sorted(zip(claves, items), key=lambda par: par[0])]
