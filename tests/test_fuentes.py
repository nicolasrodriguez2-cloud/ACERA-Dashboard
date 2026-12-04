"""Copias archivadas de fuentes (datos/fuentes/) y el subcomando `archivar-fuente`."""
import hashlib
import io
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest

from acera import fuentes
from acera.cli import main
from acera.red import Sesion

URL = "https://energy-storage.example/articulo-1"
TEXTO = "Colbún informó que BYD suministrará las baterías del proyecto Kimal BESS.\n"
HOY = date(2026, 12, 1)


def sesion_publica() -> Sesion:
    """Sesión cuyo DNS resuelve todo a una dirección pública: las pruebas no salen a internet."""
    s = Sesion()
    s._resolver = lambda host, puerto: ["93.184.216.34"]
    return s


@pytest.fixture
def raiz(tmp_path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pais.json").write_text(
        json.dumps({"tope_copias_mes": 3}), encoding="utf-8")
    return tmp_path


@pytest.fixture
def archivo(tmp_path):
    ruta = tmp_path / "afuera" / "texto.txt"
    ruta.parent.mkdir()
    ruta.write_text(TEXTO, encoding="utf-8")
    return ruta


def archivar(capsys, raiz: Path, url: str, texto: str | Path, hoy: date = HOY,
             sesion: Sesion | None = None):
    """Llama a `fuentes.ejecutar` con la fecha dada: el CLI no acepta --fecha (usa la de hoy)."""
    capsys.readouterr()
    codigo = fuentes.ejecutar(raiz, url, str(texto), hoy, sesion or sesion_publica(),
                              io.StringIO(), sys.stdout, sys.stderr)
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def cli(capsys, raiz: Path, url: str, texto: str | Path, *args: str):
    capsys.readouterr()
    codigo = main(["archivar-fuente", "--raiz", str(raiz), "--url", url, "--texto", str(texto),
                   *args], sesion=sesion_publica())
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def copias(raiz: Path) -> list[Path]:
    carpeta = raiz / "datos" / "fuentes"
    return sorted(carpeta.glob("*")) if carpeta.is_dir() else []


def escribir(ruta: Path, texto: str) -> Path:
    ruta.write_text(texto, encoding="utf-8")
    return ruta


# --- formato de la copia -------------------------------------------------------------------


def test_archivar_escribe_la_copia_con_su_cabecera(raiz, archivo, capsys):
    codigo, out, err = archivar(capsys, raiz, URL, archivo)
    assert codigo == 0, err
    nombre = hashlib.sha256(URL.encode("utf-8")).hexdigest()[:16] + ".txt"
    assert [c.name for c in copias(raiz)] == [nombre]
    contenido = (raiz / "datos" / "fuentes" / nombre).read_bytes().decode("utf-8")
    cuerpo_sha = hashlib.sha256(TEXTO.encode("utf-8")).hexdigest()
    assert contenido == (f"url: {URL}\nvia: firecrawl\nfecha_descarga: 2026-12-01\n"
                         f"sha256_texto: {cuerpo_sha}\n\n{TEXTO}")
    assert nombre in out and "Traceback" not in err


def test_leer_copia_devuelve_url_fecha_y_cuerpo_exacto(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    copia = fuentes.leer_copia(raiz, URL)
    assert (copia.url, copia.via, copia.fecha_descarga, copia.cuerpo) == (
        URL, "firecrawl", "2026-12-01", TEXTO)
    assert fuentes.leer_copia(raiz, URL + "-otra") is None


def test_el_cuerpo_se_guarda_sin_tocar_saltos_ni_lineas_en_blanco(raiz, tmp_path, capsys):
    cuerpo = "\n# Titular\r\n\r\nPárrafo con ñ y «comillas»\n\n\nfin  "
    ruta = tmp_path / "t.txt"
    ruta.write_bytes(cuerpo.encode("utf-8"))
    assert archivar(capsys, raiz, URL, ruta)[0] == 0
    assert fuentes.leer_copia(raiz, URL).cuerpo == cuerpo


def stdin_de(monkeypatch, datos: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(datos), encoding="utf-8"))


def test_texto_por_stdin(raiz, capsys, monkeypatch):
    stdin_de(monkeypatch, TEXTO.encode("utf-8"))
    codigo, _, err = cli(capsys, raiz, URL, "-")
    assert codigo == 0, err
    assert fuentes.leer_copia(raiz, URL).cuerpo == TEXTO


