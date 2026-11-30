"""Datos de proveedores (batería, EPC, BoP), panel BYD interno, precedencia y vigencia."""
import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from acera.identidad import Registro
from acera.normalizar import Alias, normalizar
from acera.numeros import parse_numero

COLUMNAS_PROVEEDORES = ("id_proyecto", "campo", "valor", "fuente_url", "tipo_fuente", "fecha",
                        "estado", "revisar_desde", "cita", "fecha_fuente")
COLUMNAS_BYD = ("proyecto", "titular", "rol", "MWh_BYD", "estado", "nota")
CAMPOS = ("bateria", "epc", "bop")
ESTADOS = ("confirmado", "sin_dato")
ROL_A_CAMPO = {"proveedor_baterias": "bateria", "epc": "epc"}
RANGO = {"oficial": 3, "empresa": 2, "prensa": 1, "inferencia": 0}
RANGO_INTERNO = 4  # por encima de toda fuente pública; solo cuenta con con_interno=True
TIPOS_FUENTE = (*RANGO, "interno")
PROVEEDOR_INTERNO = "BYD"  # byd_interno.csv es la lista de BYD: el valor es siempre BYD
DIAS_REVISION = 90


@dataclass
class Dato:
    id_proyecto: str
    campo: str  # bateria | epc | bop
    valor: str
    fuente_url: str  # una inferencia puede llevar varias URL separadas por espacio
    tipo_fuente: str  # oficial | empresa | prensa | inferencia | interno
    fecha: str  # AAAA-MM-DD, día en que se registró
    estado: str  # confirmado | sin_dato
    revisar_desde: str  # AAAA-MM-DD; solo para sin_dato
    cita: str  # frase literal de la fuente (en interno: la nota)
    fecha_fuente: str  # fecha de publicación de la fuente; "" si no se conoce
    interno: bool = False
    mwh_byd: float | None = None  # solo filas internas, desde MWh_BYD


