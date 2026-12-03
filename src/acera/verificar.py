"""Verifica que cada fila pública `confirmado` de proveedores.csv diga lo que su fuente dice.

Es la segunda defensa contra un dato falso (la primera es el protocolo de investigación). Todo
se ata a la `cita` y a su ventana de ±300 caracteres en la fuente, no a la página entera: la
cita debe aparecer, tener al menos 6 palabras, nombrar al proveedor y hablar del rol de la fila
(batería, EPC o BoP); el proyecto debe estar en la cita o su ventana (un nombre que es parte de
otro proyecto más largo no cuenta, y una cita que nombra a otro proyecto sin nombrar al
objetivo falla); las cifras de MW/MWh de la ventana no pueden contradecir al CSV, salvo que la cita misma nombre
al proyecto y quien llama pida `avisos`: entonces la diferencia es un aviso para la persona dueña y
no un fallo (decisión del 2026-12-02; ver `verificar_fila`). El titular
junto a la región solo cuenta con cifras coherentes y si no hay otro proyecto activo suyo en esa
región. Una fuente que no se puede descargar no se da por buena: queda "no verificable" y la
mira una persona. Única excepción: si la descarga falló porque robots.txt bloquea al descargador
(`Descarga.por_robots`) y existe una copia archivada válida (`datos/fuentes/`, ver `fuentes.py`),
se verifica la cita contra la copia con la misma lógica. Un 401/403/429 de la página, un error de
red o DNS, un 404 o 5xx, un tipo no soportado o un bucle nunca activan la copia; tampoco si la
descarga en vivo funcionó, y una copia inválida o con el texto alterado es un fallo.

Nombres comerciales: `datos/cruces.csv` (ver `cruces.py`) enlaza un nombre de la prensa con un
proyecto del mapa. Ese nombre vale como nombre del proyecto en `verificar_fila` solo para ese
proyecto (`nombres_extra`); nunca se agrega a los `conocidos` de los demás. Solo valen los cruces
que hoy re-evalúan al mismo proyecto (`cruces.vigentes`), no los guardados tal cual.

Correcciones de capacidad: las filas de `datos/correcciones_mwh.csv` se verifican igual que las de
proveedor (descarga en vivo, copia archivada solo si robots.txt bloquea): la cita aparece en la
fuente, nombra al proyecto (su nombre, un alias o un nombre comercial con cruce) y trae una cifra
de MWh igual al `mwh_corregido` (±`tolerancia_cifras`, con "1.300 MWh", "3,01 GWh"...). Una corrección
`oficial` cuya fuente es el reporte del Ministerio no se descarga: su cita debe ser una línea de
`datos/registro_ministerio.csv` del mes de la URL, con el MWh que se corrige y un cruce que hoy re-evalúa fuerte
entre esa línea y el proyecto.
"""
import math
import re
from urllib.parse import urlsplit
from collections import Counter
from dataclasses import replace
from datetime import date
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import TextIO

from acera import capacidades, cruces
from acera import registro as _registro
from acera.capacidades import Correccion
from acera.datos import (AvisoCifras, Dato, cargar_avisos, cargar_proveedores, cargar_rechazos,
                         guardar_avisos, rechazado)
from acera.entradas import ErrorDatos, o_error
from acera.fragmentos import Documento
from acera.fuentes import CopiaAlterada, leer_copia, ruta_copia
from acera.identidad import Registro, leer_estado
from acera.normalizar import Alias, clave_titular, normalizar
from acera.red import Descarga, Sesion, titular_de_markdown

TOLERANCIA = cruces.TOLERANCIA_CIFRAS  # `config["tolerancia_cifras"]`, ver `cruces.tolerancia_cifras`
CONTEXTO_CIFRAS = 300  # caracteres a cada lado de la cita que forman su ventana
MIN_PALABRAS_CITA = 6
MAX_CITA_DEDUCIDO = 400  # caracteres máximos de la cita de una fila deducido
TRAS_TITULAR = 300  # la cita deducida empieza a lo más tan lejos del fin del titular
ALCANCE_TITULAR = 2500  # la ventana deducida cae dentro de los primeros caracteres del texto
MIN_PALABRAS_TITULAR = 4
CARTERA_BASE = ("cartera", "portafolio", "portfolio", "proyectos", "projects", "plantas",
                "parques", "sistemas", "systems", "iniciativas", "sites")  # si la configuración no las trae, la comprobación sigue activa
PRODUCTOS_BATERIA_BASE = {"Sungrow": ("PowerTitan", "PowerStack"),
                          "Fluence": ("Gridstack", "Smartstack"), "Tesla": ("Megapack",),
                          "Wärtsilä": ("Quantum",)}
PROVEEDORES_BATERIA_BASE = ("CATL", "BYD", "LG", "Samsung SDI", "Hithium", "EVE", "REPT",
                            "Envision", "Trina Storage", "Fluence", "Tesla", "Sungrow", "Wärtsilä")
SISTEMAS_SOLO_EN_PLURAL = ("sistemas", "systems")  # cartera solo tras número o cuantificador
_CUANTIFICADOR = (r"(?:\d+|varios|varias|dos|tres|cuatro|cinco|seis|many|several|multiple|"
                  r"two|three|four|five|six)")
_ETIQUETA_PCS = re.compile(r"pcs|inverters?|inversor(?:es)?|power conversion", re.IGNORECASE)
CONTEXTO_PCS = 40  # caracteres antes de una cifra de MW donde se busca la etiqueta de PCS
MAX_CIFRAS_AVISO = 6  # cifras de la fuente que lista el aviso de cifras distintas

_NUMERO = r"(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
_UNIDAD = (r"(gwh|mwh|kwh|gw|mw|kw|megawatts?[\s-]*horas?|megavatios?[\s-]*horas?"
           r"|megawatts?|megavatios?)(?![a-z])")
_CIFRA = re.compile(rf"(?<![\w.,]){_NUMERO}\s*{_UNIDAD}", re.IGNORECASE)
_FACTOR = {"gwh": ("mwh", 1000.0), "mwh": ("mwh", 1.0), "kwh": ("mwh", 0.001),
           "gw": ("mw", 1000.0), "mw": ("mw", 1.0), "kw": ("mw", 0.001)}


