"""pendientes.json: lo único que Claude ve para investigar proveedores de batería."""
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


def generar_pendientes(regs: list[Registro], datos: list[Dato], cmp: dict, hoy: date,
                       umbral_mwh: float = 100) -> list[dict]:
    """Proyectos con almacenamiento a investigar este mes, uno por id, `mwh` descendente.

    Un id con varios motivos conserva el primero en el orden
    nuevo, cambio_estado, sin_dato_vencido, sin_proveedor_grande. Quedan fuera los retirados, los
    posibles renombres aún sin resolver (según `regs`), los que ya tienen batería confirmada
    (pública o interna) y los `sin_dato` de batería con revisión futura.
    """
    por_id = {r.id: r for r in regs}
    bateria = [d for d in datos if d.campo == CAMPO_PREGUNTA]
    vencidos_ids = {id(d) for d in vencidos(bateria, hoy)}
    confirmados = {d.id_proyecto for d in bateria if d.estado == "confirmado"}
    sin_dato = {d.id_proyecto for d in bateria if d.estado == "sin_dato"}
    vigentes = {d.id_proyecto for d in bateria
                if d.estado == "sin_dato" and id(d) not in vencidos_ids}
    nuevos = set(cmp["nuevos"])
    cambiaron = {c["id"] for c in cmp["cambios_estado"]}

    items = []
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
        items.append({"id": r.id, "nombre": r.nombre, "titular": r.titular, "mwh": r.mwh,
                      "region": r.region, "motivo": motivo})
    items.sort(key=lambda i: (-(i["mwh"] or 0), i["id"]))
    return items
