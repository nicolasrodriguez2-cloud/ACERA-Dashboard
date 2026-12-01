"""Comparación mes a mes y validación del CSV contra el resumen previo."""
from acera.identidad import Registro, asignar_ids, emparejar
from acera.lectura import Fila
from acera.normalizar import Alias


def comparar(filas: list[Fila], previos: list[Registro], alias: Alias) -> dict:
    em = emparejar(filas, previos, alias)
    registros, ids = asignar_ids(filas, previos, alias)
    retirados_ahora = {r.id for r in registros if r.retirado}
    estado_previo = {r.id: r.estado for r in previos}
    por_fila = {f.fila: f for f in filas}
    cambios = [
        {"id": id_, "de": estado_previo[id_], "a": por_fila[n].estado}
        for n, id_ in sorted(em.pares.items(), key=lambda p: p[1])
        if estado_previo[id_] != por_fila[n].estado
    ]
    return {
        "nuevos": sorted(ids[n] for n in em.nuevos),
        "retirados": list(em.retirados),
        "cambios_estado": cambios,
        "posibles_renombres": [
            {"retirado": r.posible_renombre_de, "nuevo": r.id}
            for r in registros
            if not r.retirado and r.posible_renombre_de in retirados_ahora],
    }


def validar(filas: list[Fila], resumen_previo: dict | None, tolerancia: float) -> list[str]:
    if not filas:
        return ["El CSV está vacío"]
    if resumen_previo is None:
        return []
    errores = []
    mwh = sum(f.mwh or 0 for f in filas if f.tiene_almacenamiento)
    for nombre, actual, previo in (
            ("proyectos", len(filas), resumen_previo["proyectos"]),
            ("MWh con almacenamiento", mwh, resumen_previo["mwh_alm"])):
        if abs(actual - previo) > tolerancia * previo:
            errores.append(
                f"Total de {nombre} fuera de ±{tolerancia:.0%} del mes anterior: "
                f"{actual:g} vs {previo:g}")
    if errores:
        errores[-1] += (" Si el salto es real (ACERA agregó o quitó muchos proyectos), sube "
                        "`tolerancia` en `config/pais.json` (por ejemplo 0.3) y vuelve a subir "
                        "el CSV.")
    return errores