def cita_en_texto(cita: str, texto: str) -> bool:
    """¿La cita está en el texto? Compara con `normalizar`: sin tildes, mayúsculas, puntuación
    ni diferencias de espacios o saltos de línea; solo palabras enteras."""
    return bool(Documento(texto).buscar(cita, min_largo=1))


def _numero(token: str) -> float:
    """"1.234" y "1,234" son mil doscientos treinta y cuatro; "1,5" y "1.5" son uno y medio."""
    if "." in token and "," in token:  # el último separador es el decimal
        k = max(token.rfind("."), token.rfind(","))
        return float(re.sub(r"[.,]", "", token[:k]) + "." + token[k + 1:])
    separador = "." if "." in token else "," if "," in token else ""
    if not separador:
        return float(token)
    partes = token.split(separador)
    if len(partes) > 2 or (len(partes[1]) == 3 and partes[0] != "0"):
        return float("".join(partes))
    return float(f"{partes[0]}.{partes[1]}")


def _etiqueta_pcs_antes(texto: str, pos: int) -> bool:
    """¿Una etiqueta de PCS/inversor está en los CONTEXTO_PCS caracteres antes de `pos`, sin una
    coma, punto y coma o punto de por medio (otra cifra distinta ya empezó)?"""
    antes = texto[max(0, pos - CONTEXTO_PCS):pos]
    antes = re.split(r"[,;]\s|\.\s", antes)[-1]
    return bool(_ETIQUETA_PCS.search(antes))


def _cifras(texto: str, sin_pcs: bool = False) -> list[tuple[str, float]]:
    """[(unidad, valor)] de las cifras con unidad de potencia (mw) o energía (mwh) del texto.

    Solo cuentan los números pegados a una unidad: los años y los porcentajes quedan fuera.
    """
    cifras = []
    for m in _CIFRA.finditer(texto):
        unidad = m.group(2).lower()
        if unidad.startswith("mega"):
            base, factor = ("mwh" if "hora" in unidad else "mw"), 1.0
        else:
            base, factor = _FACTOR[unidad]
        if sin_pcs and base == "mw" and _etiqueta_pcs_antes(texto, m.start()):
            continue
        cifras.append((base, _numero(m.group(1)) * factor))
    return cifras


def cifras_coinciden(texto: str, mw: float | None, mwh: float | None,
                     tolerancia: float = TOLERANCIA, *, todas: bool = False,
                     sin_pcs: bool = False) -> bool | None:
    """None si el texto no trae cifras de MW/MWh; True si alguna cae dentro de ±`tolerancia` de
    la del CSV (MW con MW, MWh con MWh); False si trae cifras y ninguna coincide. Con `todas`
    (la cita misma), además falla si CUALQUIER cifra con referencia en el CSV se aleja más de
    `tolerancia`: una cita no puede mezclar la cifra del proyecto con otra. Con `sin_pcs` se ignoran
    las cifras de MW etiquetadas como PCS/inversor justo antes (capacidad de conversión, no de
    batería); las de MWh siguen contando."""
    cifras = _cifras(texto, sin_pcs)
    if not cifras:
        return None
    referencia = {"mw": mw, "mwh": mwh}

    def cerca(u: str, v: float) -> bool:
        return bool(referencia[u]) and abs(v - referencia[u]) <= tolerancia * referencia[u] + 1e-9

    if todas and any(referencia[u] and not cerca(u, v) for u, v in cifras):
        return False
    return any(cerca(u, v) for u, v in cifras)


ROLES = {
    "bateria": ("bateria", "baterias", "battery", "batteries", "bess", "almacenamiento",
                "storage", "celdas", "cells", "ess", "energy storage system",
                "sistema de almacenamiento", "sistema de almacenamiento de energia"),
    "epc": ("epc", "ingenieria", "procura", "procurement", "construccion", "constructora",
            "contratista", "contractor", "construction", "construira", "construye"),
    "bop": ("bop", "balance of plant", "balance de planta", "obras civiles", "civil works",
            "balance de sistema"),
}
NO_ES_PISTA = ("en construccion", "under construction")  # estado del proyecto, no el rol


_ORDINALES = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}
_ORDINAL = r"(?P<n>iii|ii|iv|vi|v|[2-6])(?![a-z0-9])"
_SUFIJO = re.compile(rf"(?:(?:fase|etapa) )?{_ORDINAL}")  # lo que sigue a un nombre
_NOMBRE_CON_ORDINAL = re.compile(rf"(?P<base>.+?) (?:(?:fase|etapa) )?{_ORDINAL}$")


def _base_y_ordinal(nombre: str) -> tuple[str, int | None]:
    """("bess arica", 2) para "bess arica ii" o "bess arica fase 2"; (nombre, None) si no hay."""
    m = _NOMBRE_CON_ORDINAL.match(nombre)
    return (m["base"], _ORDINALES[m["n"]]) if m else (nombre, None)


def _nombres_en(doc: Documento, propios: Iterable[str],
                otros: Iterable[str]) -> tuple[list[tuple[int, int]], list[tuple[str, tuple[int, int]]]]:
    """Posiciones del proyecto objetivo (`propios`) y de otros proyectos conocidos en el texto.

    Gana el nombre más largo: una coincidencia contenida en otra más larga (del objetivo o de
    otro proyecto) no cuenta; así "Arica" dentro de "Arica II" no es una mención de "Arica".
    Un nombre del objetivo seguido de un ordinal (II, 2, fase 2...) tampoco cuenta si hay un
    proyecto conocido con esa misma base y ese ordinal ("Arica 2" cuando se conoce "Arica II"):
    es una mención de ese otro proyecto. Sin hermano conocido con ordinal, sigue siendo mención.
    """
    otros = [normalizar(o) for o in otros]
    todas = [(s, n, True) for n in propios for s in doc.buscar(n)]
    todas += [(s, n, False) for n in otros for s in doc.buscar(n)]
    largo = lambda s: s[1] - s[0]  # noqa: E731
    firmes = [(s, n, es) for s, n, es in todas
              if not any(o[0] <= s[0] and s[1] <= o[1] and largo(o) > largo(s)
                         for o, _, _ in todas)]
    objetivo = []
    ajenos = [(n, s) for s, n, es in firmes if not es]
    for s, n, es in firmes:
        if not es:
            continue
        sufijo = doc.tras(s[1], _SUFIJO)
        hermano = None
        if sufijo:
            ordinal = _ORDINALES[sufijo[0]["n"]]
            hermano = next((o for o in otros if _base_y_ordinal(o) == (normalizar(n), ordinal)),
                           None)
        if hermano:
            ajenos.append((hermano, (s[0], sufijo[1])))
        else:
            objetivo.append(s)
    return objetivo, ajenos


