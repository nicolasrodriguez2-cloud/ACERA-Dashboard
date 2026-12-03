"""Servidor HTTP local para las pruebas de red: ninguna prueba sale a internet.

`rutas` es {ruta: (estado, cabeceras, cuerpo)}; lo que no está responde 404. En los valores de
las cabeceras, `{base}` se reemplaza por `http://127.0.0.1:PUERTO`. Cada petición queda en
`peticiones` como (ruta, cabeceras recibidas), para contar cuántas vio realmente el servidor.
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Manejador(BaseHTTPRequestHandler):
    def do_GET(self):
        srv = self.server
        srv.peticiones.append((self.path, dict(self.headers.items())))
        estado, cabeceras, cuerpo = srv.rutas.get(self.path, (404, {}, b"no existe"))
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        self.send_response(estado)
        for nombre, valor in cabeceras.items():
            self.send_header(nombre, valor.replace("{base}", srv.base))
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *args):
        pass


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # el cliente puede cortar la lectura (cuerpo > 2 MB): no es un error de la prueba


class Servidor:
    def __init__(self, rutas: dict):
        self._srv = _Servidor(("127.0.0.1", 0), _Manejador)
        self._srv.rutas = rutas
        self.base = f"http://127.0.0.1:{self._srv.server_address[1]}"
        self._srv.base = self.base
        self.peticiones: list[tuple[str, dict]] = []
        self._srv.peticiones = self.peticiones
        self._hilo = threading.Thread(target=self._srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    def __enter__(self):
        self._hilo.start()
        return self

    def __exit__(self, *exc):
        self._srv.shutdown()
        self._srv.server_close()
        self._hilo.join(timeout=5)

    def url(self, ruta: str = "/") -> str:
        return self.base + ruta

    @property
    def rutas_pedidas(self) -> list[str]:
        return [r for r, _ in self.peticiones]


def html(cuerpo: str, tipo: str = "text/html; charset=utf-8") -> tuple:
    return 200, {"Content-Type": tipo}, cuerpo
