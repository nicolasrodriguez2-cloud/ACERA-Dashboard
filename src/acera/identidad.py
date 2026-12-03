"""Id persistente de proyecto y emparejamiento mes a mes."""
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path

from acera.lectura import Fila
from acera.normalizar import Alias, normalizar, normalizar_region

UMBRAL_RENOMBRE = 0.8
ARCHIVO_ESTADO = "proyectos.csv"
CAMPOS = ("id", "clave_url", "nombre", "titular", "nombre_norm", "titular_norm",
          "region", "tecnologia", "estado", "mw_alm", "mwh", "retirado",
          "posible_renombre_de")


@dataclass
class Registro:
    id: str
    clave_url: str  # Url SEIA solo si fue única en el mes en que se escribió; si no, ""
    nombre: str  # texto original, para mostrar
    titular: str  # texto original, para mostrar
    nombre_norm: str
    titular_norm: str
    region: str  # canónica (normalizar_region)
    tecnologia: str
    estado: str
    mw_alm: float | None
    mwh: float | None
    retirado: bool
    posible_renombre_de: str = ""  # id retirado que este proyecto podría haber renombrado


@dataclass
class Emparejamiento:
    pares: dict[int, str] = field(default_factory=dict)  # fila -> id
    nuevos: list[int] = field(default_factory=list)  # filas sin pareja
    retirados: list[str] = field(default_factory=list)  # ids sin pareja, antes vigentes
    posibles_renombres: list[tuple[str, int]] = field(default_factory=list)  # (id, fila)


def _num(v: float | None) -> str:
    return "" if v is None else repr(v)


def _opt(s: str) -> float | None:
    return float(s) if s else None


def leer_estado(dir: Path) -> list[Registro]:
    ruta = Path(dir) / ARCHIVO_ESTADO
    if not ruta.exists():
        return []
    with open(ruta, encoding="utf-8", newline="") as f:
        return [
            Registro(
                id=r["id"], clave_url=r["clave_url"], nombre=r["nombre"],
                titular=r["titular"], nombre_norm=r["nombre_norm"],
                titular_norm=r["titular_norm"], region=r["region"],
                tecnologia=r["tecnologia"], estado=r["estado"],
                mw_alm=_opt(r["mw_alm"]), mwh=_opt(r["mwh"]),
                retirado=r["retirado"] == "1",
                posible_renombre_de=r.get("posible_renombre_de") or "",
            )
            for r in csv.DictReader(f)
        ]