def _habla_del_rol(cita: str, campo: str, ocultar: list[tuple[int, int]],
                   doc_cita: Documento) -> bool:
    """¿La cita tiene alguna pista del rol `campo`? Se ignoran los nombres de proyectos y de
    proveedores (BESS, Storage...) y el estado "en construcción"."""
    letras = list(cita)
    spans = [*ocultar, *(s for n in NO_ES_PISTA for s in doc_cita.buscar(n, min_largo=1))]
    for ini, fin in spans:
        letras[ini:fin] = " " * (fin - ini)
    limpio = Documento("".join(letras))
    return any(limpio.menciona(pista, min_largo=2) for pista in ROLES[campo])


_PCS = ("pcs", "inversor", "inversores", "inverter", "inverters", "power conversion",
        "conversion system", "sistema de conversion")


def _habla_de_pcs(cita: str) -> bool:
    doc = Documento(cita)
    return any(doc.menciona(p, min_largo=2) for p in _PCS)


def _menciona_alguno(cita: str, nombres: Iterable[str]) -> str | None:
    doc = Documento(cita)
    return next((n for n in nombres if normalizar(n) and doc.menciona(n, min_largo=2)), None)


def _es_cartera(palabra: str, texto: str) -> bool:
    """¿`texto` dice la palabra de cartera? «sistemas»/«systems» solo si van tras un número o
    un cuantificador («3 sistemas», «varios sistemas», «several systems»)."""
    if normalizar(palabra) in SISTEMAS_SOLO_EN_PLURAL:
        return bool(re.search(rf"(?<!\w){_CUANTIFICADOR}\s+{normalizar(palabra)}(?!\w)",
                              normalizar(texto)))
    return Documento(texto).menciona(palabra, min_largo=1)


def _ventana(texto: str, ini: int, fin: int) -> str:
    return texto[max(0, ini - CONTEXTO_CIFRAS):fin + CONTEXTO_CIFRAS]


def proveedor_de_host(url: str, hosts: dict[str, str]) -> str | None:
    """Proveedor dueño del host de `url` (minúsculas, sin `www.`): el host es una clave de `hosts`
    o un subdominio suyo (`es.sungrowpower.com`); None si no. Un dominio parecido no cuenta."""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    host = host[4:] if host.startswith("www.") else host
    for k, v in hosts.items():
        k = k.lower()
        if host == k or host.endswith("." + k):
            return v
    return None


