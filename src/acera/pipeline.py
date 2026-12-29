"""Flujo mensual: lee las entradas, valida, calcula y escribe todo de una vez.

Nada se escribe en el repo hasta que cada salida existe: se construye en un directorio temporal
dentro de la raíz y se mueve al final (`_publicar`). Un error esperado de datos se informa con
`ErrorDatos`; el CLI lo convierte en la alerta y el código de salida 1.
"""
import filecmp
import hashlib
import json
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from acera import capacidades, cruces, registro
from acera.boletin import (actualizar_matriz, actualizar_potencia, ultima_potencia,
                           ultimo_valor)
from acera.comparar import comparar
from acera.generadoras import cargar_generadoras, cargar_reglas
from acera.asociacion import cargar_reglas as cargar_reglas_asoc
from acera.datos import Dato, asociar_byd, cargar_avisos, resolver
from acera.entradas import (NOMBRE_CSV, Entradas, ErrorDatos, o_error, preparar, totales)
from acera.entradas import validar_entrada as _validar_entradas
from acera.fuentes import errores_copias, filas_con_copia
from acera.identidad import Registro, asignar_ids, escribir_estado, leer_estado
from acera.pendientes import generar_pendientes
from acera.render import canonizar_datos, construir_datos, hash_entradas, render_html
from acera.resumen import md, resumen_pr

__all__ = ["ErrorDatos", "Resultado", "procesar", "renderizar", "validar_entrada"]

HTML = "dashboard.html"
HTML_SIN_INTERNO = "dashboard_sin_interno.html"
TMP_PREFIJO = ".acera-tmp-"


def validar_entrada(raiz: Path, base_diff: Path | None = None) -> list[str]:
    """Errores de las entradas y de `datos/fuentes/` (copias inválidas o sobre el tope mensual).
    Lo de las copias se comprueba solo aquí (lo corre `validar`): `procesar` y `render` siguen
    adelante y el resumen del PR avisa de la copia inválida."""
    return _validar_entradas(raiz, base_diff) + errores_copias(Path(raiz))


@dataclass
class Resultado:
    mensaje: str
    sin_cambios: bool = False


def _hash_guardado(estado: Path) -> str | None:
    ruta = estado / "entradas.sha256"
    return ruta.read_text(encoding="utf-8").strip() if ruta.is_file() else None


def _sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _sin_cambios(raiz: Path) -> bool:
    """El CSV es idéntico al último aprobado (historial más reciente) y el resto de las
    entradas no cambió desde la última corrida (hash guardado en estado/)."""
    csv_actual = raiz / "entrada" / NOMBRE_CSV
    historial = sorted(raiz.glob(f"historial/*/{NOMBRE_CSV}"), key=lambda p: p.parent.name)
    if not csv_actual.is_file() or not historial:
        return False
    return (_hash_guardado(raiz / "estado") == hash_entradas(raiz)
            and _sha256(csv_actual) == _sha256(historial[-1]))