def escribir_estado(dir: Path, regs: list[Registro]) -> None:
    dir = Path(dir)
    dir.mkdir(parents=True, exist_ok=True)
    with open(dir / ARCHIVO_ESTADO, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(CAMPOS)
        for r in regs:
            w.writerow([r.id, r.clave_url, r.nombre, r.titular, r.nombre_norm,
                        r.titular_norm, r.region, r.tecnologia, r.estado,
                        _num(r.mw_alm), _num(r.mwh), "1" if r.retirado else "0",
                        r.posible_renombre_de])


def _claves(f: Fila, alias: Alias) -> tuple[str, str, str]:
    return (normalizar(alias.canonico("proyecto", f.nombre)),
            normalizar(alias.canonico("titular", f.titular)),
            normalizar_region(alias.canonico("region", f.region)))


def _distancia(f: Fila, r: Registro) -> float:
    """Diferencia relativa de (MW alm, MWh) entre una fila y un registro; None cuenta 0."""
    return sum(abs((x or 0) - (y or 0)) / max(abs(x or 0), abs(y or 0), 1)
               for x, y in ((f.mw_alm, r.mw_alm), (f.mwh, r.mwh)))


def _emparejar_grupos(filas_por_clave: dict, previos_por_clave: dict, filas: dict[int, Fila],
                      previos: dict[str, Registro], pares: dict[int, str]) -> None:
    """Empareja uno a uno dentro de cada grupo de clave igual.

    Primero las parejas con los mismos datos (tecnología, MW y MWh de almacenamiento).
    Lo que sobra se empareja por cercanía de (MW alm, MWh), la más cercana primero
    (voraz sobre todos los pares del grupo); empates por id menor y luego fila menor.
    Así un id no se traslada a otro proyecto cuando cambian las filas del grupo.
    Cada fila y cada id se usan una sola vez.
    """
    for clave, nums in filas_por_clave.items():
        ids = sorted(previos_por_clave.get(clave, ()))
        if not ids:
            continue
        libres = list(ids)
        pendientes = []
        for n in sorted(nums):
            f = filas[n]
            firma = (f.tecnologia, f.mw_alm, f.mwh)
            hallado = next((i for i in libres
                            if (previos[i].tecnologia, previos[i].mw_alm,
                                previos[i].mwh) == firma), None)
            if hallado is None:
                pendientes.append(n)
            else:
                libres.remove(hallado)
                pares[n] = hallado
        candidatos = sorted((_distancia(filas[n], previos[i]), i, n)
                            for n in pendientes for i in libres)
        for _, i, n in candidatos:
            if n not in pares and i in libres:
                libres.remove(i)
                pares[n] = i


def _norm_previo(r: Registro, alias: Alias) -> tuple[str, str]:
    """Claves de un registro previo con la tabla de alias vigente (no la de cuando se escribió)."""
    return (normalizar(alias.canonico("proyecto", r.nombre)),
            normalizar(alias.canonico("titular", r.titular)))


def emparejar(filas: list[Fila], previos: list[Registro], alias: Alias) -> Emparejamiento:
    por_fila = {f.fila: f for f in filas}
    por_id = {r.id: r for r in previos}
    claves = {f.fila: _claves(f, alias) for f in filas}
    norm_prev = {r.id: _norm_previo(r, alias) for r in previos}
    pares: dict[int, str] = {}

    # 1) Url SEIA, solo si aparece una vez este mes y una vez en el previo
    urls_hoy = Counter(f.url_seia for f in filas if f.url_seia)
    urls_antes = Counter(r.clave_url for r in previos if r.clave_url)
    id_por_url = {r.clave_url: r.id for r in previos if r.clave_url}
    for f in filas:
        u = f.url_seia
        if u and urls_hoy[u] == 1 and urls_antes[u] == 1:
            pares[f.fila] = id_por_url[u]

    def libres():
        usados = set(pares.values())
        return ([n for n in por_fila if n not in pares],
                [i for i in por_id if i not in usados])

    # 2) nombre + titular normalizados + región
    nums, ids = libres()
    g_filas, g_prev = defaultdict(list), defaultdict(list)
    for n in nums:
        g_filas[claves[n]].append(n)
    for i in ids:
        r = por_id[i]
        g_prev[(*norm_prev[i], r.region)].append(i)
    _emparejar_grupos(g_filas, g_prev, por_fila, por_id, pares)

    # 3) nombre normalizado + región + tecnología
    nums, ids = libres()
    g_filas, g_prev = defaultdict(list), defaultdict(list)
    for n in nums:
        g_filas[(claves[n][0], claves[n][2], por_fila[n].tecnologia)].append(n)
    for i in ids:
        r = por_id[i]
        g_prev[(norm_prev[i][0], r.region, r.tecnologia)].append(i)
    _emparejar_grupos(g_filas, g_prev, por_fila, por_id, pares)

    nuevos, sin_pareja = libres()
    retirados = [i for i in sin_pareja if not por_id[i].retirado]
    renombres = [
        (i, n)
        for i in sorted(retirados) for n in sorted(nuevos)
        if por_id[i].region == claves[n][2]
        and SequenceMatcher(None, norm_prev[i][0], claves[n][0]).ratio()
        >= UMBRAL_RENOMBRE
    ]
    return Emparejamiento(pares=pares, nuevos=sorted(nuevos), retirados=sorted(retirados),
                          posibles_renombres=renombres)


def _numero(id_: str) -> int:
    return int(id_[1:])


def _renombre(nuevo: Registro, previo: Registro | None, retirados: dict[str, Registro],
              alias: Alias) -> str:
    """Id retirado que `nuevo` podría haber renombrado ("" si ninguno).

    Un proyecto con pareja hereda la marca del mes anterior mientras ese id siga retirado;
    un proyecto sin pareja (nuevo) toma el retirado de su región con mayor similitud de nombre
    (>= UMBRAL_RENOMBRE; empates, id menor).
    """
    if previo is not None:
        return previo.posible_renombre_de if previo.posible_renombre_de in retirados else ""
    mejor, mejor_ratio = "", UMBRAL_RENOMBRE
    for i in sorted(retirados):
        r = retirados[i]
        if r.region != nuevo.region:
            continue
        ratio = SequenceMatcher(None, _norm_previo(r, alias)[0], nuevo.nombre_norm).ratio()
        if ratio >= mejor_ratio and (not mejor or ratio > mejor_ratio):
            mejor, mejor_ratio = i, ratio
    return mejor


def asignar_ids(filas: list[Fila], previos: list[Registro],
                alias: Alias) -> tuple[list[Registro], dict[int, str]]:
    em = emparejar(filas, previos, alias)
    claves = {f.fila: _claves(f, alias) for f in filas}
    ids = dict(em.pares)
    siguiente = max((_numero(r.id) for r in previos), default=0) + 1
    for n in sorted(em.nuevos, key=lambda n: (*claves[n], n)):
        ids[n] = f"P{siguiente:04d}"
        siguiente += 1

    urls = Counter(f.url_seia for f in filas if f.url_seia)
    registros = [
        Registro(
            id=ids[f.fila],
            clave_url=f.url_seia if f.url_seia and urls[f.url_seia] == 1 else "",
            nombre=f.nombre, titular=f.titular,
            nombre_norm=claves[f.fila][0], titular_norm=claves[f.fila][1],
            region=claves[f.fila][2], tecnologia=f.tecnologia, estado=f.estado,
            mw_alm=f.mw_alm, mwh=f.mwh, retirado=False,
        )
        for f in filas
    ]
    vigentes = set(ids.values())
    retirados = {r.id: r for r in previos if r.id not in vigentes}
    por_id = {r.id: r for r in previos}
    for r in registros:
        r.posible_renombre_de = _renombre(r, por_id.get(r.id), retirados, alias)
    registros += [replace(r, retirado=True) for r in retirados.values()]
    registros.sort(key=lambda r: r.id)
    return registros, ids
