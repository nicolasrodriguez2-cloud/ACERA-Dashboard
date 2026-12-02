"""Cruces de nombres: regla de cruce (spec, sección 2) y `datos/cruces.csv`."""
import csv
import json
from datetime import date
from pathlib import Path

import pytest

from acera import cruces, entradas
from acera.cli import main
from acera.identidad import Registro, escribir_estado
from acera.normalizar import normalizar
from acera.registro import FilaRegistro

RAIZ = Path(__file__).resolve().parent.parent
HOY = date(2026, 12, 2)
URL = ("https://energia.gob.cl/sites/default/files/documentos/"
       "reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf")
CONFIG = {"tolerancia": 0.15, "plantilla_url_reporte": URL}


def fila(nombre, grupo, region, comuna, mwh, anterior="", estado="operacion", mw=None):
    return FilaRegistro(mes="2026-10", nombre=nombre, nombre_anterior=anterior, grupo=grupo,
                        region=region, comuna=comuna, mw=mw, mwh=float(mwh), estado=estado,
                        fecha_prevista="")


def proyecto(id, nombre, titular, region, mwh, estado="En Operación", mw_alm=None):
    return Registro(id=id, clave_url="", nombre=nombre, titular=titular,
                    nombre_norm=normalizar(nombre), titular_norm=normalizar(titular),
                    region=region, tecnologia="Almacenamiento", estado=estado, mw_alm=mw_alm,
                    mwh=mwh, retirado=False)


ESTELA = fila("BESS Estela", "Zelestra Energy", "Tarapacá", "Pozo Almonte", 935,
              anterior="BESS PFV Aurora Solar")
OBSERVATORIO = fila("BESS - PFV Observatorio del Verano", "Verano Energy", "O'Higgins",
                    "Marchihue", 607, estado="construccion")
ELENA = fila("BESS Elena Fase I", "Grenergy", "Antofagasta", "María Elena", 3010)
REGISTRO = [ESTELA, OBSERVATORIO, ELENA]

P_ESTELA = proyecto("P0099", "BESS Estela", "Tamarugal Solar SpA", "Tarapacá", 935.0)
P_LAYLA = proyecto("P0806", "Parque Fotovoltaico Layla del Verano", "LAYLA DE VERANO SPA",
                   "O'Higgins", 600.0, estado="Aprobado")
P_ELENA = proyecto("P0098", "BESS Elena Fase I", "Solar Elena SpA", "Antofagasta", 3.01)
MAPA = [P_ESTELA, P_LAYLA, P_ELENA]
GRUPOS = {"Grenergy": ("GR ",), "Verano Energy": ("verano",)}


def evaluar(nombre, registro=REGISTRO, proyectos=MAPA, grupos=GRUPOS, config=CONFIG, **kw):
    return cruces.evaluar(nombre, registro, proyectos, grupos, config, HOY, **kw)


def test_aurora_cruza_estela_por_nombre_anterior():
    c = evaluar("Aurora")
    assert isinstance(c, cruces.Cruce)
    assert (c.id_proyecto, c.fuerza) == ("P0099", "fuerte")
    assert "nombre" in c.anclas and "region" in c.anclas
    assert c.nombre_comercial == "Aurora" and c.nombre_registro == "BESS Estela"
    assert c.estado_distinto is False
    assert c.mes_registro == "2026-10" and c.fecha == "2026-12-02"
    assert c.fuente_url == ("https://energia.gob.cl/sites/default/files/documentos/"
                            "reporte_de_proyectos_-_octubre_2026.pdf")
    assert c.cita == "BESS Estela (Ex-BESS PFV Aurora Solar) | Zelestra Energy | Tarapacá | " \
                     "Pozo Almonte | 935 MWh"


def test_nombre_identico_y_region_basta():
    c = evaluar("BESS Elena Fase I")
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0098"
    assert c.fuerza == "fuerte"
    assert c.anclas[:2] == ("nombre", "region")
    assert "mwh_unidad" in c.anclas  # el mapa trae 3,01 donde el registro dice 3.010 MWh
    assert c.cita.endswith("María Elena | 3.010 MWh")


def test_observatorio_cruza_layla_como_debil():
    c = evaluar("Observatorio del Verano")
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0806"
    assert c.fuerza == "debil"
    assert c.estado_distinto is True  # el mapa dice Aprobado, el registro construcción
    assert c.anclas == ("region", "mwh", "grupo")


def test_grupo_conocido_por_patron_es_fuerte():
    # el titular "GR Alfa" no trae el nombre del grupo: solo grupos.csv ("GR ") lo relaciona
    reg = [fila("BESS Cumbre Norte", "Grenergy", "Atacama", "Copiapó", 500)]
    mapa = [proyecto("P0500", "BESS Mirador del Desierto", "GR Alfa SpA", "Atacama", 520.0)]
    c = evaluar("Cumbre Norte", reg, mapa)
    assert isinstance(c, cruces.Cruce) and c.fuerza == "fuerte"
    assert c.anclas == ("region", "mwh", "grupo")
    # sin la entrada en grupos.csv no hay ancla de grupo
    assert evaluar("Cumbre Norte", reg, mapa, grupos={}) == "anclas_insuficientes"