def test_stdin_que_no_es_utf8_da_el_mismo_error_claro_que_un_archivo(raiz, capsys, monkeypatch):
    stdin_de(monkeypatch, "año".encode("latin-1"))
    codigo, _, err = cli(capsys, raiz, URL, "-")
    assert codigo == 1 and "UTF-8" in err and "stdin" in err and "Traceback" not in err
    assert copias(raiz) == []


def test_stdin_conserva_los_saltos_de_linea_exactos(raiz, capsys, monkeypatch):
    cuerpo = "Línea uno\r\nLínea dos\r\n\r\nfin"
    stdin_de(monkeypatch, cuerpo.encode("utf-8"))
    assert cli(capsys, raiz, URL, "-")[0] == 0
    assert fuentes.leer_copia(raiz, URL).cuerpo == cuerpo


def test_la_fecha_es_la_de_hoy(raiz, archivo, capsys):
    codigo, _, _ = cli(capsys, raiz, URL, archivo)
    assert codigo == 0
    assert fuentes.leer_copia(raiz, URL).fecha_descarga == date.today().isoformat()


def test_el_cli_no_acepta_fecha(raiz, archivo, capsys):
    with pytest.raises(SystemExit):
        cli(capsys, raiz, URL, archivo, "--fecha", "2026-11-30")
    assert copias(raiz) == []
    assert "--fecha" not in " ".join(
        a for sub in _subparsers()["archivar-fuente"]._actions for a in sub.option_strings)


def _subparsers():
    from acera.cli import _parser
    return _parser()._subparsers._group_actions[0].choices


def test_el_tope_mensual_no_se_salta_por_el_cli(raiz, archivo, capsys):
    (raiz / "config" / "pais.json").write_text(json.dumps({"tope_copias_mes": 1}),
                                               encoding="utf-8")
    fuentes.guardar(raiz, URL + "-previa", TEXTO, date.today())
    codigo, _, err = cli(capsys, raiz, URL, archivo)
    assert codigo == 1 and "tope_copias_mes" in err
    with pytest.raises(SystemExit):  # y no hay manera de pasar otra fecha para esquivarlo
        cli(capsys, raiz, URL, archivo, "--fecha", "2026-01-15")
    assert len(copias(raiz)) == 1


