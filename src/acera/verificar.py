"""Verifica que cada fila pública `confirmado` de proveedores.csv diga lo que su fuente dice.

Es la segunda defensa contra un dato falso (la primera es el protocolo de investigación): la
`cita` debe estar en la página, la página debe nombrar al proyecto (o al titular y su región) y
al proveedor, y las cifras de MW/MWh que traiga junto a la cita no pueden contradecir al CSV.
Una fuente que no se puede descargar no se da por buena: queda "no verificable" y la mira una
persona.
"""
import re
from datetime import date
from pathlib import Path
from typing import TextIO

from acera.datos import Dato, cargar_proveedores
from acera.entradas import ErrorDatos, o_error
from acera.fragmentos import Documento
from acera.identidad import Registro, leer_estado
from acera.normalizar import Alias
from acera.red import Sesion

TOLERANCIA = 0.15
CONTEXTO_CIFRAS = 300  # caracteres a cada lado de la cita que forman su ventana
MIN_PALABRAS_CITA = 6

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


def _cifras(texto: str) -> list[tuple[str, float]]:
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
        cifras.append((base, _numero(m.group(1)) * factor))
    return cifras


def cifras_coinciden(texto: str, mw: float | None, mwh: float | None,
                     tolerancia: float = TOLERANCIA) -> bool | None:
    """None si el texto no trae cifras de MW/MWh; True si alguna cae dentro de ±`tolerancia` de
    la del CSV (MW con MW, MWh con MWh); False si trae cifras y ninguna coincide."""
    cifras = _cifras(texto)
    if not cifras:
        return None
    referencia = {"mw": mw, "mwh": mwh}
    return any(referencia[u] and abs(v - referencia[u]) <= tolerancia * referencia[u] + 1e-9
               for u, v in cifras)


def _ventana(texto: str, ini: int, fin: int) -> str:
    return texto[max(0, ini - CONTEXTO_CIFRAS):fin + CONTEXTO_CIFRAS]


def verificar_fila(dato: Dato, texto_fuente: str, reg: Registro, alias: Alias) -> list[str]:
    """Fallos de una fila pública confirmada frente al texto de su fuente (vacía si pasa).

    Cada comprobación va atada a la cita, no a la página entera (una página con varios
    proyectos y proveedores no puede confirmar nada por sí sola):
    - la cita tiene al menos MIN_PALABRAS_CITA palabras y aparece en la fuente;
    - la cita nombra al proveedor (o a un alias suyo);
    - el proyecto (nombre o alias) está en la cita o en sus ±300 caracteres; el titular junto a la
      región solo cuenta si además las cifras de esa ventana coinciden con las del proyecto;
    - las cifras de MW/MWh de esa ventana no contradicen al CSV (sin cifras no bloquea).
    Si la cita aparece varias veces, basta una aparición cuya ventana cumpla lo anterior.
    Las filas internas y las sin_dato no se verifican.
    """
    if dato.interno or dato.tipo_fuente == "interno" or dato.estado != "confirmado":
        return []
    fallos = []
    if len(dato.cita.split()) < MIN_PALABRAS_CITA:
        fallos.append(f"la cita tiene menos de {MIN_PALABRAS_CITA} palabras")

    proveedor = {dato.valor, *alias.equivalentes("proveedor", dato.valor)}
    if not any(Documento(dato.cita).menciona(p, min_largo=2) for p in proveedor):
        fallos.append(f"la cita no nombra al proveedor {dato.valor}")

    apariciones = Documento(texto_fuente).buscar(dato.cita, min_largo=1)
    if not apariciones:
        return ["la cita no aparece en la fuente", *fallos]

    proyecto = {reg.nombre, *alias.equivalentes("proyecto", reg.nombre)}
    titular = {reg.titular, *alias.equivalentes("titular", reg.titular)} if reg.titular else set()
    sin_mencion, cifras_malas = [], []
    for ini, fin in apariciones:
        ventana = _ventana(texto_fuente, ini, fin)
        doc = Documento(ventana)
        cifras = cifras_coinciden(ventana, reg.mw_alm, reg.mwh)
        menciona = (any(doc.menciona(n) for n in proyecto)
                    or (cifras is True and doc.menciona(reg.region)
                        and any(doc.menciona(t) for t in titular)))
        if not menciona:
            sin_mencion.append(ventana)
        elif cifras is False:
            cifras_malas.append(ventana)
        else:
            return fallos  # esta aparición cumple todo lo que depende de la ventana
    if len(sin_mencion) == len(apariciones):
        fallos.append(f"junto a la cita la fuente no menciona al proyecto {reg.nombre} (ni a su "
                      f"alias); el titular con la región solo vale si las cifras coinciden")
    if cifras_malas:
        fallos.append("las cifras junto a la cita ("
                      + ", ".join(f"{v:g} {u.replace('mwh', 'MWh').replace('mw', 'MW')}"
                                  for u, v in _cifras(cifras_malas[0]))
                      + f") no coinciden (±{TOLERANCIA:.0%}) con las del proyecto "
                      f"({reg.mw_alm or 'sin dato'} MW, {reg.mwh or 'sin dato'} MWh)")
    return fallos