def test_tolerancia_de_totales_no_toca_los_cruces_pero_tolerancia_cifras_si():
    """`tolerancia` es solo el control de totales del CSV; el ancla A3 usa `tolerancia_cifras`."""
    mapa = [proyecto("P0806", "Parque Fotovoltaico Layla del Verano", "LAYLA DE VERANO SPA",
                     "O'Higgins", 700.0, estado="Aprobado")]  # 15,3 % sobre los 607 del registro
    assert evaluar("Observatorio del Verano", proyectos=mapa) == "sin_candidato"
    assert evaluar("Observatorio del Verano", proyectos=mapa,
                   config={**CONFIG, "tolerancia": 0.3}) == "sin_candidato"
    c = evaluar("Observatorio del Verano", proyectos=mapa,
                config={**CONFIG, "tolerancia_cifras": 0.2})
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0806" and "mwh" in c.anclas
    # sin ninguna de las dos claves en la config sigue valiendo 0,15
    assert isinstance(evaluar("Observatorio del Verano", config={"plantilla_url_reporte": URL}),
                      cruces.Cruce)


def test_la_pista_de_mwh_de_la_fuente_usa_tolerancia_cifras():
    assert evaluar("Observatorio del Verano", mwh=700.0) == "sin_registro"
    assert evaluar("Observatorio del Verano", mwh=700.0,
                   config={**CONFIG, "tolerancia": 0.5}) == "sin_registro"
    assert isinstance(evaluar("Observatorio del Verano", mwh=700.0,
                              config={**CONFIG, "tolerancia_cifras": 0.2}), cruces.Cruce)


def test_una_sola_funcion_de_formato_de_cifras():
    from acera import capacidades
    assert capacidades.formato is cruces.formato_mwh
    assert cruces.formato_mwh(3010.0) == "3.010" and cruces.formato_mwh(643.875) == "643,875"
    assert cruces._cita(fila("BESS X", "G", "Atacama", "C", 643.875)).endswith("| 643,875 MWh")


def test_dos_candidatos_no_cruzan():
    otro = proyecto("P0807", "BESS Santa Rosa", "Otra SpA", "O'Higgins", 590.0)
    assert evaluar("Observatorio del Verano", proyectos=MAPA + [otro]) == "candidatos_multiples"


def test_nombre_generico_no_cruza():
    reg = REGISTRO + [fila("BESS Solar Norte", "Atlas", "Atacama", "Copiapó", 200)]
    assert evaluar("Solar Norte", reg) in ("anclas_insuficientes", "sin_registro")


def test_ordinal_no_se_mezcla():
    reg = [fila("BESS Arica II", "Enel", "Arica y Parinacota", "Arica", 400)]
    mapa = [proyecto("P0300", "BESS Arica II", "Enel Green Power SpA", "Arica y Parinacota", 400.0)]
    assert evaluar("BESS Arica", reg, mapa) == "sin_registro"
    assert isinstance(evaluar("BESS Arica II", reg, mapa), cruces.Cruce)
    # y al revés: el registro trae la primera etapa
    reg1 = [fila("BESS Arica", "Enel", "Arica y Parinacota", "Arica", 400)]
    assert evaluar("BESS Arica II", reg1, mapa) == "sin_registro"


def test_cuatro_prefijos_de_tipo_se_ignoran():
    reg = [fila("BESS Parque Fotovoltaico Planchón", "Grenergy", "Maule", "Teno", 300,
                estado="construccion")]
    mapa = [proyecto("P0400", "Parque Fotovoltaico Planchón", "GR Planchón SpA", "Maule", 300.0,
                     estado="En Construcción")]
    nucleo = cruces.nombre_nucleo
    assert nucleo("Parque Fotovoltaico Planchón", CONFIG) == nucleo(
        "BESS Parque Fotovoltaico Planchón", CONFIG) == frozenset({"planchon"})
    assert nucleo("PFV Planchón", CONFIG) == nucleo("PMGD Planchón", CONFIG) == frozenset(
        {"planchon"})
    for nombre in ("Parque Fotovoltaico Planchón", "BESS Parque Fotovoltaico Planchón"):
        c = evaluar(nombre, reg, mapa)
        assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0400"


def test_oasis_paraguas_no_cruza():
    mapa = MAPA + [proyecto("P0700", "Oasis de Atacama Fase 1", "Atlas SpA", "Antofagasta", 1.0)]
    assert evaluar("Oasis de Atacama", REGISTRO, mapa) == "sin_registro"