def test_no_quedan_temporales_ni_se_toca_nada_mas(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    assert [c.suffix for c in copias(raiz)] == [".txt"]
    assert sorted(p.name for p in (raiz / "datos").iterdir()) == ["fuentes"]


def test_la_escritura_es_atomica_si_falla_no_queda_nada(raiz, archivo, capsys, monkeypatch):
    def falla(origen, destino):
        raise OSError("disco lleno")
    monkeypatch.setattr(os, "replace", falla)
    codigo, _, err = archivar(capsys, raiz, URL, archivo)
    assert codigo == 1 and "disco lleno" in err and "Traceback" not in err
    assert copias(raiz) == []


# --- duplicado, otro texto -------------------------------------------------------------------


def test_copia_identica_es_un_no_op(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    ruta = copias(raiz)[0]
    antes = (ruta.read_bytes(), ruta.stat().st_mtime_ns)
    codigo, out, _ = archivar(capsys, raiz, URL, archivo, date(2026, 12, 20))
    assert codigo == 0 and "ya existe" in out
    assert (ruta.read_bytes(), ruta.stat().st_mtime_ns) == antes  # ni la fecha cambia


def test_otro_texto_para_la_misma_url_es_error_y_no_sobrescribe(raiz, archivo, tmp_path, capsys):
    archivar(capsys, raiz, URL, archivo)
    antes = copias(raiz)[0].read_bytes()
    otro = escribir(tmp_path / "otro.txt", TEXTO + "Se agregó una línea.\n")
    codigo, out, err = archivar(capsys, raiz, URL, otro)
    assert codigo == 1 and "otro texto" in err and "no se sobrescribe" in err
    assert "solo la persona dueña puede borrarla" in err  # Claude no la borra ni enseña a hacerlo
    assert "bórrala a mano" not in err
    assert copias(raiz)[0].read_bytes() == antes


def test_una_copia_existente_alterada_tampoco_se_sobrescribe(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    ruta = copias(raiz)[0]
    ruta.write_text(ruta.read_text(encoding="utf-8").replace("BYD", "Tesla"), encoding="utf-8")
    codigo, _, err = archivar(capsys, raiz, URL, archivo)
    assert codigo == 1 and "inválida" in err and "no se sobrescribe" in err
    assert "la persona dueña" in err and "bórrala" not in err
    assert "Tesla" in ruta.read_text(encoding="utf-8")


# --- validación de la URL y del texto -------------------------------------------------------


@pytest.mark.parametrize("url, motivo", [
    ("http://energy-storage.example/a", "https"),
    ("ftp://energy-storage.example/a", "https"),
    ("energy-storage.example/a", "https"),
    ("https://localhost/a", "no permitido"),
    ("https://127.0.0.1/a", "no pública"),
    ("https://10.0.0.5/a", "no pública"),
    ("https://169.254.169.254/latest", "no pública"),
    ("https://[::1]/a", "no pública"),
    ("https://user:clave@energy-storage.example/a", "credenciales"),
    ("https://energy-storage.example/a b", "espacios"),
    ("https://energy-storage.example/a\nvia: otro", "espacios"),
    ("", "https"),
])
def test_url_que_no_es_https_publica_se_rechaza_sin_escribir(raiz, archivo, capsys, url, motivo):
    codigo, out, err = archivar(capsys, raiz, url, archivo)
    assert codigo == 1 and motivo in err and "Traceback" not in err
    assert copias(raiz) == []


def test_un_host_que_resuelve_a_privada_se_rechaza(raiz, archivo, capsys):
    s = Sesion()
    s._resolver = lambda host, puerto: ["192.168.1.10"]
    codigo, _, err = archivar(capsys, raiz, URL, archivo, sesion=s)
    assert codigo == 1 and "no pública" in err
    assert copias(raiz) == []


@pytest.mark.parametrize("texto", ["", "   \n\t\n"])
def test_texto_vacio_se_rechaza(raiz, tmp_path, capsys, texto):
    codigo, _, err = archivar(capsys, raiz, URL, escribir(tmp_path / "v.txt", texto))
    assert codigo == 1 and "vacío" in err
    assert copias(raiz) == []


def test_tope_de_tamano_200_kb(raiz, tmp_path, capsys):
    justo = tmp_path / "justo.txt"
    justo.write_bytes(b"a" * (200 * 1024))
    assert archivar(capsys, raiz, URL, justo)[0] == 0
    grande = tmp_path / "grande.txt"
    grande.write_bytes(b"a" * (200 * 1024 + 1))
    codigo, _, err = archivar(capsys, raiz, URL + "-2", grande)
    assert codigo == 1 and "200 KB" in err
    assert len(copias(raiz)) == 1


def test_el_tamano_se_mide_en_bytes_no_en_caracteres(raiz, tmp_path, capsys):
    ruta = tmp_path / "ñ.txt"
    ruta.write_bytes("ñ".encode("utf-8") * (110 * 1024))  # 110 mil caracteres, 220 KB
    codigo, _, err = archivar(capsys, raiz, URL, ruta)
    assert codigo == 1 and "200 KB" in err


def test_texto_que_no_es_utf8_o_archivo_inexistente_es_error_claro(raiz, tmp_path, capsys):
    malo = tmp_path / "latin1.txt"
    malo.write_bytes("año".encode("latin-1"))
    codigo, _, err = archivar(capsys, raiz, URL, malo)
    assert codigo == 1 and "UTF-8" in err and "Traceback" not in err
    codigo, _, err = archivar(capsys, raiz, URL, tmp_path / "no_existe.txt")
    assert codigo == 1 and "no_existe.txt" in err and "Traceback" not in err
    assert copias(raiz) == []


# --- tope mensual ---------------------------------------------------------------------------


def test_tope_mensual_de_copias(raiz, archivo, capsys):
    for n in range(3):
        assert archivar(capsys, raiz, f"{URL}-{n}", archivo)[0] == 0
    codigo, _, err = archivar(capsys, raiz, f"{URL}-3", archivo)
    assert codigo == 1 and "tope_copias_mes" in err and "3" in err
    assert len(copias(raiz)) == 3
    # una copia que ya existe sigue siendo un no-op aunque se llegó al tope
    assert archivar(capsys, raiz, f"{URL}-0", archivo)[0] == 0


def test_el_tope_cuenta_solo_las_copias_del_mismo_mes(raiz, archivo, capsys):
    for n in range(3):
        assert archivar(capsys, raiz, f"{URL}-{n}", archivo, date(2026, 11, 30))[0] == 0
    assert archivar(capsys, raiz, f"{URL}-nueva", archivo)[0] == 0  # diciembre: mes nuevo
    assert len(copias(raiz)) == 4


def test_sin_tope_en_la_config_es_error_claro(raiz, archivo, capsys):
    (raiz / "config" / "pais.json").write_text("{}", encoding="utf-8")
    codigo, _, err = archivar(capsys, raiz, URL, archivo)
    assert codigo == 1 and "tope_copias_mes" in err and "config/pais.json" in err
    assert copias(raiz) == []


def test_el_tope_del_repo_es_60():
    config = json.loads((Path(__file__).resolve().parent.parent / "config" / "pais.json")
                        .read_text(encoding="utf-8"))
    assert config["tope_copias_mes"] == 60  # subido de 30 por orden de la dueña (2026-12-04)


# --- copias_validas --------------------------------------------------------------------------


def test_copias_validas_ignora_lo_alterado_y_lo_que_no_es_copia(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    archivar(capsys, raiz, URL + "-2", archivo)
    malo = fuentes.ruta_copia(raiz, URL + "-2")
    malo.write_text(malo.read_text(encoding="utf-8") + "extra", encoding="utf-8")
    (raiz / "datos" / "fuentes" / "README.md").write_text("nota", encoding="utf-8")
    assert set(fuentes.copias_validas(raiz)) == {URL}
    assert fuentes.copias_validas(raiz / "no_existe") == {}


def test_leer_copia_alterada_levanta_con_el_motivo(raiz, archivo, capsys):
    archivar(capsys, raiz, URL, archivo)
    ruta = fuentes.ruta_copia(raiz, URL)
    ruta.write_text(ruta.read_text(encoding="utf-8").replace("BYD", "Tesla"), encoding="utf-8")
    with pytest.raises(fuentes.CopiaAlterada, match="sha256_texto"):
        fuentes.leer_copia(raiz, URL)
    ruta.write_text("sin cabecera", encoding="utf-8")
    with pytest.raises(fuentes.CopiaAlterada, match="cabecera"):
        fuentes.leer_copia(raiz, URL)


def test_gitattributes_evita_que_git_cambie_los_saltos_de_linea_de_las_copias():
    """Un cambio LF/CRLF al clonar alteraría el cuerpo y rompería `sha256_texto`."""
    texto = (Path(__file__).resolve().parent.parent / ".gitattributes").read_text(encoding="utf-8")
    assert "datos/fuentes/*.txt -text" in texto.splitlines()


# --- validez de la copia: una mutación por comprobación ----------------------------------------


def cabecera(url=URL, via="firecrawl", fecha="2026-12-01", cuerpo=TEXTO, sha=None) -> str:
    sha = fuentes._sha256(cuerpo) if sha is None else sha
    return f"url: {url}\nvia: {via}\nfecha_descarga: {fecha}\nsha256_texto: {sha}\n\n"


def cruda(raiz: Path, contenido: str, url: str = URL, nombre: str | None = None) -> Path:
    ruta = raiz / "datos" / "fuentes" / (nombre or fuentes.nombre_copia(url))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(contenido.encode("utf-8"))
    return ruta


MUTACIONES = [
    ("sin_linea_en_blanco", f"url: {URL}\nvia: firecrawl\nfecha_descarga: 2026-12-01\n"
                            f"sha256_texto: {'0' * 64}\n{TEXTO}", "cabecera"),
    ("falta_una_clave", f"url: {URL}\nvia: firecrawl\nsha256_texto: {'0' * 64}\n\n{TEXTO}",
     "cabecera"),
    ("url_http", cabecera(url="http://energy-storage.example/articulo-1") + TEXTO, "https"),
    ("url_sin_esquema", cabecera(url="energy-storage.example/a") + TEXTO, "https"),
    ("via_distinta", cabecera(via="manual") + TEXTO, "via debe ser firecrawl"),
    ("fecha_mal_escrita", cabecera(fecha="2026-12-1") + TEXTO, "fecha_descarga"),
    ("fecha_imposible", cabecera(fecha="2026-13-01") + TEXTO, "fecha_descarga"),
    ("fecha_vacia", cabecera(fecha="") + TEXTO, "fecha_descarga"),
    ("cuerpo_vacio", cabecera(cuerpo="") , "copia vacía"),
    ("cuerpo_solo_espacios", cabecera(cuerpo=" \n\t") + " \n\t", "copia vacía"),
    ("cuerpo_demasiado_grande", cabecera(cuerpo="a" * (200 * 1024 + 1)) + "a" * (200 * 1024 + 1),
     "200 KB"),
    ("sha_que_no_coincide", cabecera(sha="0" * 64) + TEXTO, "sha256_texto"),
    ("texto_editado", cabecera() + TEXTO.replace("BYD", "Tesla"), "sha256_texto"),
    ("no_utf8", "", "UTF-8"),  # se escribe aparte: bytes latin-1 sueltos
]


@pytest.mark.parametrize("contenido, motivo", [(c, m) for _, c, m in MUTACIONES],
                         ids=[n for n, _, _ in MUTACIONES])
def test_toda_mutacion_de_la_copia_se_detecta_en_lectura_y_en_validar(raiz, contenido, motivo):
    ruta = raiz / "datos" / "fuentes" / fuentes.nombre_copia(URL)
    ruta.parent.mkdir(parents=True)
    if motivo == "UTF-8":
        ruta.write_bytes(b"url: x\n\n\xe1\xf1o")
    else:
        ruta.write_bytes(contenido.encode("utf-8"))
    with pytest.raises(fuentes.CopiaAlterada, match=motivo):
        fuentes.leer_copia(raiz, URL)
    assert fuentes.copias_validas(raiz) == {}
    errores = fuentes.errores_copias(raiz)
    assert len(errores) == 1 and ruta.name in errores[0] and motivo in errores[0]


def test_la_copia_buena_no_da_errores(raiz):
    cruda(raiz, cabecera() + TEXTO)
    assert fuentes.errores_copias(raiz) == []
    assert fuentes.leer_copia(raiz, URL).cuerpo == TEXTO


def test_un_archivo_con_nombre_que_no_corresponde_a_su_url_es_invalido(raiz):
    cruda(raiz, cabecera() + TEXTO, nombre="0123456789abcdef.txt")
    errores = fuentes.errores_copias(raiz)
    assert len(errores) == 1 and "el nombre no corresponde" in errores[0]
    assert fuentes.copias_validas(raiz) == {}


def test_la_cabecera_con_otra_url_que_el_nombre_es_invalida(raiz):
    cruda(raiz, cabecera(url="https://otro.example/x") + TEXTO,
          nombre=fuentes.nombre_copia(URL))
    with pytest.raises(fuentes.CopiaAlterada, match="el nombre no corresponde"):
        fuentes.leer_copia(raiz, URL)


def test_errores_copias_ignora_lo_que_no_es_una_copia(raiz):
    carpeta = raiz / "datos" / "fuentes"
    carpeta.mkdir(parents=True)
    (carpeta / "README.md").write_text("nota", encoding="utf-8")
    (carpeta / ".tmp-abc").write_text("a medias", encoding="utf-8")
    assert fuentes.errores_copias(raiz) == []
    assert fuentes.errores_copias(raiz / "no_existe") == []


def test_errores_copias_falla_si_un_mes_pasa_el_tope(raiz):
    for n in range(3):
        fuentes.guardar(raiz, f"{URL}-{n}", TEXTO, date(2026, 12, 1))
    assert fuentes.errores_copias(raiz) == []  # tope 3: justo
    fuentes.guardar(raiz, f"{URL}-3", TEXTO, date(2026, 12, 15))
    errores = fuentes.errores_copias(raiz)
    assert len(errores) == 1 and "4 copias" in errores[0] and "2026-12" in errores[0]
    assert "tope_copias_mes (3)" in errores[0]


def test_el_tope_se_cuenta_por_mes_y_no_en_total(raiz):
    for n in range(6):
        fuentes.guardar(raiz, f"{URL}-{n}", TEXTO, date(2026, 10 + n % 2, 1 + n))
    assert fuentes.errores_copias(raiz) == []  # 3 en octubre y 3 en noviembre


def test_sin_tope_en_la_config_solo_se_comprueba_la_validez(raiz):
    (raiz / "config" / "pais.json").write_text("{}", encoding="utf-8")
    for n in range(5):
        fuentes.guardar(raiz, f"{URL}-{n}", TEXTO, date(2026, 12, 1))
    assert fuentes.errores_copias(raiz) == []