def _leer(ruta: Path, columnas: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        lector = csv.DictReader(f)
        faltantes = [c for c in columnas if c not in (lector.fieldnames or [])]
        if faltantes:
            raise ValueError(f"{Path(ruta).name}: columnas faltantes: {', '.join(faltantes)}")
        return [(n, {c: (r[c] or "").strip() for c in columnas})
                for n, r in enumerate(lector, start=2)]


def _fecha_valida(texto: str) -> bool:
    """Solo AAAA-MM-DD exacto: fromisoformat acepta también 20261001 y 2026-W40-3, y las
    fechas se comparan como texto en resolver, donde esas formas darían un ganador erróneo."""
    try:
        return date.fromisoformat(texto).isoformat() == texto
    except ValueError:
        return False


def cargar_proveedores(ruta: Path) -> list[Dato]:
    ruta = Path(ruta)
    datos = []
    for n, r in _leer(ruta, COLUMNAS_PROVEEDORES):
        def error(msg: str) -> ValueError:
            return ValueError(f"{ruta.name} fila {n}: {msg}")

        if r["campo"] not in CAMPOS:
            raise error(f"campo {r['campo']!r} inválido (válidos: {', '.join(CAMPOS)})")
        if r["estado"] not in ESTADOS:
            raise error(f"estado {r['estado']!r} inválido (válidos: {', '.join(ESTADOS)})")
        if r["tipo_fuente"] and r["tipo_fuente"] not in TIPOS_FUENTE:
            raise error(f"tipo_fuente {r['tipo_fuente']!r} inválido "
                        f"(válidos: {', '.join(TIPOS_FUENTE)})")
        for col in ("fecha", "revisar_desde", "fecha_fuente"):
            if r[col] and not _fecha_valida(r[col]):
                raise error(f"{col} {r[col]!r} no es AAAA-MM-DD")
        interno = r["tipo_fuente"] == "interno"
        if r["estado"] == "confirmado":
            if not r["valor"]:
                raise error("confirmado sin valor")
            if not r["fuente_url"]:
                raise error("confirmado sin fuente_url")
            if not r["tipo_fuente"]:
                raise error("confirmado sin tipo_fuente")
            if not interno and not r["cita"]:
                raise error("confirmado público sin cita")
        datos.append(Dato(**{c: r[c] for c in COLUMNAS_PROVEEDORES}, interno=interno))
    return datos


def _claves(nombre: str, titular: str, alias: Alias) -> tuple[str, str]:
    return (normalizar(alias.canonico("proyecto", nombre)),
            normalizar(alias.canonico("titular", titular)) if titular else "")


def asociar_byd(ruta: Path, regs: list[Registro],
                alias: Alias) -> tuple[list[Dato], list[dict]]:
    """Asocia byd_interno.csv a proyectos por nombre normalizado (+ titular si viene).

    Solo se asocia con exactamente una coincidencia y que no esté retirada: cero o varias
    coincidencias, o una única coincidencia retirada, dejan la fila en "sin asociar" y no
    producen Dato (no se adivina). Se compara contra todos los registros, retirados incluidos,
    para que un retirado homónimo de uno vigente cuente como ambigüedad. Las claves de los
    registros se recalculan con los alias vigentes.
    """
    ruta = Path(ruta)
    claves = {r.id: _claves(r.nombre, r.titular, alias) for r in regs}
    datos: list[Dato] = []
    sin_asociar: list[dict] = []
    for n, r in _leer(ruta, COLUMNAS_BYD):
        def error(msg: str) -> ValueError:
            return ValueError(f"{ruta.name} fila {n}: {msg}")

        campo = ROL_A_CAMPO.get(r["rol"])
        if campo is None:
            raise error(f"rol {r['rol']!r} inválido (válidos: {', '.join(ROL_A_CAMPO)})")
        estado = r["estado"] or "confirmado"
        if estado not in ESTADOS:
            raise error(f"estado {estado!r} inválido (válidos: {', '.join(ESTADOS)})")
        mwh_byd = parse_numero(r["MWh_BYD"])
        if r["MWh_BYD"] and mwh_byd is None:
            raise error(f"MWh_BYD {r['MWh_BYD']!r} no es un número")

        nombre, titular = _claves(r["proyecto"], r["titular"], alias)
        candidatos = [g for g in regs
                      if claves[g.id][0] == nombre and (not titular or claves[g.id][1] == titular)]
        if len(candidatos) == 1 and not candidatos[0].retirado:
            datos.append(Dato(
                id_proyecto=candidatos[0].id, campo=campo, valor=PROVEEDOR_INTERNO,
                fuente_url="", tipo_fuente="interno", fecha="", estado=estado,
                revisar_desde="", cita=r["nota"], fecha_fuente="", interno=True,
                mwh_byd=mwh_byd))
            continue
        motivo = ("sin_coincidencia" if not candidatos
                  else "ambiguo" if len(candidatos) > 1 else "retirado")
        sin_asociar.append({**r, "fila": n, "motivo": motivo,
                            "candidatos": sorted(g.id for g in candidatos)})
    return datos, sin_asociar


def _rango(d: Dato) -> int:
    return RANGO_INTERNO if d.interno else RANGO[d.tipo_fuente]


def _discrepancia(ganador: Dato, confirmados: list[Dato]) -> dict | None:
    # Una inferencia no es una fuente que se contradiga: ni gana ni genera discrepancia.
    fuentes = [d for d in confirmados if d.tipo_fuente != "inferencia"]
    if ganador not in fuentes:
        return None
    otros = [d for d in fuentes
             if d is not ganador and normalizar(d.valor) != normalizar(ganador.valor)]
    if not otros:
        return None
    otros.sort(key=_rango, reverse=True)
    urls = list(dict.fromkeys(d.fuente_url for d in (ganador, *otros) if d.fuente_url))
    return {"id_proyecto": ganador.id_proyecto, "campo": ganador.campo,
            "ganador": ganador, "otros": otros, "urls": urls}


def resolver(datos: list[Dato],
             con_interno: bool) -> tuple[dict[tuple[str, str], Dato], list[dict]]:
    """Un dato vigente por (id_proyecto, campo) y las discrepancias entre fuentes.

    Gana la mayor clase (interno solo con con_interno=True, luego oficial > empresa > prensa
    > inferencia); a igual clase, la fuente más reciente (fecha_fuente, luego fecha, luego la
    última fila). Un confirmado siempre gana a un sin_dato; si solo hay sin_dato, queda el más
    reciente. Sin con_interno las filas internas se ignoran por completo. Cada discrepancia es
    {id_proyecto, campo, ganador: Dato, otros: [Dato con otro valor], urls: [ganador primero]}.
    """
    grupos: dict[tuple[str, str], list[Dato]] = {}
    for d in datos:
        if con_interno or not d.interno:
            grupos.setdefault((d.id_proyecto, d.campo), []).append(d)

    vigentes: dict[tuple[str, str], Dato] = {}
    discrepancias: list[dict] = []
    for clave, grupo in grupos.items():
        confirmados = [d for d in grupo if d.estado == "confirmado"]
        if confirmados:
            ganador = max(enumerate(confirmados),
                          key=lambda p: (_rango(p[1]), p[1].fecha_fuente, p[1].fecha, p[0]))[1]
            disc = _discrepancia(ganador, confirmados)
            if disc:
                discrepancias.append(disc)
        else:
            ganador = max(enumerate(grupo), key=lambda p: (p[1].fecha, p[0]))[1]
        vigentes[clave] = ganador
    return vigentes, discrepancias


def calcular_revisar_desde(fecha: date, dias: int = DIAS_REVISION) -> date:
    return fecha + timedelta(days=dias)


def vencidos(datos: list[Dato], hoy: date) -> list[Dato]:
    """sin_dato a revisar: `revisar_desde <= hoy` (inclusive) o `revisar_desde` vacío.

    Una fecha de revisión vacía significa "revisar ya" (si no, el proyecto quedaría oculto para
    siempre). Los confirmados nunca. `hoy` se inyecta; nunca date.today().
    """
    return [d for d in datos
            if d.estado == "sin_dato"
            and (not d.revisar_desde or date.fromisoformat(d.revisar_desde) <= hoy)]