def _escribir(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")


def _actualizar_matriz(raiz: Path, tmp: Path) -> tuple[dict | None, list[str]]:
    """Generación BESS (`matriz_energia.csv`) y potencia instalada (`matriz_potencia.csv`) de los
    boletines. Devuelve {"periodo", "gwh_bess", "pct_electricidad", "potencia"} con solo lo que
    existe (la potencia es el dict de `boletin.ultima_potencia`), o None si no hay nada."""
    avisos: list[str] = []
    resultado: dict = {}
    for nombre, actualizar, ultimo in (("matriz_energia.csv", actualizar_matriz, ultimo_valor),
                                       ("matriz_potencia.csv", actualizar_potencia, ultima_potencia)):
        destino = tmp / "datos" / nombre
        destino.parent.mkdir(parents=True, exist_ok=True)
        origen = raiz / "datos" / nombre
        if origen.is_file():
            shutil.copyfile(origen, destino)
        avisos += actualizar(raiz / "entrada" / "boletines", destino)
        valor = ultimo(destino)
        if valor and nombre == "matriz_energia.csv":
            resultado.update(valor)
        elif valor:
            resultado["potencia"] = valor
    return resultado or None, avisos


@dataclass
class Ensamble:
    html: str  # dashboard.html
    html_sin_interno: str
    internos: list[Dato]
    sin_asociar: list[dict]
    discrepancias: list[dict]  # las de la versión con interno (la más completa)


def _ensamblar(raiz: Path, ent: Entradas, regs: list[Registro], pares: dict[int, str],
               hoy: date, matriz: dict | None, plantilla: Path,
               aplicadas: list[capacidades.Correccion] = ()) -> Ensamble:
    """Las dos versiones del dashboard con la misma bandera `con_interno` en `resolver` y
    en `construir_datos`. `con_interno` solo es verdadero si alguna fila de BYD se asoció."""
    ruta_byd = raiz / "datos" / "byd_interno.csv"
    internos, sin_asociar = o_error(
        "datos/byd_interno.csv",
        lambda: asociar_byd(ruta_byd, regs, ent.alias) if ruta_byd.is_file() else ([], []))
    internos = canonizar_datos(internos, ent.alias)
    con_interno = bool(internos)
    reglas_grupo = o_error("datos/grupos_titular.csv",
                           lambda: cargar_reglas(raiz / "datos" / "grupos_titular.csv"))
    generadoras = o_error("datos/grupos_generadores.csv",
                          lambda: cargar_generadoras(raiz / "datos" / "grupos_generadores.csv"))
    reglas_asoc = o_error("datos/asociacion_bess.csv",
                          lambda: cargar_reglas_asoc(raiz / "datos" / "asociacion_bess.csv"))
    todos = ent.publicos + internos

    def variante(flag: bool) -> tuple[str, list[dict]]:
        resueltos, discrepancias = resolver(todos, flag)
        datos = construir_datos(
            ent.filas, regs, pares, resueltos, matriz, hoy, flag, config=ent.config,
            alias=ent.alias, correcciones=aplicadas, reglas_grupo=reglas_grupo, reglas_asoc=reglas_asoc,
            generadoras=generadoras)
        return render_html(datos, plantilla), discrepancias

    try:
        html, discrepancias = variante(con_interno)
        html_sin = variante(False)[0] if con_interno else html
    except (ValueError, OSError) as e:
        raise ErrorDatos([f"No se pudo generar el dashboard: {e}"]) from e
    return Ensamble(html, html_sin, internos, sin_asociar, discrepancias)


MARCA = Path("estado") / "entradas.sha256"


def _publicar(tmp: Path, raiz: Path) -> None:
    """Mueve a la raíz cada archivo construido en tmp (mismo árbol), sin tocar los idénticos.

    `estado/entradas.sha256` es la marca de que la publicación terminó: se borra antes de mover
    nada y se mueve al final. Si algo falla a medias la marca no existe y `render` y
    `procesar --solo-si-cambio` reconstruyen en vez de dar la corrida por completa.
    """
    try:
        (raiz / MARCA).unlink(missing_ok=True)
        for origen in sorted(p for p in tmp.rglob("*") if p.is_file()):
            rel = origen.relative_to(tmp)
            destino = raiz / rel
            if rel == MARCA or (destino.is_file() and filecmp.cmp(origen, destino, shallow=False)):
                continue
            destino.parent.mkdir(parents=True, exist_ok=True)
            origen.replace(destino)
        if (tmp / MARCA).is_file():
            (tmp / MARCA).replace(raiz / MARCA)
    except OSError as e:
        raise ErrorDatos([f"Falló la publicación de resultados: {e}. "
                          "Vuelve a ejecutar `procesar`."]) from e


def _historial_del_csv(raiz: Path) -> Path | None:
    """Carpeta más reciente de historial/ cuyo CSV es el de entrada/ (la de la corrida del PR)."""
    csv_actual = raiz / "entrada" / NOMBRE_CSV
    if not csv_actual.is_file():
        return None
    huella = _sha256(csv_actual)
    for carpeta in sorted(raiz.glob("historial/*"), reverse=True):
        copia = carpeta / NOMBRE_CSV
        if copia.is_file() and _sha256(copia) == huella:
            return carpeta
    return None


def _a_ids_finales(cmp: dict, pares_diff: dict[int, str], pares: dict[int, str]) -> dict:
    """`comparar` numera con los previos de --base-diff; el estado usa los de --base-ids.
    Traduce cada id de la comparación al id definitivo del mismo proyecto (misma fila)."""
    a_final = {pares_diff[n]: pares[n] for n in pares_diff}

    def t(id_: str) -> str:
        return a_final.get(id_, id_)

    return {
        "nuevos": sorted(t(i) for i in cmp["nuevos"]),
        "retirados": [t(i) for i in cmp["retirados"]],
        "cambios_estado": [{**c, "id": t(c["id"])} for c in cmp["cambios_estado"]],
        "posibles_renombres": [{"retirado": r["retirado"], "nuevo": t(r["nuevo"])}
                               for r in cmp["posibles_renombres"]],
    }


def _estado(dir: Path) -> list[Registro]:
    return o_error("estado/proyectos.csv", lambda: leer_estado(dir))


def procesar(raiz: Path, hoy: date, *, plantilla: Path, base_diff: Path | None = None,
             base_ids: Path | None = None, solo_si_cambio: bool = False) -> Resultado:
    raiz = Path(raiz)
    base_diff = Path(base_diff) if base_diff else raiz / "estado"
    base_ids = Path(base_ids) if base_ids else raiz / "estado"
    if solo_si_cambio and _sin_cambios(raiz):
        return Resultado("Sin cambios", sin_cambios=True)
    ent, errores = preparar(raiz, base_diff)
    if errores:
        raise ErrorDatos(errores)
    previos_diff, previos_ids = _estado(base_diff), _estado(base_ids)

    tmp = Path(tempfile.mkdtemp(prefix=TMP_PREFIJO, dir=raiz))
    try:
        try:
            resultado = _construir(raiz, tmp, ent, hoy, plantilla, previos_diff, previos_ids,
                                   base_diff)
        except ValueError as e:  # p. ej. una región que los alias no resuelven
            raise ErrorDatos([str(e)]) from e
        _publicar(tmp, raiz)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return resultado


def _comparacion(ent: Entradas, previos_diff: list[Registro],
                 previos_ids: list[Registro]) -> tuple[list[Registro], dict[int, str], dict, list[str]]:
    """(regs, pares, cmp, revividos): ids de `previos_ids`; la comparación, contra `previos_diff`."""
    filas, alias = ent.filas, ent.alias
    regs, pares = asignar_ids(filas, previos_ids, alias)
    cmp_diff = comparar(filas, previos_diff, alias)
    pares_diff = asignar_ids(filas, previos_diff, alias)[1]
    cmp = _a_ids_finales(cmp_diff, pares_diff, pares)
    retirados_antes = {r.id for r in previos_diff if r.retirado}
    a_final = {pares_diff[n]: pares[n] for n in pares_diff}
    revividos = sorted(a_final[i] for i in retirados_antes & set(pares_diff.values()))
    return regs, pares, cmp, revividos


def _corregir(raiz: Path, ent: Entradas, regs: list[Registro], pares: dict[int, str]
              ) -> tuple[Entradas, list[Registro], list[capacidades.Correccion],
                         list[capacidades.Correccion]]:
    """(entradas, regs, aplicadas, obsoletas) con el MWh corregido de `datos/correcciones_mwh.csv`.

    Va justo después de `_comparacion`: los ids nacen ahí y la corrección se busca por id. `pares`
    es el mismo `fila -> id` (número de línea del CSV) que usa `_ensamblar`. Lo corregido lo ven el
    dashboard, los pendientes y el resumen del PR. El CSV del mapa no se toca, y `estado/proyectos.csv`
    y `estado/resumen.json` se escriben CRUDOS (los regs y las filas de antes de corregir): con el
    MWh corregido en el estado, el mes siguiente `identidad` emparejaría por la firma exacta
    (tecnología, MW, MWh) y podría intercambiar los ids de dos filas con el mismo nombre, titular
    y región; y `_errores_csv` compara totales crudos contra crudos. `corregir-capacidad` lee del
    estado el `mwh_mapa`, que así es siempre el del mapa. Una corrección que se iba a aplicar y no
    pasa `validar_correccion` (factor, fuente_url, duración o cita) detiene la corrida."""
    correcciones = o_error("datos/correcciones_mwh.csv", lambda: capacidades.cargar(raiz))
    confirmadas = o_error("datos/capacidades_confirmadas.csv",
                          lambda: capacidades.cargar_confirmadas(raiz))
    filas, aplicadas, obsoletas = capacidades.aplicar(ent.filas, correcciones, pares)
    mw = {r.id: r.mw_alm for r in regs if not r.retirado}
    fallos = [f"datos/correcciones_mwh.csv ({c.id_proyecto}): {f}" for c in aplicadas
              for f in capacidades.validar_correccion(c, mw[c.id_proyecto], ent.config, confirmadas)]
    if fallos:
        raise ErrorDatos(fallos)
    return (replace(ent, filas=filas), capacidades.aplicar_a_registros(regs, aplicadas),
            aplicadas, obsoletas)


def _avisos_datos(ent: Entradas, regs: list[Registro]) -> list[str]:
    """Problemas que no detienen la corrida pero que la dueña debe ver en el PR: proyectos
    con un `Estado` que `config/pais.json` no conoce (no aparecen en el filtro del dashboard) y
    filas de `datos/proveedores.csv` cuyo `id_proyecto` no existe en el mapa."""
    avisos = []
    conocidos = set(ent.config["estados"])
    desconocidos = Counter(f.estado for f in ent.filas if f.estado not in conocidos)
    for estado, n in sorted(desconocidos.items()):
        avisos.append(f"Estado desconocido «{md(estado)}» en {n} proyecto(s) del CSV: no está en "
                      "`estados` de config/pais.json y esos proyectos no salen en el filtro "
                      "del dashboard.")
    ids = {r.id for r in regs}
    huerfanos = Counter(d.id_proyecto for d in ent.publicos if d.id_proyecto not in ids)
    for id_, n in sorted(huerfanos.items()):
        avisos.append(f"datos/proveedores.csv: {n} fila(s) con id_proyecto `{md(id_)}`, que no "
                      "existe en el mapa (ids mal escritos o proyecto desaparecido).")
    return avisos


DIAS_CRUCE_NUEVO = 45  # sin base de main: "nuevos" son los evaluados en los últimos 45 días


def _cruces_de_main(raiz: Path, base_diff: Path | None) -> list[cruces.Cruce] | None:
    """Los cruces del `datos/cruces.csv` de main (`base_diff` es su `estado/`), [] si main no tiene
    el archivo (o está dañado: todo cuenta como nuevo), o None si no hay una base aparte de la raíz
    (`base_diff` omitido o el propio `estado/`)."""
    if base_diff is None or Path(base_diff).resolve() == (raiz / "estado").resolve():
        return None
    try:
        return cruces.cargar(Path(base_diff).parent)
    except ValueError:
        return []


def _cruces_del_pr(raiz: Path, config: dict, regs_crudos: list[Registro], hoy: date,
                   base_diff: Path | None = None
                   ) -> tuple[list[cruces.Cruce], list[cruces.Cruce], list[tuple[cruces.Cruce, str]]]:
    """(nuevos, perdidos, cambiados) de `datos/cruces.csv` para el resumen del PR. Nuevos: los cruces que no
    están en el `datos/cruces.csv` de main (junto a `base_diff`); sin esa base, los evaluados en los
    últimos `DIAS_CRUCE_NUEVO` días respecto de `hoy`. No dependen del mes calendario: una resubida
    el mes siguiente a la rama abierta los lista igual. Perdidos: los que el registro y el mapa
    crudo de ahora ya no sostienen (`cruces.ya_no_se_sostienen`). Cambiados: los que siguen
    llevando al mismo proyecto pero con otra fuerza u otras anclas (`cruces.con_deriva`, p. ej. el
    MWh del mapa cambió), con el motivo; la deriva solo se informa, `validar` no la rechaza. No
    cambia ni borra nada del archivo. Un `cruces.csv`, `registro_ministerio.csv` o `grupos.csv` dañado detiene la corrida con
    un mensaje claro."""
    todos = o_error("datos/cruces.csv", lambda: cruces.cargar(raiz))
    if not todos:
        return [], [], []
    filas = o_error("datos/registro_ministerio.csv", lambda: registro.cargar(raiz))
    grupos = o_error("datos/grupos.csv", lambda: cruces.cargar_grupos(raiz))
    de_main = _cruces_de_main(raiz, base_diff)
    if de_main is None:
        desde = (hoy - timedelta(days=DIAS_CRUCE_NUEVO)).isoformat()
        nuevos = [c for c in todos if c.fecha >= desde]
    else:
        conocidos = {cruces._clave(c) for c in de_main}
        nuevos = [c for c in todos if cruces._clave(c) not in conocidos]
    return (nuevos, cruces.ya_no_se_sostienen(raiz, filas, regs_crudos, grupos, config),
            cruces.con_deriva(raiz, filas, regs_crudos, grupos, config))


def _capacidades_del_pr(raiz: Path, config: dict, regs: list[Registro],
                        hoy: date) -> tuple[list, list, list, list]:
    """(distintas, confirmadas correctas, confirmadas por corregir, cruzadas por dos filas) para
    "Capacidades distintas": el MWh del mapa YA CORREGIDO (`regs`, lo que devuelve `_corregir`)
    frente al último mes del registro (`capacidades.distintas`) y lo que la persona dueña confirmó en
    `datos/capacidades_confirmadas.csv` (`capacidades.separar_confirmadas`). Un proyecto corregido
    sale de la lista cuando el valor corregido ya coincide con el registro; un error de unidad sin
    corregir tampoco entra (lo cubren las sospechas). Un archivo dañado detiene la corrida con un
    mensaje claro."""
    filas = o_error("datos/registro_ministerio.csv", lambda: registro.cargar(raiz))
    confirmadas = o_error("datos/capacidades_confirmadas.csv",
                          lambda: capacidades.cargar_confirmadas(raiz))
    if not filas:
        return [], [], [], []
    grupos = o_error("datos/grupos.csv", lambda: cruces.cargar_grupos(raiz))
    distintas = capacidades.distintas(filas, regs, grupos, config, hoy)
    return (*capacidades.separar_confirmadas(distintas, confirmadas, config),
            capacidades.dos_filas(filas, regs, grupos, config, hoy))


def _pendientes_y_resumen(raiz: Path, ent: Entradas, ens: Ensamble, regs: list[Registro],
                          cmp: dict, revividos: list[str], avisos: list[str], hoy: date,
                          pares: dict[int, str], aplicadas: list[capacidades.Correccion],
                          obsoletas: list[capacidades.Correccion],
                          regs_crudos: list[Registro],
                          base_diff: Path | None = None) -> tuple[list[dict], str]:
    """`pendientes.json` y `docs/resumen-pr.md`; los comparten `procesar` y `render` para que
    lo que lee Claude y lo que ve la dueña salgan siempre de los mismos datos.

    Los pendientes se calculan SOLO con datos públicos (`ent.publicos`): los internos entran a
    `resolver` y `construir_datos`, pero no deciden qué se investiga.

    `ent` y `regs` ya traen el MWh corregido (`_corregir`); `pares` es `fila -> id`, y `aplicadas`
    y `obsoletas` son las correcciones de capacidad que sí y que ya no se aplican. `regs_crudos`
    es el mapa sin corregir: con él se re-evalúan los cruces de nombres (como al guardarlos). Los
    MWh de `regs` (ya corregidos) son los que se comparan con el registro del Ministerio.
    """
    umbral = ent.config["umbral_mwh"]
    pendientes = generar_pendientes(regs, ent.publicos, cmp, hoy, umbral,
                                    orden_estados=ent.config["estados"])
    copiadas, alteradas = filas_con_copia(raiz, ent.publicos)
    cruces_nuevos, cruces_perdidos, cruces_cambiados = _cruces_del_pr(raiz, ent.config, regs_crudos, hoy, base_diff)
    distintas, confirmadas_ok, por_corregir, dos_filas = _capacidades_del_pr(
        raiz, ent.config, regs, hoy)
    cifras_distintas = o_error("datos/avisos_verificacion.csv", lambda: cargar_avisos(raiz))
    texto = resumen_pr(
        hoy, regs=regs, cmp=cmp, revividos=revividos, sin_asociar=ens.sin_asociar,
        discrepancias=ens.discrepancias, pendientes=pendientes, avisos=avisos,
        publicos=ent.publicos, totales=totales(ent.filas), umbral_mwh=umbral,
        avisos_datos=_avisos_datos(ent, regs) + capacidades.avisos(obsoletas, regs),
        copiadas=copiadas, copias_alteradas=alteradas, correcciones=aplicadas,
        correcciones_obsoletas=obsoletas,
        sospechas=capacidades.sospechas(ent.filas, pares, aplicadas, ent.config),
        cruces_nuevos=cruces_nuevos, cruces_perdidos=cruces_perdidos,
        cruces_cambiados=cruces_cambiados,
        capacidades_distintas=distintas, capacidades_confirmadas=confirmadas_ok,
        capacidades_por_corregir=por_corregir, capacidades_dos_filas=dos_filas,
        cifras_distintas=cifras_distintas,
        deducidos=[d for d in ent.publicos
                   if d.estado == "confirmado" and d.tipo_fuente == "deducido"],
        candidatos=[d for d in ent.publicos
                    if d.estado == "confirmado" and d.tipo_fuente == "candidato"])
    return pendientes, texto


def _construir(raiz: Path, tmp: Path, ent: Entradas, hoy: date, plantilla: Path,
               previos_diff: list[Registro], previos_ids: list[Registro],
               base_diff: Path | None = None) -> Resultado:
    filas = ent.filas
    regs, pares, cmp, revividos = _comparacion(ent, previos_diff, previos_ids)
    resumen = totales(filas)  # de las filas crudas: lo que compara `_errores_csv` el mes siguiente
    regs_crudos = regs  # estado/proyectos.csv se escribe crudo: ver `_corregir`
    ent, regs, aplicadas, obsoletas = _corregir(raiz, ent, regs, pares)

    matriz, avisos = _actualizar_matriz(raiz, tmp)
    avisos += registro.actualizar(raiz)[1]  # antes de ensamblar y de calcular el hash de entradas
    ens = _ensamblar(raiz, ent, regs, pares, hoy, matriz, plantilla, aplicadas)
    pendientes, texto_resumen = _pendientes_y_resumen(
        raiz, ent, ens, regs, cmp, revividos, avisos, hoy, pares, aplicadas, obsoletas,
        regs_crudos, base_diff)

    escribir_estado(tmp / "estado", regs_crudos)
    _escribir(tmp / "estado" / "resumen.json",
              json.dumps(resumen, allow_nan=False, indent=2) + "\n")
    _escribir(tmp / "estado" / "entradas.sha256", hash_entradas(raiz) + "\n")
    _escribir(tmp / "pendientes.json",
              json.dumps(pendientes, ensure_ascii=False, indent=2) + "\n")
    mes = tmp / "historial" / f"{hoy:%Y-%m}"
    mes.mkdir(parents=True)
    shutil.copyfile(raiz / "entrada" / NOMBRE_CSV, mes / NOMBRE_CSV)
    for destino in (tmp, mes):
        _escribir(destino / HTML, ens.html)
        _escribir(destino / HTML_SIN_INTERNO, ens.html_sin_interno)
    _escribir(tmp / "docs" / "resumen-pr.md", texto_resumen)

    lineas = [f"Procesado {hoy.isoformat()}: {len(filas)} proyectos "
              f"({len(cmp['nuevos'])} nuevos, {len(cmp['retirados'])} retirados, "
              f"{len(cmp['cambios_estado'])} cambios de estado).",
              f"{len(pendientes)} pendientes por investigar"]
    return Resultado("\n".join(lineas + [f"Aviso: {a}" for a in avisos]))


def renderizar(raiz: Path, hoy: date, *, plantilla: Path, base_diff: Path | None = None,
               base_ids: Path | None = None) -> Resultado:
    """Rehace los HTML, `pendientes.json` y `docs/resumen-pr.md` si cambiaron las entradas
    desde la última corrida; no recalcula ni cambia ids.

    Tras investigar (filas nuevas en `datos/proveedores.csv`) los pendientes, las discrepancias
    y la muestra de auditoría deben reflejarlas. `base_diff` es el `estado/` de main (contra el
    que se comparan los proyectos nuevos y los cambios de estado) y `base_ids` el de la rama;
    los defaults son los de `procesar`. Además actualiza `datos/matriz_energia.csv` (los
    boletines son una entrada), el hash guardado (solo si ya existía) y los dos HTML de la
    carpeta de historial/ cuyo CSV es el actual.
    """
    raiz = Path(raiz)
    base_diff = Path(base_diff) if base_diff else raiz / "estado"
    base_ids = Path(base_ids) if base_ids else raiz / "estado"
    huella = hash_entradas(raiz)
    if (_hash_guardado(raiz / "estado") == huella and (raiz / HTML).is_file()
            and (raiz / HTML_SIN_INTERNO).is_file() and (raiz / "pendientes.json").is_file()
            and (raiz / "docs" / "resumen-pr.md").is_file()):
        return Resultado("Sin cambios", sin_cambios=True)
    ent, errores = preparar(raiz, None)
    if errores:
        raise ErrorDatos(errores)
    previos = _estado(base_ids)
    if not previos:
        raise ErrorDatos(["No hay estado/proyectos.csv: ejecuta primero `procesar`."])
    previos_diff = _estado(base_diff)
    try:
        regs, pares, cmp, revividos = _comparacion(ent, previos_diff, previos)
    except ValueError as e:
        raise ErrorDatos([str(e)]) from e
    if {(r.id, r.retirado) for r in regs} != {(r.id, r.retirado) for r in previos}:
        raise ErrorDatos(["El CSV cambió desde la última corrida de `procesar` (hay proyectos "
                          "nuevos o retirados): ejecuta `procesar` para asignar los ids."])

    regs_crudos = regs
    ent, regs, aplicadas, obsoletas = _corregir(raiz, ent, regs, pares)
    marca_previa = _hash_guardado(raiz / "estado") is not None
    tmp = Path(tempfile.mkdtemp(prefix=TMP_PREFIJO, dir=raiz))
    try:
        matriz, avisos = _actualizar_matriz(raiz, tmp)
        try:
            avisos += registro.actualizar(raiz)[1]
        except ValueError as e:  # datos/registro_ministerio.csv dañado
            raise ErrorDatos([str(e)]) from e
        huella = hash_entradas(raiz)  # el registro pudo cambiar: el hash guardado es el final
        ens = _ensamblar(raiz, ent, regs, pares, hoy, matriz, plantilla, aplicadas)
        pendientes, texto_resumen = _pendientes_y_resumen(
            raiz, ent, ens, regs, cmp, revividos, avisos, hoy, pares, aplicadas, obsoletas,
            regs_crudos, base_diff)
        destinos = [tmp]
        carpeta = _historial_del_csv(raiz)
        if carpeta is not None:
            destinos.append(tmp / "historial" / carpeta.name)
        for destino in destinos:
            _escribir(destino / HTML, ens.html)
            _escribir(destino / HTML_SIN_INTERNO, ens.html_sin_interno)
        _escribir(tmp / "pendientes.json",
                  json.dumps(pendientes, ensure_ascii=False, indent=2) + "\n")
        _escribir(tmp / "docs" / "resumen-pr.md", texto_resumen)
        if marca_previa:  # sin marca (publicación interrumpida) render no da la corrida por hecha
            _escribir(tmp / MARCA, huella + "\n")
        _publicar(tmp, raiz)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return Resultado("\n".join(["Dashboard reconstruido."] + [f"Aviso: {a}" for a in avisos]))