def test_nombre_distintivo_inexistente_y_sin_candidato():
    assert evaluar("Cerro Pelado") == "sin_registro"
    mapa_sin = [P_LAYLA, P_ELENA]  # el registro trae Estela pero el mapa no
    assert evaluar("Aurora", proyectos=mapa_sin) == "sin_candidato"


def test_registro_ambiguo_con_dos_filas_y_pistas_que_lo_resuelven():
    reg = [fila("BESS Cerro Alto", "Atlas", "Atacama", "Copiapó", 200),
           fila("BESS Cerro Alto", "Enel", "Coquimbo", "La Serena", 300)]
    mapa = [proyecto("P0600", "BESS Cerro Alto", "Atlas SpA", "Atacama", 200.0),
            proyecto("P0601", "BESS Cerro Alto", "Enel SpA", "Coquimbo", 300.0)]
    assert evaluar("Cerro Alto", reg, mapa) == "registro_ambiguo"
    c = evaluar("Cerro Alto", reg, mapa, region="Coquimbo")
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0601"
    assert evaluar("Cerro Alto", reg, mapa, mwh=1000.0) == "sin_registro"


def test_usa_solo_el_mes_mas_reciente_del_registro():
    viejo = fila("BESS Estela", "Zelestra Energy", "Tarapacá", "Pozo Almonte", 100,
                 anterior="BESS PFV Aurora Solar")
    viejo = FilaRegistro(**{**viejo.__dict__, "mes": "2026-09"})
    c = evaluar("Aurora", [viejo, ESTELA])
    assert isinstance(c, cruces.Cruce) and c.mes_registro == "2026-10"


def test_config_sin_palabras_usa_los_valores_por_defecto_y_el_real_las_trae():
    assert "palabras_tipo" not in CONFIG
    assert cruces.nombre_nucleo("BESS PFV Aurora Solar", CONFIG) == frozenset({"aurora", "solar"})
    real = json.loads((RAIZ / "config" / "pais.json").read_text(encoding="utf-8"))
    assert {"bess", "pfv", "pmgd", "parque", "fotovoltaico"} <= set(real["palabras_tipo"])
    assert {"solar", "fase", "norte"} <= set(real["palabras_genericas"])
    assert cruces.nombre_nucleo("BESS PFV Aurora Solar", real) == frozenset({"aurora", "solar"})


def test_config_acepta_palabras_opcionales_y_las_valida():
    base = json.loads((RAIZ / "config" / "pais.json").read_text(encoding="utf-8"))
    assert entradas._validar_config(base) == []
    sin = {k: v for k, v in base.items() if k not in ("palabras_tipo", "palabras_genericas")}
    assert entradas._validar_config(sin) == []
    mala = {**base, "palabras_tipo": "bess"}
    assert any("palabras_tipo" in p for p in entradas._validar_config(mala))
    mala = {**base, "palabras_genericas": [1]}
    assert any("palabras_genericas" in p for p in entradas._validar_config(mala))