def verificar_fila(dato: Dato, texto_fuente: str, reg: Registro, alias: Alias, *,
                   conocidos: Iterable[str] = (), hermanos_en_region: int = 0,
                   nombres_extra: Iterable[str] = (),
                   tolerancia: float = TOLERANCIA,
                   avisos: list[str] | None = None,
                   proveedor_del_host: str | None = None,
                   productos_bateria: dict[str, Iterable[str]] | None = None,
                   proveedores_bateria: Iterable[str] = ()) -> list[str]:
    """Fallos de una fila pública confirmada frente al texto de su fuente (vacía si pasa).

    Cada comprobación va atada a la cita, no a la página entera (una página con varios
    proyectos y proveedores no puede confirmar nada por sí sola):
    - la cita tiene al menos MIN_PALABRAS_CITA palabras y aparece en la fuente;
    - la cita nombra al proveedor (o a un alias suyo);
    - el proyecto (nombre, alias o `nombres_extra`: los nombres comerciales con cruce en
      `datos/cruces.csv`, solo los de este proyecto) está en la cita o en sus ±300 caracteres; el
      titular junto a la región solo cuenta si además las cifras de esa ventana coinciden con las
      del proyecto;
    - las cifras de MW/MWh de esa ventana no contradicen al CSV (sin cifras no bloquea).
    Si se pasa `avisos` y el proyecto está nombrado DENTRO de la cita (su nombre, un alias o un
    nombre comercial), la diferencia de cifras no es un fallo: se agrega a `avisos` ("cifras de la
    fuente (...) distintas de las del mapa (...)") para que la persona dueña la revise. Si el
    proyecto solo se identifica por la ventana o por el titular con la región, o si no se pasa
    `avisos` (None), las cifras distintas siguen siendo un fallo; los demás fallos no cambian.
    Si la cita aparece varias veces, basta una aparición cuya ventana cumpla lo anterior.
    Página propia del proveedor: si `proveedor_del_host` es el proveedor del `valor`, la fila es
    `empresa` y el campo es `bateria`, la cita no necesita nombrar al proveedor, pero sí nombrar
    al proyecto y traer cifras MW/MWh dentro de la tolerancia (obligatorias; los MW etiquetados como
    PCS/inversor se ignoran, los MWh no). Si la cita habla de PCS/inversores, debe traer además un
    producto de batería del proveedor del host (`productos_bateria`); nombrar a otro proveedor de
    baterías (`proveedores_bateria`) la invalida.
    Las filas internas y las sin_dato no se verifican.
    """
    if dato.interno or dato.tipo_fuente == "interno" or dato.estado != "confirmado":
        return []
    fallos = []
    if len(dato.cita.split()) < MIN_PALABRAS_CITA:
        fallos.append(f"la cita tiene menos de {MIN_PALABRAS_CITA} palabras")

    cita = Documento(dato.cita)
    proveedor = {dato.valor, *alias.equivalentes("proveedor", dato.valor)}
    spans_proveedor = [s for p in proveedor for s in cita.buscar(p, min_largo=2)]
    propia = (dato.tipo_fuente == "empresa" and dato.campo == "bateria"
              and bool(proveedor_del_host)
              and normalizar(dato.valor) == normalizar(proveedor_del_host))
    if not spans_proveedor and not propia:
        fallos.append(f"la cita no nombra al proveedor {dato.valor}")

    proyecto = {reg.nombre, *alias.equivalentes("proyecto", reg.nombre), *nombres_extra}
    propias = {normalizar(n) for n in proyecto}
    otros = sorted({normalizar(c) for c in conocidos} - propias - {""})
    en_cita, otros_en_cita = _nombres_en(cita, proyecto, otros)
    if otros_en_cita and not en_cita:
        fallos.append(f"la cita nombra otro proyecto: {otros_en_cita[0][0]}")
    if propia:
        if not en_cita:
            fallos.append(f"página del proveedor: la cita debe nombrar al proyecto {reg.nombre}")
        if otros_en_cita and en_cita:
            fallos.append(f"la cita nombra otro proyecto: {otros_en_cita[0][0]}")
        en_cifras = cifras_coinciden(dato.cita, reg.mw_alm, reg.mwh, tolerancia, todas=True,
                                       sin_pcs=True)
        if en_cifras is None:
            fallos.append("cifras obligatorias: la cita de la página del proveedor debe traer "
                          "cifras de MW/MWh")
        elif en_cifras is False:
            fallos.append(f"las cifras de la cita ({_texto_cifras(dato.cita)}) no coinciden "
                          f"(±{tolerancia:.0%}) con las del proyecto "
                          f"({reg.mw_alm or 'sin dato'} MW, {reg.mwh or 'sin dato'} MWh)")
    if propia:
        productos = (productos_bateria or PRODUCTOS_BATERIA_BASE).get(
            next((k for k in (productos_bateria or PRODUCTOS_BATERIA_BASE)
                  if normalizar(k) == normalizar(proveedor_del_host or "")), ""), ())
        if _habla_de_pcs(dato.cita) and not _menciona_alguno(dato.cita, productos):
            fallos.append("página del proveedor: la cita habla de PCS/inversores sin nombrar un "
                          "producto de baterías del proveedor "
                          f"({', '.join(productos) or 'sin productos en config'}); no confirma "
                          "al proveedor de baterías")
        ajenos = [p for p in (tuple(proveedores_bateria) or PROVEEDORES_BATERIA_BASE)
                  if normalizar(p) not in {normalizar(x) for x in proveedor}]
        otro = _menciona_alguno(dato.cita, ajenos)
        if otro:
            fallos.append(f"página del proveedor: la cita nombra a otro proveedor de baterías: "
                          f"{otro}")
    if dato.campo in ROLES and not _habla_del_rol(
            dato.cita, dato.campo,
            [*spans_proveedor, *en_cita, *(s for _, s in otros_en_cita)], cita):
        fallos.append(f"la cita no habla del rol {dato.campo}")

    apariciones = Documento(texto_fuente).buscar(dato.cita, min_largo=1)
    if not apariciones:
        return ["la cita no aparece en la fuente", *fallos]

    titular = {reg.titular, *alias.equivalentes("titular", reg.titular)} if reg.titular else set()
    sin_nombre = not en_cita and not otros_en_cita
    sin_mencion, cifras_malas, ambiguas = [], [], []
    for ini, fin in apariciones:
        ventana = _ventana(texto_fuente, ini, fin)
        doc = Documento(ventana)
        en_ventana, otros_en_ventana = _nombres_en(doc, proyecto, otros)
        if sin_nombre and otros_en_ventana:  # cita anónima en una lista o tabla de proyectos
            ambiguas.append(otros_en_ventana[0][0])
            continue
        cifras = cifras_coinciden(ventana, reg.mw_alm, reg.mwh, tolerancia)
        menciona = (bool(en_ventana)
                    or (cifras is True and hermanos_en_region <= 1 and doc.menciona(reg.region)
                        and any(doc.menciona(t) for t in titular)))
        if not menciona:
            sin_mencion.append(ventana)
        elif cifras is False:
            cifras_malas.append(ventana)
        else:
            return fallos  # esta aparición cumple todo lo que depende de la ventana
    if ambiguas:
        fallos.append("ambiguo: la cita no nombra proyecto y la ventana menciona a otro: "
                      f"{ambiguas[0]}")
    if len(sin_mencion) == len(apariciones):
        fallos.append(f"junto a la cita la fuente no menciona al proyecto {reg.nombre} (ni a su "
                      f"alias); el titular con la región solo vale con cifras coherentes y sin "
                      f"otro proyecto suyo en la región")
    if cifras_malas and avisos is not None and en_cita:
        avisos.append(f"cifras de la fuente ({_texto_cifras(cifras_malas[0], MAX_CIFRAS_AVISO)}) "
                      f"distintas de las del mapa ({_cifra_mapa(reg.mw_alm, 'MW')}, "
                      f"{_cifra_mapa(reg.mwh, 'MWh')})")
    elif cifras_malas:
        fallos.append(f"las cifras junto a la cita ({_texto_cifras(cifras_malas[0])}) no coinciden "
                      f"(±{tolerancia:.0%}) con las del proyecto "
                      f"({reg.mw_alm or 'sin dato'} MW, {reg.mwh or 'sin dato'} MWh)")
    return fallos


def verificar_candidato(dato: Dato, texto_fuente: str) -> list[str]:
    """Fallos de una fila `candidato` (orden de la dueña): solo que la cita tenga al menos
    MIN_PALABRAS_CITA palabras y aparezca literal en la fuente. Sin reglas de proyecto, proveedor,
    cifras ni rol: la dueña revisa el resto a mano."""
    fallos = []
    if len(dato.cita.split()) < MIN_PALABRAS_CITA:
        fallos.append(f"la cita tiene menos de {MIN_PALABRAS_CITA} palabras")
    if not cita_en_texto(dato.cita, texto_fuente):
        fallos.append("la cita no aparece literal en la fuente")
    return fallos


