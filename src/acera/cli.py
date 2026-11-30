"""CLI del flujo mensual: `python3 -m acera.cli {validar,procesar,render}`.

Solo lee argumentos, llama a `pipeline` e imprime; la fecha de la corrida se lee aquí y en
ningún otro lugar.
"""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

from acera import pipeline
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
    sub.add_parser("render", parents=[comunes], help="rehace los HTML si cambiaron las entradas")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    hoy = args.fecha or date.today()
    raiz = args.raiz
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
            mensaje = pipeline.renderizar(raiz, hoy, plantilla=plantilla).mensaje
    except pipeline.ErrorDatos as e:
        print(texto_alerta(e.errores, hoy))
        print(f"ACERA: {len(e.errores)} error(es) en los datos; no se escribió nada "
              "(texto de la alerta-dashboard en la salida estándar).", file=sys.stderr)
        return 1
    print(mensaje)
    return 0


if __name__ == "__main__":
    sys.exit(main())