def _etiqueta(d: Dato) -> str:
    return f"{d.id_proyecto} {d.campo} {d.valor}"


def verificar_publicos(raiz: Path, desde: date | None, sesion: Sesion,
                       err: TextIO) -> list[str]:
    """Líneas de fallo de las filas públicas confirmadas (de `desde` en adelante, si se da).

    Cada URL se baja una sola vez; una fuente que no se puede bajar, o una inferencia (varias
    URL, sin cita literal), se informa como "no verificable".
    """
    datos = o_error("datos/proveedores.csv", lambda: cargar_proveedores(
        raiz / "datos" / "proveedores.csv"))
    regs = {r.id: r for r in o_error("estado/proyectos.csv",
                                     lambda: leer_estado(raiz / "estado"))}
    ruta_alias = raiz / "datos" / "alias.csv"
    alias = o_error("datos/alias.csv",
                    lambda: Alias.cargar(ruta_alias) if ruta_alias.is_file() else Alias({}))
    filas = [d for d in datos
             if d.estado == "confirmado" and not d.interno
             and (desde is None or d.fecha >= desde.isoformat())]

    fallos: list[str] = []
    textos: dict[str, tuple[str | None, str]] = {}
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
        if d.fuente_url not in textos:
            descarga = sesion.descargar(d.fuente_url)
            textos[d.fuente_url] = (descarga.texto, descarga.motivo)
            print(f"{'leída' if descarga.texto is not None else 'no se pudo leer'} "
                  f"{d.fuente_url}" + ("" if descarga.texto is not None
                                       else f": {descarga.motivo}"), file=err)
        texto, motivo = textos[d.fuente_url]
        if texto is None:
            fallos.append(f"no verificable: {_etiqueta(d)}: {d.fuente_url} ({motivo})")
            continue
        fallos += [f"{_etiqueta(d)}: {f} ({d.fuente_url})"
                   for f in verificar_fila(d, texto, reg, alias)]
    print(f"Verificación: {len(filas)} fila(s) pública(s) confirmada(s), "
          f"{len(textos)} fuente(s) distinta(s), {len(fallos)} fallo(s).", file=err)
    return fallos


def ejecutar(raiz: Path, desde: date | None, sesion: Sesion, out: TextIO, err: TextIO) -> int:
    """`verificar-datos`: imprime los fallos (uno por línea) y devuelve 1 si hay alguno."""
    try:
        fallos = verificar_publicos(raiz, desde, sesion, err)
    except ErrorDatos as e:
        for error in e.errores:
            print(f"ACERA: {error}", file=err)
        return 1
    for linea in fallos:
        print(linea, file=out)
    return 1 if fallos else 0