def verificar_deducido(dato: Dato, texto_fuente: str, titular: str, reg: Registro, alias: Alias, *,
                       conocidos: Iterable[str] = (), nombres_extra: Iterable[str] = (),
                       tolerancia: float = TOLERANCIA, ventana: int = 700,
                       palabras_cartera: Iterable[str] = (),
                       rechazos: Collection[tuple[str, str]] = ()) -> list[str]:
    """Fallos de una fila `deducido` (el titular de la nota nombra al proveedor y su apertura al
    proyecto) frente al texto de su fuente; vacía si pasa.

    Reglas, en este orden: la dueña no rechazó el par (proyecto, URL); la cita tiene entre
    MIN_PALABRAS_CITA palabras y MAX_CITA_DEDUCIDO caracteres; nombra al proveedor y habla del rol;
    la fuente tiene un titular detectable; la cita aparece empezando dentro del titular o a
    TRAS_TITULAR caracteres de su fin, con su ventana (`ventana` caracteres desde el inicio de la
    cita) dentro de los primeros ALCANCE_TITULAR caracteres del texto; el titular tiene al menos
    MIN_PALABRAS_TITULAR palabras (se prueban todas las apariciones de ambos);
    el proyecto (nombre, alias, `nombres_extra`) está en esa ventana, sin vínculo titular + región;
    ni el titular, la cita ni la ventana (todo desde el inicio del titular) nombran otro proyecto de
    `conocidos` ni una de `palabras_cartera` (sin lista, CARTERA_BASE);
    las cifras de MW/MWh de la ventana no contradicen al CSV.
    """
    if rechazado(dato.id_proyecto, dato.fuente_url, rechazos):
        return ["la dueña rechazó este par (proyecto, fuente) en datos/rechazos.csv"]
    fallos = []
    if len(dato.cita.split()) < MIN_PALABRAS_CITA:
        fallos.append(f"la cita tiene menos de {MIN_PALABRAS_CITA} palabras")
    if len(dato.cita) > MAX_CITA_DEDUCIDO:
        fallos.append(f"la cita tiene más de {MAX_CITA_DEDUCIDO} caracteres")
    cita = Documento(dato.cita)
    proveedor = {dato.valor, *alias.equivalentes("proveedor", dato.valor)}
    spans_proveedor = [s for p in proveedor for s in cita.buscar(p, min_largo=2)]
    if not spans_proveedor:
        fallos.append(f"la cita no nombra al proveedor {dato.valor}")
    proyecto = {reg.nombre, *alias.equivalentes("proyecto", reg.nombre), *nombres_extra}
    propias = {normalizar(n) for n in proyecto}
    otros = sorted({normalizar(c) for c in conocidos} - propias - {""})
    en_cita, otros_en_cita = _nombres_en(cita, proyecto, otros)
    if dato.campo in ROLES and not _habla_del_rol(
            dato.cita, dato.campo,
            [*spans_proveedor, *en_cita, *(s for _, s in otros_en_cita)], cita):
        fallos.append(f"la cita no habla del rol {dato.campo}")
    if not titular.strip():
        return [*fallos, "no verificable: la fuente no tiene titular detectable"]

    doc = Documento(texto_fuente)
    titulares = doc.buscar(titular, min_largo=1)
    if len(titular.split()) < MIN_PALABRAS_TITULAR:
        return [*fallos, f"titular demasiado corto (menos de {MIN_PALABRAS_TITULAR} palabras): "
                f"«{titular}»"]
    candidatas = [(ti, ini, fin) for ini, fin in doc.buscar(dato.cita, min_largo=1)
                  for ti, tf in titulares
                  if ti <= ini <= tf + TRAS_TITULAR and ini + ventana <= ALCANCE_TITULAR]
    if not candidatas:
        return [*fallos, "la cita no aparece en la fuente empezando dentro del titular o a "
                f"{TRAS_TITULAR} caracteres de su fin (posición del titular: «{titular}»)"]

    cartera = [c for c in (tuple(palabras_cartera) or CARTERA_BASE) if normalizar(c)]
    de_cartera = [c for c in cartera if _es_cartera(c, dato.cita)]
    pendientes: list[str] = []
    for ti, ini, fin in candidatas:  # del inicio del titular al final de la ventana
        texto = texto_fuente[ti:max(fin, ini + ventana)]
        dv = Documento(texto)
        en_ventana, otros_en_ventana = _nombres_en(dv, proyecto, otros)
        mal = []
        if not en_ventana:
            mal.append(f"junto a la cita la fuente no menciona al proyecto {reg.nombre} (ni a su "
                       "alias); en una fila deducido el titular con la región no basta")
        if otros_en_cita or otros_en_ventana:
            nombre = (otros_en_cita or otros_en_ventana)[0][0]
            mal.append(f"la cita o su ventana nombran otro proyecto: {nombre}")
        hay = de_cartera or [c for c in cartera if _es_cartera(c, texto)]
        if hay:
            mal.append(f"titular de cartera: la cita o su ventana dicen «{hay[0]}»; una fila "
                       "deducido debe ser de un solo proyecto")
        if not mal and cifras_coinciden(dato.cita, reg.mw_alm, reg.mwh, tolerancia,
                                        todas=True) is False:
            mal.append(f"las cifras de la cita ({_texto_cifras(dato.cita)}) no coinciden "
                       f"(±{tolerancia:.0%}) con las del proyecto "
                       f"({reg.mw_alm or 'sin dato'} MW, {reg.mwh or 'sin dato'} MWh)")
        if not mal and cifras_coinciden(texto, reg.mw_alm, reg.mwh, tolerancia) is False:
            mal.append(f"las cifras junto a la cita ({_texto_cifras(texto)}) no coinciden "
                       f"(±{tolerancia:.0%}) con las del proyecto "
                       f"({reg.mw_alm or 'sin dato'} MW, {reg.mwh or 'sin dato'} MWh)")
        if not mal:
            return fallos
        pendientes = pendientes or mal
    return [*fallos, *pendientes]


def _texto_cifras(ventana: str, tope: int | None = None) -> str:
    """"939 MWh, 402 MW..." con las cifras de MW/MWh del texto, las primeras `tope` si se da."""
    cifras = _cifras(ventana)
    texto = ", ".join(f"{v:g} {u.replace('mwh', 'MWh').replace('mw', 'MW')}"
                      for u, v in cifras[:tope])
    return texto + ("…" if tope is not None and len(cifras) > tope else "")