def test_guardar_y_cargar_no_duplica_el_par(tmp_path):
    c = evaluar("Aurora")
    cruces.guardar(tmp_path, c)
    cruces.guardar(tmp_path, c)
    cruces.guardar(tmp_path, evaluar("BESS Elena Fase I"))
    cruces.guardar(tmp_path, evaluar("Estela"))  # otro nombre del mismo proyecto: otra fila
    cargados = cruces.cargar(tmp_path)
    assert len(cargados) == 3
    assert cargados[0] == c
    assert [x.nombre_comercial for x in cargados] == ["Aurora", "BESS Elena Fase I", "Estela"]
    with open(tmp_path / "datos" / "cruces.csv", encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == [
            "id_proyecto", "nombre_comercial", "nombre_registro", "anclas", "fuerza",
            "estado_distinto", "mes_registro", "fuente_url", "cita", "fecha"]
    assert not [p for p in (tmp_path / "datos").iterdir() if p.name.startswith(".tmp-")]


def test_cruce_ya_no_se_sostiene(tmp_path):
    cruces.guardar(tmp_path, evaluar("Observatorio del Verano"))
    cruces.guardar(tmp_path, evaluar("Aurora"))
    assert cruces.ya_no_se_sostienen(tmp_path, REGISTRO, MAPA, GRUPOS, CONFIG) == []
    cambiado = [fila("BESS - PFV Observatorio del Verano", "Verano Energy", "O'Higgins",
                     "Marchihue", 900, estado="construccion") if f is OBSERVATORIO else f
                for f in REGISTRO]
    perdidos = cruces.ya_no_se_sostienen(tmp_path, cambiado, MAPA, GRUPOS, CONFIG)
    assert [c.id_proyecto for c in perdidos] == ["P0806"]
    # el archivo no se toca
    assert len(cruces.cargar(tmp_path)) == 2


def _registro_con_dos_aurora():
    """Dos filas del registro con "Aurora" en el nombre: sin pista el nombre es ambiguo; con la
    región o el MWh de la fuente, no."""
    otra = fila("BESS Aurora", "Otro Grupo", "Antofagasta", "Calama", 120)
    return [ESTELA, OBSERVATORIO, ELENA, otra]


def test_cruce_guardado_con_pista_no_da_falsa_alarma_en_ya_no_se_sostienen(tmp_path):
    registro = _registro_con_dos_aurora()
    assert evaluar("Aurora", registro) == "registro_ambiguo"
    c = evaluar("Aurora", registro, region="Tarapacá")  # la fuente decía "en Tarapacá"
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0099"
    cruces.guardar(tmp_path, c)
    assert cruces.ya_no_se_sostienen(tmp_path, registro, MAPA, GRUPOS, CONFIG) == []
    # con la pista del MWh pasa lo mismo
    cruces.guardar(tmp_path, evaluar("Aurora", registro, mwh=935))
    assert cruces.ya_no_se_sostienen(tmp_path, registro, MAPA, GRUPOS, CONFIG) == []


def test_cruce_con_pista_se_pierde_si_la_fila_del_registro_desaparece_o_cambia_de_nombre(tmp_path):
    registro = _registro_con_dos_aurora()
    cruces.guardar(tmp_path, evaluar("Aurora", registro, region="Tarapacá"))
    sin_estela = [f for f in registro if f is not ESTELA]
    assert [c.id_proyecto for c in cruces.ya_no_se_sostienen(
        tmp_path, sin_estela, MAPA, GRUPOS, CONFIG)] == ["P0099"]
    # un mes más nuevo sin la fila también lo pierde: solo vale el último mes del registro
    nuevo = [FilaRegistro(**{**f.__dict__, "mes": "2026-11"}) for f in sin_estela]
    assert [c.id_proyecto for c in cruces.ya_no_se_sostienen(
        tmp_path, registro + nuevo, MAPA, GRUPOS, CONFIG)] == ["P0099"]


def test_mes_de_url_es_lo_inverso_de_la_url_de_la_fuente():
    url = cruces._url_fuente(CONFIG, "2026-10")
    assert cruces.mes_de_url(CONFIG, url) == "2026-10"
    assert cruces.mes_de_url(CONFIG, url.replace("octubre", "diciembre")) == "2026-12"
    assert cruces.mes_de_url(CONFIG, "https://otro.cl/nota.html") is None
    assert cruces.mes_de_url(CONFIG, url.replace("octubre", "brumario")) is None
    assert cruces.mes_de_url({}, url) is None


def test_mes_de_url_no_acepta_digitos_no_ascii():
    url = cruces._url_fuente(CONFIG, "2026-10")
    assert cruces.mes_de_url(CONFIG, url.replace("2026", "٢٠٢٦")) is None
    assert not cruces._mes_valido("٢٠٢٦-١٠")


def _con_estado(raiz, proyectos):
    escribir_estado(raiz / "estado", proyectos)


def test_misma_cita_compara_el_mwh_como_numero_y_el_resto_como_texto():
    base = "BESS X | G | Tarapacá | Pozo Almonte | 3,01 MWh"
    assert cruces.misma_cita(base, base)
    assert cruces.misma_cita(base, base.replace("3,01 MWh", "3,010 MWh"))
    assert cruces.misma_cita(base, base.replace(" | ", "  |  "))  # espacios de más
    assert cruces.misma_cita("A | B | C | D | 3.010 MWh", "A | B | C | D | 3010 MWh")
    assert not cruces.misma_cita(base, base.replace("3,01 MWh", "3,02 MWh"))
    assert not cruces.misma_cita(base, base.replace("Tarapacá", "Atacama"))
    assert not cruces.misma_cita(base, "algo que no es una línea del registro")
    assert cruces.misma_cita("texto  libre", "texto libre")  # sin la forma de línea: por texto


def test_errores_id_inexistente_fuerza_y_columnas(tmp_path):
    _con_estado(tmp_path, MAPA)
    assert cruces.errores(tmp_path) == []  # sin cruces.csv
    cruces.guardar(tmp_path, evaluar("Aurora"))
    assert cruces.errores(tmp_path) == []
    ruta = tmp_path / "datos" / "cruces.csv"
    texto = ruta.read_text(encoding="utf-8")
    ruta.write_text(texto.replace("P0099", "P9999"), encoding="utf-8")
    assert any("P9999" in e and "no existe" in e for e in cruces.errores(tmp_path))
    ruta.write_text(texto.replace(",fuerte,", ",medio,"), encoding="utf-8")
    assert any("fuerza" in e for e in cruces.errores(tmp_path))
    ruta.write_text("id_proyecto,nombre\nP0099,Aurora\n", encoding="utf-8")
    assert any("columnas" in e for e in cruces.errores(tmp_path))


def _cruces_en_disco(tmp_path, *nombres):
    _proyecto_en_disco(tmp_path)
    for n in nombres:
        cruces.guardar(tmp_path, evaluar(n))
    assert cruces.errores(tmp_path) == []
    return tmp_path / "datos" / "cruces.csv"


def _editar(ruta, antes, despues):
    texto = ruta.read_text(encoding="utf-8")
    assert antes in texto
    ruta.write_text(texto.replace(antes, despues), encoding="utf-8")


def test_errores_los_cruces_legitimos_pasan_con_registro_y_mapa_en_disco(tmp_path):
    _cruces_en_disco(tmp_path, "Aurora", "Observatorio del Verano", "BESS Elena Fase I")


def test_errores_mes_registro_con_formato_invalido_y_cargar_no_revienta(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    for malo in ("2026-13", "2026-00", "26-10", "octubre", ""):
        _editar(ruta, ",2026-10,", f",{malo},")
        assert any("mes_registro" in e for e in cruces.errores(tmp_path)), malo
        with pytest.raises(ValueError, match="mes_registro"):
            cruces.cargar(tmp_path)
        _editar(ruta, f",{malo},", ",2026-10,")
    assert cruces._url_fuente(CONFIG, "2026-13") == ""  # sin IndexError


def test_errores_fecha_invalida(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    _editar(ruta, ",2026-12-02\n", ",ayer\n")
    assert any("fecha" in e for e in cruces.errores(tmp_path))
    _editar(ruta, ",ayer\n", ",2026-02-30\n")
    assert any("fecha" in e for e in cruces.errores(tmp_path))


def test_errores_fuente_url_debe_ser_la_del_reporte_de_ese_mes(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    _editar(ruta, "https://energia.gob.cl/", "https://evil.example/")
    assert any("fuente_url" in e for e in cruces.errores(tmp_path))
    _editar(ruta, "https://evil.example/", "https://energia.gob.cl/")
    _editar(ruta, "octubre_2026.pdf", "septiembre_2026.pdf")  # otro mes que mes_registro
    assert any("fuente_url" in e for e in cruces.errores(tmp_path))


def test_errores_cita_debe_ser_la_linea_del_registro(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    _editar(ruta, "Pozo Almonte | 935 MWh", "Pozo Almonte | 9.350 MWh")
    assert any("cita" in e for e in cruces.errores(tmp_path))
    _editar(ruta, "Pozo Almonte | 9.350 MWh", "Pozo Almonte | 935 MWh")
    _editar(ruta, ",BESS Estela,", ",BESS Inventado,")  # nombre_registro que no está en el mes
    assert any("nombre_registro" in e or "cita" in e for e in cruces.errores(tmp_path))


def test_errores_nombre_comercial_con_saltos_de_linea_o_control(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    for malo in ("Aurora\nBESS Elena", "Aurora\x00", "Aurora\t2"):
        texto = ruta.read_text(encoding="utf-8")
        import io
        filas = list(csv.reader(io.StringIO(texto)))
        filas[1][1] = malo
        salida = io.StringIO()
        csv.writer(salida, lineterminator="\n").writerows(filas)
        ruta.write_text(salida.getvalue(), encoding="utf-8")
        assert any("nombre_comercial" in e for e in cruces.errores(tmp_path)), repr(malo)
        filas[1][1] = "Aurora"
        salida = io.StringIO()
        csv.writer(salida, lineterminator="\n").writerows(filas)
        ruta.write_text(salida.getvalue(), encoding="utf-8")


def test_errores_un_cruce_debil_editado_a_fuerte_no_bloquea_pero_no_cuenta(tmp_path):
    """R13: la fuerza guardada puede derivar, así que `validar` no la juzga; pero los consumidores
    solo usan la fuerza de HOY (`vigentes`), así que editar el CSV no sube un cruce débil."""
    ruta = _cruces_en_disco(tmp_path, "Observatorio del Verano")
    assert ",debil," in ruta.read_text(encoding="utf-8")
    _editar(ruta, ",debil,", ",fuerte,")
    assert cruces.errores(tmp_path) == []
    assert [(c.id_proyecto, c.fuerza) for c in cruces.vigentes_de(tmp_path)] == [("P0806", "debil")]


def test_errores_con_el_ancla_nombre_la_fuerza_debe_ser_fuerte(tmp_path):
    """Lo único de la fuerza que no deriva: el nombre idéntico siempre es fuerte."""
    ruta = _cruces_en_disco(tmp_path, "BESS Elena Fase I")
    assert "nombre" in cruces.cargar(tmp_path)[0].anclas
    _editar(ruta, ",fuerte,", ",debil,")
    assert any("ancla nombre" in e and "fuerte" in e for e in cruces.errores(tmp_path))


def test_errores_un_cruce_inventado_que_no_cruza_no_bloquea_pero_no_cuenta(tmp_path):
    """La fila de la finding: "Bolero **x**" -> P0083, con otro nombre de registro y datos falsos.
    Cita y nombre_registro sí están en el registro, así que `validar` no puede distinguirla de una
    deriva; lo que importa es que ningún consumidor la cuente (`vigentes`)."""
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    linea = ("P0098,Bolero **x**,BESS Elena Fase I,nombre;region,fuerte,0,2026-10,"
             f"{cruces._url_fuente(CONFIG, '2026-10')},{cruces._cita(ELENA)},2026-12-02\n")
    ruta.write_text(ruta.read_text(encoding="utf-8") + linea, encoding="utf-8")
    assert cruces.errores(tmp_path) == []
    assert [c.nombre_comercial for c in cruces.vigentes_de(tmp_path)] == ["Aurora"]
    assert [c.nombre_comercial for c in
            cruces.ya_no_se_sostienen(tmp_path, REGISTRO, MAPA, GRUPOS, CONFIG)] == ["Bolero **x**"]


def test_errores_un_cruce_que_hoy_lleva_a_otro_proyecto_no_bloquea_pero_no_cuenta(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    _editar(ruta, "P0099,", "P0098,")  # el nombre cruza P0099, no P0098
    assert cruces.errores(tmp_path) == []
    assert cruces.vigentes_de(tmp_path) == []
    assert [c.id_proyecto for c in
            cruces.ya_no_se_sostienen(tmp_path, REGISTRO, MAPA, GRUPOS, CONFIG)] == ["P0098"]


def test_errores_nombre_registro_o_cita_que_no_estan_en_el_registro_si_bloquean(tmp_path):
    ruta = _cruces_en_disco(tmp_path, "Aurora")
    _editar(ruta, ",BESS Estela,", ",BESS Inventado,")
    assert any("nombre_registro" in e and "Inventado" in e for e in cruces.errores(tmp_path))


def test_con_deriva_informa_el_cambio_de_anclas_sin_bloquear(tmp_path):
    """Si ACERA mueve el MWh del mapa, el cruce sigue al mismo proyecto con otras anclas: va al PR."""
    ruta = _cruces_en_disco(tmp_path, "BESS Elena Fase I")
    assert cruces.con_deriva(tmp_path, REGISTRO, MAPA, GRUPOS, CONFIG) == []
    cambiado = [proyecto("P0098", "BESS Elena Fase I", "Solar Elena SpA", "Antofagasta", 3010.0)
                if p is P_ELENA else p for p in MAPA]
    deriva = cruces.con_deriva(tmp_path, REGISTRO, cambiado, GRUPOS, CONFIG)
    assert [c.id_proyecto for c, _ in deriva] == ["P0098"] and "anclas" in deriva[0][1]
    assert cruces.errores(tmp_path) == []
    assert ruta.is_file() and len(cruces.cargar(tmp_path)) == 1


def test_errores_grupos_csv_por_linea(tmp_path):
    _proyecto_en_disco(tmp_path)
    assert cruces.errores(tmp_path) == []
    (tmp_path / "datos" / "grupos.csv").write_text(
        'grupo,titular_contiene\nGrenergy,"GR "\n,verano\nVerano Energy,\nOtro,x,y\n',
        encoding="utf-8")
    problemas = cruces.errores(tmp_path)
    assert [n for n in (3, 4, 5) if any(f"línea {n}" in e and "grupos.csv" in e for e in problemas)] \
        == [3, 4, 5]
    (tmp_path / "datos" / "grupos.csv").write_text("a,b\n", encoding="utf-8")
    assert any("grupos.csv" in e and "columnas" in e for e in cruces.errores(tmp_path))


def test_cli_cruzar_nombres_rechaza_nombres_con_caracteres_de_control(tmp_path, capsys):
    _proyecto_en_disco(tmp_path)
    codigo = main(["cruzar-nombres", "--nombre", "Aurora\nBESS Elena", "--raiz", str(tmp_path)])
    assert codigo == 2 and "nombre" in capsys.readouterr().err
    assert not (tmp_path / "datos" / "cruces.csv").exists()


def test_errores_un_nombre_comercial_en_dos_proyectos(tmp_path):
    _con_estado(tmp_path, MAPA)
    cruces.guardar(tmp_path, evaluar("Aurora"))
    ruta = tmp_path / "datos" / "cruces.csv"
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    ruta.write_text("\n".join(lineas + [lineas[1].replace("P0099", "P0098")]) + "\n",
                    encoding="utf-8")
    assert any("Aurora" in e and "más de un proyecto" in e for e in cruces.errores(tmp_path))


def test_cargar_grupos(tmp_path):
    (tmp_path / "datos").mkdir()
    (tmp_path / "datos" / "grupos.csv").write_text(
        'grupo,titular_contiene\nGrenergy,"GR "\nVerano Energy,verano\nGrenergy,grenergy\n',
        encoding="utf-8")
    assert cruces.cargar_grupos(tmp_path) == {"Grenergy": ("GR ", "grenergy"),
                                             "Verano Energy": ("verano",)}
    assert cruces.cargar_grupos(tmp_path / "otra") == {}


def test_grupos_csv_del_repo_trae_los_dos_grupos_semilla():
    grupos = cruces.cargar_grupos(RAIZ)
    assert "GR " in grupos["Grenergy"] and "verano" in grupos["Verano Energy"]


def _proyecto_en_disco(tmp_path, registro=REGISTRO, mapa=MAPA):
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / "pais.json").write_text(
        (RAIZ / "config" / "pais.json").read_text(encoding="utf-8"), encoding="utf-8")
    _con_estado(tmp_path, mapa)
    from acera import registro as reg
    reg._guardar(tmp_path, registro)
    (tmp_path / "datos").mkdir(exist_ok=True)
    (tmp_path / "datos" / "grupos.csv").write_text(
        'grupo,titular_contiene\nGrenergy,"GR "\nVerano Energy,verano\n', encoding="utf-8")


def test_cli_cruzar_nombres_sin_cruce_imprime_motivo(tmp_path, capsys):
    _proyecto_en_disco(tmp_path)
    assert main(["cruzar-nombres", "--nombre", "Cerro Pelado", "--raiz", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "no cruza: sin_registro"
    assert not (tmp_path / "datos" / "cruces.csv").exists()


def test_cli_cruzar_nombres_guarda_e_imprime_el_cruce(tmp_path, capsys):
    _proyecto_en_disco(tmp_path)
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--raiz", str(tmp_path)]) == 0
    salida = capsys.readouterr().out
    assert "P0099" in salida and "fuerte" in salida and "Aurora" in salida
    assert len(cruces.cargar(tmp_path)) == 1
    # de nuevo: no duplica
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--raiz", str(tmp_path)]) == 0
    assert len(cruces.cargar(tmp_path)) == 1


def test_cli_cruzar_nombres_con_pistas(tmp_path, capsys):
    _proyecto_en_disco(tmp_path)
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--region", "Biobío",
                 "--raiz", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "no cruza: sin_registro"
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--mwh", "930", "--region", "Tarapacá",
                 "--raiz", str(tmp_path)]) == 0
    assert "P0099" in capsys.readouterr().out


def test_cli_cruzar_nombres_sin_datos_sale_con_2(tmp_path, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pais.json").write_text(
        (RAIZ / "config" / "pais.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--raiz", str(tmp_path)]) == 2
    assert "registro_ministerio.csv" in capsys.readouterr().err
    _proyecto_en_disco(tmp_path, mapa=[])
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--raiz", str(tmp_path)]) == 2
    assert main(["cruzar-nombres", "--nombre", "Aurora", "--region", "Narnia",
                 "--raiz", str(tmp_path)]) == 2


# --- ronda de arreglos: ordinales frente al mapa y bordes de la regla -------------------------

def _enel(nombre, mwh=400.0, id="P1", region="Arica y Parinacota", titular="Enel Green Power SpA",
          estado="En Operación"):
    return proyecto(id, nombre, titular, region, mwh, estado=estado)


def _reg_enel(nombre, mwh=400, region="Arica y Parinacota"):
    return fila(nombre, "Enel Green Power", region, "Arica", mwh)


def test_ordinal_del_registro_frente_al_mapa_no_se_mezcla():
    # registro sin ordinal, mapa con ordinal: misma región, mismo MWh, mismo grupo
    assert evaluar("BESS Arica", [_reg_enel("BESS Arica")],
                   [_enel("BESS Arica II")]) == "sin_candidato"
    # y al revés
    assert evaluar("BESS Arica II", [_reg_enel("BESS Arica II")],
                   [_enel("BESS Arica")]) == "sin_candidato"
    assert evaluar("BESS Arica II", [_reg_enel("BESS Arica II")],
                   [_enel("BESS Arica III")]) == "sin_candidato"
    # el ordinal correcto sigue cruzando y la otra etapa no bloquea
    c = evaluar("BESS Arica II", [_reg_enel("BESS Arica II")],
                [_enel("BESS Arica"), _enel("BESS Arica II", id="P2")])
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P2"


def test_mismo_nombre_en_dos_proyectos_de_la_misma_region():
    mapa = [_enel("BESS Arica"), _enel("BESS Arica", id="P2")]
    assert evaluar("BESS Arica", [_reg_enel("BESS Arica")], mapa) == "candidatos_multiples"


def test_proyecto_retirado_no_cruza():
    retirado = _enel("BESS Arica")
    retirado.retirado = True
    assert evaluar("BESS Arica", [_reg_enel("BESS Arica")], [retirado]) == "sin_candidato"


def test_mismo_nombre_en_otra_region_no_cruza():
    mapa = [_enel("BESS Arica", region="Tarapacá")]
    assert evaluar("BESS Arica", [_reg_enel("BESS Arica")], mapa) == "sin_candidato"


def test_mwh_sin_grupo_es_anclas_insuficientes():
    mapa = [_enel("BESS Cóndor Austral", titular="Otra Empresa SpA")]
    assert evaluar("BESS Arica", [_reg_enel("BESS Arica")], mapa) == "anclas_insuficientes"


@pytest.mark.parametrize("mwh_mapa,ancla", [(1.14, "mwh_unidad"), (1.16, None), (0.86, "mwh_unidad"),
                                           (0.84, None), (1.0, "mwh_unidad")])
def test_borde_de_la_razon_por_mil(mwh_mapa, ancla):
    # registro 1000 MWh: el mapa en GWh vale 0,001 +-15 % (0,85 a 1,15)
    reg = [fila("BESS Atlas Sur", "Atlas", "Atacama", "Copiapó", 1000)]
    mapa = [proyecto("P0900", "BESS Otro Nombre", "Atlas Chile SpA", "Atacama", mwh_mapa)]
    c = evaluar("Atlas Sur", reg, mapa)
    if ancla is None:
        assert c == "sin_candidato"
    else:
        assert isinstance(c, cruces.Cruce) and c.anclas == ("region", ancla, "grupo")


def test_nombre_generico_no_cruza_exige_sin_registro():
    reg = REGISTRO + [fila("BESS Solar Norte", "Atlas", "Atacama", "Copiapó", 200)]
    assert evaluar("Solar Norte", reg) == "sin_registro"


# --- ronda 2: un candidato con A1 gana a los que solo coinciden por cifra (R8) -----------------

def _andes():
    return proyecto("P0112", "BESS Los Andes", "AES GENER SA", "Antofagasta", 3.0)


def test_a1_unico_gana_aunque_otro_coincida_solo_por_cifra():
    c = evaluar("BESS Elena Fase I", proyectos=MAPA + [_andes()])
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0098"
    assert c.fuerza == "fuerte" and c.anclas[:2] == ("nombre", "region")
    # el orden de los proyectos no importa
    c = evaluar("BESS Elena Fase I", proyectos=[_andes()] + MAPA)
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P0098"


def test_dos_con_a1_siguen_siendo_candidatos_multiples():
    doble = proyecto("P0200", "BESS Elena Fase I", "Otra SpA", "Antofagasta", 3.01)
    assert evaluar("BESS Elena Fase I", proyectos=MAPA + [doble]) == "candidatos_multiples"


def test_sin_a1_dos_candidatos_por_cifra_siguen_sin_cruzar():
    otro = proyecto("P0808", "BESS Santa Rosa", "Otra SpA", "O'Higgins", 590.0)
    otro2 = proyecto("P0809", "BESS Los Nogales", "Verano Energy SpA", "O'Higgins", 610.0)
    assert evaluar("Observatorio del Verano",
                   proyectos=MAPA + [otro, otro2]) == "candidatos_multiples"


def test_a1_con_ordinal_en_conflicto_no_gana_nada():
    # "BESS Arica II" del mapa tiene el ordinal distinto: no es A1 ni candidato; manda la cifra
    mapa = [_enel("BESS Arica II"), proyecto("P2", "BESS Cóndor", "Enel Green Power SpA",
                                             "Arica y Parinacota", 400.0)]
    c = evaluar("BESS Arica", [_reg_enel("BESS Arica")], mapa)
    assert isinstance(c, cruces.Cruce) and c.id_proyecto == "P2"


def test_frase_nucleo_contigua_con_palabra_distintiva_y_5_caracteres():
    cfg = json.loads(Path("config/pais.json").read_text(encoding="utf-8"))
    assert cruces.frase_nucleo("BESS Gran Teno", cfg) == "gran teno"
    assert cruces.frase_nucleo("Parque Fotovoltaico Monte Águila", cfg) == "monte aguila"
    assert cruces.frase_nucleo("BESS Arica II", cfg) == "arica ii"
    assert cruces.frase_nucleo("BESS Solar Norte", cfg) is None  # solo genéricas
    assert cruces.frase_nucleo("BESS Sol", cfg) is None  # menos de 5 caracteres
    assert cruces.frase_nucleo("BESS II", cfg) is None  # solo ordinal
    assert cruces.nombre_nucleo("BESS Gran Teno", cfg) == frozenset({"gran", "teno"})
