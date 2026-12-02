"""CLI del flujo mensual: `python3 -m acera.cli {validar,procesar,render}`, más las herramientas
de investigación `fragmentos`, `verificar-datos`, `archivar-fuente` y `cruzar-nombres`.

Solo lee argumentos, llama a `pipeline` e imprime; la fecha de la corrida se lee aquí y en
ningún otro lugar.
"""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

from acera import cruces, fragmentos, fuentes, pipeline, verificar
from acera.red import Sesion
from acera.resumen import texto_alerta


def _fecha(texto: str) -> date:
    try:
        fecha = date.fromisoformat(texto)
    except ValueError:
        fecha = None
    if fecha is None or fecha.isoformat() != texto:
        raise argparse.ArgumentTypeError(f"{texto!r} no es una fecha AAAA-MM-DD")
    return fecha


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="acera", description="Dashboard mensual de ACERA")
    sub = parser.add_subparsers(dest="cmd", required=True)
    comunes = argparse.ArgumentParser(add_help=False)
    comunes.add_argument("--raiz", type=Path, default=Path("."), help="raíz del repo")
    comunes.add_argument("--fecha", type=_fecha, help="fecha de la corrida AAAA-MM-DD (hoy)")
    diff = {"type": Path, "help": "estado/ de main (default: <raiz>/estado)"}
    sub.add_parser("validar", parents=[comunes], help="valida las entradas").add_argument(
        "--base-diff", **diff)
    p = sub.add_parser("procesar", parents=[comunes], help="genera todas las salidas")
    p.add_argument("--base-diff", **diff)
    p.add_argument("--base-ids", type=Path,
                   help="estado/ de la rama si existe, si no el de main (default: <raiz>/estado)")
    p.add_argument("--solo-si-cambio", action="store_true",
                   help="no hace nada si las entradas son las de la última corrida")
    p = sub.add_parser("render", parents=[comunes],
                       help="rehace los HTML, pendientes.json y el resumen si cambiaron las entradas")
    p.add_argument("--base-diff", **diff)
    p.add_argument("--base-ids", type=Path,
                   help="estado/ de la rama (default: <raiz>/estado)")
    solo_raiz = argparse.ArgumentParser(add_help=False)
    solo_raiz.add_argument("--raiz", type=Path, default=Path("."), help="raíz del repo")
    p = sub.add_parser("fragmentos", parents=[solo_raiz],
                       help="fragmentos de artículos donde aparecen los proyectos pendientes")
    p.add_argument("--urls", required=True,
                   help="archivo con una URL por línea (# comenta), o - para leerlas de stdin")
    p.add_argument("--pendientes", type=Path, default=Path("pendientes.json"))
    p.add_argument("--alias", type=Path, help="alias.csv (default: datos/alias.csv)")
    p = sub.add_parser("verificar-datos", parents=[solo_raiz],
                       help="comprueba cada fila pública confirmada contra el texto de su fuente")
    p.add_argument("--desde", type=_fecha, help="solo filas con fecha >= AAAA-MM-DD (default: todas)")
    p = sub.add_parser("archivar-fuente", parents=[solo_raiz],
                       help="guarda en datos/fuentes/ la copia de texto de una fuente que "
                            "bloquea al descargador")
    p.add_argument("--url", required=True, help="URL https de la fuente, tal cual la escribe la fila")
    p.add_argument("--texto", required=True,
                   help="archivo con el texto principal del artículo (UTF-8), o - para stdin")
    p = sub.add_parser("cruzar-nombres", parents=[solo_raiz],
                       help="cruza un nombre comercial con un proyecto del mapa vía el registro "
                            "del Ministerio y lo guarda en datos/cruces.csv")
    p.add_argument("--nombre", required=True, help="nombre comercial (el de la prensa o la empresa)")
    p.add_argument("--mwh", type=float, help="MWh que da la fuente (la fila del registro debe coincidir)")
    p.add_argument("--region", help="región que da la fuente (la fila del registro debe coincidir)")
    return parser


def main(argv: list[str] | None = None, sesion: Sesion | None = None) -> int:
    """`sesion` solo la inyectan las pruebas (servidor local, sin esperas); si no, es la real."""
    args = _parser().parse_args(argv)
    raiz = args.raiz
    if args.cmd == "fragmentos":
        return fragmentos.ejecutar(raiz, args.urls, args.pendientes, args.alias,
                                   sesion or Sesion(), sys.stdin, sys.stdout, sys.stderr)
    if args.cmd == "verificar-datos":
        return verificar.ejecutar(raiz, args.desde, sesion or Sesion(), sys.stdout, sys.stderr)
    if args.cmd == "archivar-fuente":
        return fuentes.ejecutar(raiz, args.url, args.texto, date.today(),  # sin --fecha: el tope mensual no se salta
                                sesion or Sesion(), sys.stdin, sys.stdout, sys.stderr)
    if args.cmd == "cruzar-nombres":
        return cruces.ejecutar(raiz, args.nombre, args.mwh, args.region, date.today(),
                               sys.stdout, sys.stderr)
    hoy = args.fecha or date.today()
    plantilla = Path(os.environ.get("ACERA_PLANTILLA") or raiz / "plantilla")
    try:
        if args.cmd == "validar":
            errores = pipeline.validar_entrada(raiz, args.base_diff or raiz / "estado")
            if errores:
                raise pipeline.ErrorDatos(errores)
            mensaje = "Validación correcta."
        elif args.cmd == "procesar":
            mensaje = pipeline.procesar(
                raiz, hoy, plantilla=plantilla, base_diff=args.base_diff,
                base_ids=args.base_ids, solo_si_cambio=args.solo_si_cambio).mensaje
        else:
            mensaje = pipeline.renderizar(raiz, hoy, plantilla=plantilla,
                                          base_diff=args.base_diff, base_ids=args.base_ids).mensaje
    except pipeline.ErrorDatos as e:
        print(texto_alerta(e.errores, hoy))
        print(f"ACERA: {len(e.errores)} error(es) en los datos; no se escribió nada "
              "(texto de la alerta-dashboard en la salida estándar).", file=sys.stderr)
        return 1
    print(mensaje)
    return 0


if __name__ == "__main__":
    sys.exit(main())