def _cifra_mapa(valor: float | None, unidad: str) -> str:
    """"800,0 MWh" (coma decimal, punto de miles) o "sin dato MWh"."""
    if not valor:
        return f"sin dato {unidad}"
    texto = f"{valor:,.1f}" if valor >= 10 else f"{valor:,.3f}".rstrip("0").ljust(3, "0")
    return texto.translate(str.maketrans(",.", ".,")) + f" {unidad}"


def verificar_correccion(c: Correccion, texto_fuente: str, reg: Registro, alias: Alias, *,
                         conocidos: Iterable[str] = (), nombres_extra: Iterable[str] = (),
                         tolerancia: float = TOLERANCIA) -> list[str]:
    """Fallos de una corrección de capacidad de prensa, empresa u oficial (no el registro) frente
    al texto de su fuente (vacía si pasa): la cita aparece en la fuente, nombra al proyecto
    (nombre, alias o `nombres_extra`, con la misma lógica que `verificar_fila`: un nombre contenido
    en otro proyecto más largo no cuenta y una cita que solo nombra a otro proyecto falla) y trae
    una cifra de MWh igual al `mwh_corregido` ±`tolerancia` ("1.300 MWh", "3,01 GWh"...)."""
    fallos = []
    cita = Documento(c.cita)
    proyecto = {reg.nombre, *alias.equivalentes("proyecto", reg.nombre), *nombres_extra}
    otros = sorted({normalizar(n) for n in conocidos} - {normalizar(n) for n in proyecto} - {""})
    en_cita, otros_en_cita = _nombres_en(cita, proyecto, otros)
    if not en_cita:
        fallos.append(f"la cita nombra otro proyecto: {otros_en_cita[0][0]}" if otros_en_cita
                      else f"la cita no nombra al proyecto {reg.nombre} (ni a un alias o nombre "
                           "comercial con cruce)")
    coincide = cifras_coinciden(c.cita, None, c.mwh_corregido, tolerancia)
    if coincide is None:
        fallos.append("la cita no trae ninguna cifra de MW o MWh")
    elif not coincide:
        fallos.append("las cifras de la cita ("
                      + ", ".join(f"{v:g} {u.replace('mwh', 'MWh').replace('mw', 'MW')}"
                                  for u, v in _cifras(c.cita))
                      + f") no coinciden (±{tolerancia:.0%}) con el MWh corregido "
                      f"({capacidades.formato(c.mwh_corregido)} MWh)")
    if not Documento(texto_fuente).buscar(c.cita, min_largo=1):
        return ["la cita no aparece en la fuente", *fallos]
    return fallos


def verificar_registro(c: Correccion, mes: str, filas: list[_registro.FilaRegistro],
                       encontrados: list[cruces.Cruce], tolerancia: float) -> list[str]:
    """Fallos de una corrección `oficial` cuya fuente es el reporte del Ministerio de `mes`: la
    cita debe ser la línea de una fila de `datos/registro_ministerio.csv` de ese mes, su MWh debe
    estar a ±`tolerancia` del `mwh_corregido`, y debe haber un cruce fuerte entre esa misma línea
    (su `cita`, no solo el nombre: dos filas pueden llamarse igual) y el proyecto. `encontrados`
    son los cruces VIGENTES (`cruces.vigentes`: fuerza y anclas de hoy), no los guardados: uno
    guardado "fuerte" que hoy es débil no cuenta. No usa la red."""
    fila = next((f for f in filas if f.mes == mes and cruces.misma_cita(cruces._cita(f), c.cita)),
                None)
    if fila is None:
        return [f"la cita no es una línea del reporte de {mes} en datos/registro_ministerio.csv "
                "(falta ese mes o esa línea, o cambió)"]
    fallos = []
    if not capacidades._cerca(c.mwh_corregido, fila.mwh, tolerancia):
        fallos.append(f"el MWh del registro ({capacidades.formato(fila.mwh)}) no coincide con "
                      f"mwh_corregido ({capacidades.formato(c.mwh_corregido)}; ±{tolerancia:.0%})")
    if not any(k.id_proyecto == c.id_proyecto and k.fuerza == "fuerte" and k.mes_registro == mes
               and cruces.misma_cita(k.cita, c.cita) for k in encontrados):
        fallos.append(f"no hay un cruce fuerte en datos/cruces.csv entre {c.id_proyecto} y la "
                      f"línea «{fila.nombre}» del registro de {mes}")
    return fallos


def _etiqueta(d: Dato) -> str:
    return f"{d.id_proyecto} {d.campo} {d.valor}"


def _etiqueta_correccion(c: Correccion) -> str:
    return f"{c.id_proyecto} capacidad {capacidades.formato(c.mwh_corregido)} MWh"


def _con_copia(raiz: Path, url: str, descarga: Descarga,
               err: TextIO) -> tuple[str | None, str, bool, str]:
    """(texto, motivo, es_copia, titular) cuando la descarga en vivo no dio texto: el cuerpo de la copia
    archivada solo si robots.txt bloquea al descargador y la copia es válida. Con otra causa
    (403 de la página, red, 404, 5xx, tipo...) no se usa la copia y el motivo dice por qué; si
    la copia está alterada, el motivo empieza con "copia alterada". El titular de una copia es su
    primera línea `# ` (`titular_de_markdown`)."""
    motivo = descarga.motivo
    if not descarga.por_robots:
        if ruta_copia(raiz, url).is_file():
            motivo += ("; hay una copia archivada, pero solo se usa si robots.txt bloquea la "
                       "descarga (no por este motivo)")
        return None, motivo, False, ""
    try:
        copia = leer_copia(raiz, url)
    except CopiaAlterada as e:
        print(f"copia archivada de {url} no es válida: {e}", file=err)
        return None, f"copia alterada ({e}; descarga en vivo: {motivo})", False, ""
    if copia is None:
        return None, motivo, False, ""
    print(f"se usa la copia archivada de {url} (descargada el {copia.fecha_descarga}, "
          f"vía {copia.via}): robots.txt bloquea la descarga", file=err)
    return copia.cuerpo, "", True, titular_de_markdown(copia.cuerpo)


def verificar_publicos(raiz: Path, desde: date | None, sesion: Sesion, err: TextIO, *,
                       hoy: date | None = None, avisos: list[AvisoCifras] | None = None,
                       verificadas: set[tuple[str, str, str, str]] | None = None,
                       informativos: list[str] | None = None) -> list[str]:
    """Líneas de fallo de las filas públicas confirmadas y de las correcciones de capacidad (de
    `desde` en adelante, si se da).

    Cada URL se baja una sola vez; una fuente que no se puede bajar, o una inferencia (varias
    URL, sin cita literal), se informa como "no verificable". Si la descarga en vivo falla y hay
    una copia archivada válida, la fila se verifica contra la copia ("verificada contra copia
    archivada"); el resumen final cuenta cuántas filas pasaron solo así. Las correcciones oficiales
    del reporte del Ministerio se comprueban contra `datos/registro_ministerio.csv`, sin red.

    Con `avisos` (lista que se llena), una diferencia de cifras cuando la cita nombra al proyecto
    no es un fallo sino un `AvisoCifras` con fecha `hoy` (hoy por defecto); sin `avisos` sigue
    siendo un fallo. `verificadas` (si se da) recibe la clave de cada fila que llegó a compararse
    con el texto de su fuente: solo esas filas se reemplazan en `datos/avisos_verificacion.csv`.
    """
    datos = o_error("datos/proveedores.csv", lambda: cargar_proveedores(
        raiz / "datos" / "proveedores.csv"))
    regs = {r.id: r for r in o_error("estado/proyectos.csv",
                                     lambda: leer_estado(raiz / "estado"))}
    ruta_alias = raiz / "datos" / "alias.csv"
    alias = o_error("datos/alias.csv",
                    lambda: Alias.cargar(ruta_alias) if ruta_alias.is_file() else Alias({}))
    todas_correcciones = o_error("datos/correcciones_mwh.csv", lambda: capacidades.cargar(raiz))
    # solo cuentan los cruces que HOY re-evalúan al mismo proyecto (con la fuerza de hoy)
    todos_cruces = o_error("datos/cruces.csv", lambda: cruces.vigentes_de(raiz))
    comerciales: dict[str, set[str]] = {}  # id -> sus nombres comerciales (solo valen para él)
    for k in todos_cruces:
        comerciales.setdefault(k.id_proyecto, set()).add(k.nombre_comercial)
    for c in todas_correcciones:  # el mapa con error de unidad: la cifra se compara con la corregida
        r = regs.get(c.id_proyecto)
        if r is not None and r.mwh is not None and math.isclose(r.mwh, c.mwh_mapa, rel_tol=1e-9):
            regs[r.id] = replace(r, mwh=c.mwh_corregido)
    nombres = {r.id: {normalizar(r.nombre), *alias.equivalentes("proyecto", r.nombre)}
               for r in regs.values()}
    titulares = Counter((clave_titular(alias, r.titular), r.region)
                        for r in regs.values() if not r.retirado and r.titular)
    rechazos = o_error("datos/rechazos.csv", lambda: cargar_rechazos(raiz))
    filas = [d for d in datos
             if d.estado == "confirmado" and not d.interno
             and (desde is None or d.fecha >= desde.isoformat())]
    correcciones = [c for c in todas_correcciones if desde is None or c.fecha >= desde.isoformat()]
    config = capacidades._config(raiz)
    tolerancia = cruces.tolerancia_cifras(config)
    filas_registro = o_error("datos/registro_ministerio.csv",
                             lambda: _registro.cargar(raiz)) if correcciones else []
    fecha_aviso = (hoy or date.today()).isoformat()

    fallos: list[str] = []
    textos: dict[str, tuple[str | None, str, bool, str]] = {}  # url -> (texto, motivo, copia, titular)
    solo_copia = 0
    finales: dict[str, str] = {}  # url -> URL final tras redirecciones (solo descargas en vivo)

    def texto_de(url: str) -> tuple[str | None, str, bool, str]:
        if url not in textos:
            descarga = sesion.descargar(url)
            if descarga.texto is not None and descarga.url_final:
                finales[url] = descarga.url_final
            textos[url] = (descarga.texto, descarga.motivo, False, descarga.titular)
            print(f"{'leída' if descarga.texto is not None else 'no se pudo leer'} {url}"
                  + ("" if descarga.texto is not None else f": {descarga.motivo}"), file=err)
            if descarga.texto is None:  # solo entonces se mira si hay una copia archivada
                textos[url] = _con_copia(raiz, url, descarga, err)
        return textos[url]

    def sin_texto(etiqueta: str, url: str, motivo: str) -> str:
        if motivo.startswith("copia alterada"):
            return f"{motivo}: {etiqueta}: {url}"
        return f"no verificable: {etiqueta}: {url} ({motivo})"

    for d in filas:
        reg = regs.get(d.id_proyecto)
        if reg is None:
            fallos.append(f"{_etiqueta(d)}: el proyecto no está en estado/proyectos.csv; "
                          f"no se puede verificar ({d.fuente_url})")
            continue
        if d.tipo_fuente == "inferencia":
            fallos.append(f"no verificable: {_etiqueta(d)}: inferencia (sin cita literal de una "
                          f"sola fuente); revisar a mano ({d.fuente_url})")
            continue
        if d.tipo_fuente == "deducido" and rechazado(d.id_proyecto, d.fuente_url, rechazos):
            fallos.append(f"{_etiqueta(d)}: la dueña rechazó este par (proyecto, fuente) en "
                          f"datos/rechazos.csv ({d.fuente_url})")
            continue  # no se baja una fuente rechazada
        texto, motivo, es_copia, titular_fuente = texto_de(d.fuente_url)
        if texto is None:
            fallos.append(sin_texto(_etiqueta(d), d.fuente_url, motivo))
            continue
        conocidos = {n for i, ns in nombres.items() if i != reg.id for n in ns}
        hermanos = titulares[(clave_titular(alias, reg.titular), reg.region)]
        de_cifras: list[str] | None = None if avisos is None else []
        hosts = config.get("hosts_proveedor")
        url_juzgada = finales.get(d.fuente_url) or d.fuente_url  # tras redirecciones
        del_host = proveedor_de_host(url_juzgada, hosts) if isinstance(hosts, dict) else None
        if d.tipo_fuente == "candidato":  # solo cita literal (orden de la dueña)
            hallados = verificar_candidato(d, texto)
            if not hallados and informativos is not None:
                informativos.append(f"candidato (orden de la dueña): revisar a mano: "
                                    f"{_etiqueta(d)} ({d.fuente_url})")
        elif d.tipo_fuente == "deducido":
            ventana = config.get("ventana_deducido", 700)
            hallados = verificar_deducido(
                d, texto, titular_fuente, reg, alias, conocidos=conocidos,
                nombres_extra=comerciales.get(reg.id, ()), tolerancia=tolerancia,
                ventana=ventana if isinstance(ventana, int) else 700,
                palabras_cartera=config.get("palabras_cartera") or (), rechazos=rechazos)
        else:
            hallados = verificar_fila(d, texto, reg, alias, conocidos=conocidos,
                                      hermanos_en_region=hermanos,
                                      nombres_extra=comerciales.get(reg.id, ()),
                                      tolerancia=tolerancia, avisos=de_cifras,
                                      proveedor_del_host=del_host,
                                      productos_bateria=config.get("productos_bateria"),
                                      proveedores_bateria=config.get("proveedores_bateria") or ())
        de_la_fila = [f"{_etiqueta(d)}: {f} ({d.fuente_url})" for f in hallados]
        fallos += de_la_fila
        if verificadas is not None:
            verificadas.add((d.id_proyecto, d.campo, d.valor, d.fuente_url))
        for aviso in de_cifras or ():
            avisos.append(AvisoCifras(d.id_proyecto, d.campo, d.valor, d.fuente_url, aviso,
                                      fecha_aviso))
        if es_copia and not de_la_fila:
            solo_copia += 1
            print(f"verificada contra copia archivada: {_etiqueta(d)} ({d.fuente_url})",
                  file=err)

    for c in correcciones:
        etiqueta = _etiqueta_correccion(c)
        reg = regs.get(c.id_proyecto)
        if reg is None:
            fallos.append(f"{etiqueta}: el proyecto no está en estado/proyectos.csv; "
                          f"no se puede verificar ({c.fuente_url})")
            continue
        mes = cruces.mes_de_url(config, c.fuente_url)
        if mes is not None:  # el reporte del Ministerio: se comprueba contra el registro local
            if c.tipo_fuente != "oficial":
                fallos.append(f"{etiqueta}: la URL es la del reporte del Ministerio, "
                              f"tipo_fuente debe ser oficial (dice {c.tipo_fuente}) "
                              f"({c.fuente_url})")
            fallos += [f"{etiqueta}: {f} ({c.fuente_url})"
                       for f in verificar_registro(c, mes, filas_registro, todos_cruces, tolerancia)]
            continue
        texto, motivo, es_copia, _ = texto_de(c.fuente_url)
        if texto is None:
            fallos.append(sin_texto(etiqueta, c.fuente_url, motivo))
            continue
        conocidos = {n for i, ns in nombres.items() if i != reg.id for n in ns}
        de_la_fila = [f"{etiqueta}: {f} ({c.fuente_url})"
                      for f in verificar_correccion(c, texto, reg, alias, conocidos=conocidos,
                                                    nombres_extra=comerciales.get(reg.id, ()),
                                                    tolerancia=tolerancia)]
        fallos += de_la_fila
        if es_copia and not de_la_fila:
            solo_copia += 1
            print(f"verificada contra copia archivada: {etiqueta} ({c.fuente_url})", file=err)
    print(f"Verificación: {len(filas)} fila(s) pública(s) confirmada(s), "
          f"{len(correcciones)} corrección(es) de capacidad, "
          f"{len(textos)} fuente(s) distinta(s), {len(fallos)} fallo(s), "
          f"{solo_copia} fila(s) verificada(s) solo contra copia archivada, "
          f"{len({a.clave for a in avisos or ()})} fila(s) con aviso de cifras.", file=err)
    return fallos


def ejecutar(raiz: Path, desde: date | None, sesion: Sesion, out: TextIO, err: TextIO,
             hoy: date | None = None) -> int:
    """`verificar-datos`: imprime los fallos (uno por línea) y devuelve 1 si hay alguno. Las
    diferencias de cifras con el proyecto nombrado en la cita no son fallos: se imprimen como
    `aviso: ...` y quedan en `datos/avisos_verificacion.csv`, donde las filas verificadas en esta
    corrida reemplazan a las anteriores (las que ya no avisan se quitan); las demás se conservan
    mientras su fila siga confirmada en `datos/proveedores.csv` con el mismo valor y la misma URL."""
    avisos: list[AvisoCifras] = []
    informativos: list[str] = []  # candidato con cita literal: se imprime, no es fallo
    verificadas: set[tuple[str, str, str, str]] = set()
    try:
        previos = o_error("datos/avisos_verificacion.csv", lambda: cargar_avisos(raiz))
        fallos = verificar_publicos(raiz, desde, sesion, err, hoy=hoy, avisos=avisos,
                                    verificadas=verificadas, informativos=informativos)
        # una fila ya no confirmada, o cuyo valor/URL cambió, no deja un aviso huérfano
        vigentes = {(d.id_proyecto, d.campo, d.valor, d.fuente_url) for d in o_error(
            "datos/proveedores.csv", lambda: cargar_proveedores(raiz / "datos" / "proveedores.csv"))
            if d.estado == "confirmado"}
        conservados = [a for a in previos if a.clave not in verificadas and a.clave in vigentes]
        guardar_avisos(raiz, list({a.clave: a for a in [*conservados, *avisos]}.values()))
    except ErrorDatos as e:
        for error in e.errores:
            print(f"ACERA: {error}", file=err)
        return 1
    except OSError as e:
        print(f"ACERA: no se pudo escribir datos/avisos_verificacion.csv: {e}", file=err)
        return 1
    for linea in fallos:
        print(linea, file=out)
    for linea in informativos:
        print(linea, file=out)
    for a in sorted(avisos, key=lambda a: a.clave):
        print(f"aviso: {a.id_proyecto} {a.campo} {a.valor}: {a.aviso}", file=out)
    return 1 if fallos else 0
