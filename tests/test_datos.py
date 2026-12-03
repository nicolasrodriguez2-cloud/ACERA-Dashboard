from datetime import date
from pathlib import Path

import pytest

from acera.datos import (RANGO, TIPOS_FUENTE, Dato, asociar_byd, calcular_revisar_desde,
                         cargar_proveedores, cargar_rechazos, resolver, vencidos)
from acera.identidad import Registro
from acera.normalizar import Alias

CAB_PROV = "id_proyecto,campo,valor,fuente_url,tipo_fuente,fecha,estado,revisar_desde,cita,fecha_fuente\n"
CAB_BYD = "proyecto,titular,rol,MWh_BYD,estado,nota\n"


def escribir(tmp_path: Path, nombre: str, texto: str) -> Path:
    ruta = tmp_path / nombre
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def prov(tmp_path: Path, *filas: str) -> Path:
    return escribir(tmp_path, "proveedores.csv", CAB_PROV + "".join(f + "\n" for f in filas))


def dato(id_="P0001", campo="bateria", valor="CATL", url="https://x/a", tipo="prensa",
         estado="confirmado", interno=False, fecha="2026-11-30", fecha_fuente="",
         revisar_desde="", cita="c", mwh_byd=None) -> Dato:
    return Dato(id_proyecto=id_, campo=campo, valor=valor, fuente_url=url, tipo_fuente=tipo,
                fecha=fecha, estado=estado, revisar_desde=revisar_desde, cita=cita,
                fecha_fuente=fecha_fuente, interno=interno, mwh_byd=mwh_byd)


def reg(id_, nombre, titular="Titular T", retirado=False) -> Registro:
    return Registro(id=id_, clave_url="", nombre=nombre, titular=titular,
                    nombre_norm=nombre.lower(), titular_norm=titular.lower(),
                    region="Atacama", tecnologia="BESS", estado="Aprobado",
                    mw_alm=None, mwh=None, retirado=retirado)


# --- cargar_proveedores ---

def test_cargar_proveedores_lee_filas(tmp_path):
    ruta = prov(tmp_path,
                "P0001,bateria,CATL,https://x/a,oficial,2026-11-30,confirmado,,"
                "\"usa baterías CATL\",2026-10-01",
                "P0002,epc,,,,2026-11-30,sin_dato,2027-02-28,,")
    a, b = cargar_proveedores(ruta)
    assert (a.id_proyecto, a.campo, a.valor, a.tipo_fuente, a.estado) == (
        "P0001", "bateria", "CATL", "oficial", "confirmado")
    assert a.cita == "usa baterías CATL" and a.fecha_fuente == "2026-10-01"
    assert a.interno is False and a.mwh_byd is None
    assert (b.estado, b.revisar_desde, b.fuente_url) == ("sin_dato", "2027-02-28", "")


def test_confirmado_sin_url_es_error(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,,prensa,2026-11-30,confirmado,,c,")
    with pytest.raises(ValueError, match="fila 2.*fuente_url"):
        cargar_proveedores(ruta)


def test_confirmado_publico_sin_cita_es_error(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,https://x/a,prensa,2026-11-30,confirmado,,,")
    with pytest.raises(ValueError, match="fila 2.*cita"):
        cargar_proveedores(ruta)


def test_confirmado_interno_sin_cita_es_valido(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,BYD,https://x/a,interno,2026-11-30,confirmado,,,")
    (d,) = cargar_proveedores(ruta)
    assert d.interno is True and d.cita == ""


def test_tipo_fuente_invalido_es_error(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,https://x/a,blog,2026-11-30,confirmado,,c,")
    with pytest.raises(ValueError, match="tipo_fuente"):
        cargar_proveedores(ruta)


def test_campo_y_estado_invalidos_son_error(tmp_path):
    with pytest.raises(ValueError, match="campo"):
        cargar_proveedores(prov(tmp_path, "P0001,inversor,X,,,2026-11-30,sin_dato,,,"))
    with pytest.raises(ValueError, match="estado"):
        cargar_proveedores(prov(tmp_path, "P0001,bateria,X,,,2026-11-30,quizas,,,"))


def test_fecha_invalida_es_error(tmp_path):
    with pytest.raises(ValueError, match="revisar_desde"):
        cargar_proveedores(prov(tmp_path, "P0001,bateria,,,,2026-11-30,sin_dato,28/02/2027,,"))


# --- resolver ---

def test_oficial_gana_a_prensa_y_se_marca_discrepancia():
    prensa = dato(valor="Huawei", url="https://prensa/n", tipo="prensa")
    oficial = dato(valor="CATL", url="https://sec.cl/d", tipo="oficial")
    empresa = dato(valor="CATL", url="https://catl.com/p", tipo="empresa")
    vigentes, disc = resolver([prensa, oficial, empresa], con_interno=False)
    assert vigentes[("P0001", "bateria")] is oficial
    assert len(disc) == 1
    d = disc[0]
    assert (d["id_proyecto"], d["campo"]) == ("P0001", "bateria")
    assert d["ganador"] is oficial and d["otros"] == [prensa]
    assert set(d["urls"]) == {"https://sec.cl/d", "https://prensa/n"}
    assert d["urls"][0] == "https://sec.cl/d"


def test_misma_valor_en_dos_fuentes_no_es_discrepancia():
    a = dato(valor="CATL", tipo="oficial", url="https://a")
    b = dato(valor="catl", tipo="prensa", url="https://b")
    vigentes, disc = resolver([a, b], con_interno=False)
    assert vigentes[("P0001", "bateria")] is a and disc == []


def test_empate_de_clase_gana_la_fuente_mas_reciente():
    vieja = dato(valor="CATL", url="https://a", fecha_fuente="2025-01-01")
    nueva = dato(valor="BYD", url="https://b", fecha_fuente="2026-06-01")
    vigentes, disc = resolver([nueva, vieja], con_interno=False)
    assert vigentes[("P0001", "bateria")] is nueva
    assert len(disc) == 1 and disc[0]["ganador"] is nueva


def test_interno_gana_solo_con_interno():
    publico = dato(valor="CATL", url="https://sec.cl/d", tipo="oficial")
    interno = dato(valor="BYD", url="", tipo="interno", interno=True, cita="", mwh_byd=100.0)
    con, disc = resolver([publico, interno], con_interno=True)
    assert con[("P0001", "bateria")] is interno
    assert con[("P0001", "bateria")].interno is True
    assert len(disc) == 1
    assert disc[0]["ganador"] is interno and disc[0]["otros"] == [publico]
    assert "https://sec.cl/d" in disc[0]["urls"]
    sin, disc2 = resolver([publico, interno], con_interno=False)
    assert sin[("P0001", "bateria")] is publico and disc2 == []


def test_interno_ignorado_del_todo_sin_interno():
    interno = dato(valor="BYD", url="", tipo="interno", interno=True, cita="")
    vigentes, disc = resolver([interno], con_interno=False)
    assert vigentes == {} and disc == []


def test_inferencia_marcada_no_confirmada():
    inf = dato(valor="CATL", url="https://a https://b", tipo="inferencia")
    vigentes, _ = resolver([inf], con_interno=False)
    v = vigentes[("P0001", "bateria")]
    assert v is inf and v.tipo_fuente == "inferencia"
    # cualquier fuente real la desplaza, aunque sea prensa y la contradiga
    prensa = dato(valor="Huawei", url="https://c", tipo="prensa")
    vigentes2, disc = resolver([inf, prensa], con_interno=False)
    assert vigentes2[("P0001", "bateria")] is prensa
    assert disc == []  # una inferencia no es una fuente que se contradiga


def test_confirmado_gana_a_sin_dato_y_sin_dato_solo_se_conserva():
    sd = dato(valor="", url="", tipo="", estado="sin_dato", revisar_desde="2027-02-28", cita="")
    conf = dato(valor="CATL")
    assert resolver([sd, conf], False)[0][("P0001", "bateria")] is conf
    assert resolver([sd], False)[0][("P0001", "bateria")] is sd


def test_un_dato_vigente_por_id_y_campo():
    datos = [dato(id_="P0001", campo="bateria"), dato(id_="P0001", campo="epc", valor="X"),
             dato(id_="P0002", campo="bateria")]
    vigentes, _ = resolver(datos, False)
    assert set(vigentes) == {("P0001", "bateria"), ("P0001", "epc"), ("P0002", "bateria")}


# --- asociar_byd ---

def byd(tmp_path: Path, *filas: str) -> Path:
    return escribir(tmp_path, "byd_interno.csv", CAB_BYD + "".join(f + "\n" for f in filas))


def test_byd_asocia_por_nombre_normalizado_y_titular(tmp_path):
    regs = [reg("P0001", "BESS Los Andes", "Acme S.A."),
            reg("P0002", "BESS Los Andes", "Otra SpA")]
    ruta = byd(tmp_path, "bess los andes,Acme,proveedor_baterias,\"1.234,5\",confirmado,contrato firmado")
    datos, sin = asociar_byd(ruta, regs, Alias({}))
    assert sin == []
    (d,) = datos
    assert (d.id_proyecto, d.campo, d.valor) == ("P0001", "bateria", "BYD")
    assert (d.tipo_fuente, d.interno, d.fuente_url, d.estado) == ("interno", True, "", "confirmado")
    assert d.mwh_byd == 1234.5 and d.cita == "contrato firmado"


def test_byd_epc_mapea_a_campo_epc(tmp_path):
    regs = [reg("P0001", "BESS Sol")]
    (d,), _ = asociar_byd(byd(tmp_path, "BESS Sol,,epc,,,"), regs, Alias({}))
    assert d.campo == "epc" and d.mwh_byd is None and d.estado == "confirmado"


def test_byd_usa_alias_de_proyecto(tmp_path):
    regs = [reg("P0001", "Proyecto Oficial")]
    alias = Alias({("proyecto", "apodo"): "Proyecto Oficial"})
    (d,), sin = asociar_byd(byd(tmp_path, "Apodo,,epc,,,"), regs, alias)
    assert d.id_proyecto == "P0001" and sin == []


def test_byd_ambiguo_queda_sin_asociar(tmp_path):
    regs = [reg("P0001", "BESS Sol", "Acme"), reg("P0002", "BESS Sol", "Otra")]
    datos, sin = asociar_byd(byd(tmp_path, "BESS Sol,,proveedor_baterias,,,"), regs, Alias({}))
    assert datos == []
    assert len(sin) == 1
    assert sin[0]["proyecto"] == "BESS Sol" and sin[0]["motivo"] == "ambiguo"
    assert sin[0]["candidatos"] == ["P0001", "P0002"]


def test_byd_sin_coincidencia_queda_sin_asociar(tmp_path):
    datos, sin = asociar_byd(byd(tmp_path, "Inexistente,,epc,,,"), [reg("P0001", "Otro")], Alias({}))
    assert datos == [] and sin[0]["motivo"] == "sin_coincidencia"


def test_byd_titular_distinto_no_asocia(tmp_path):
    regs = [reg("P0001", "BESS Sol", "Acme")]
    datos, sin = asociar_byd(byd(tmp_path, "BESS Sol,Otra,epc,,,"), regs, Alias({}))
    assert datos == [] and sin[0]["motivo"] == "sin_coincidencia"


def test_byd_solo_retirado_queda_sin_asociar(tmp_path):
    regs = [reg("P0001", "BESS Sol", retirado=True)]
    datos, sin = asociar_byd(byd(tmp_path, "BESS Sol,,epc,,,"), regs, Alias({}))
    assert datos == [] and sin[0]["motivo"] == "retirado" and sin[0]["candidatos"] == ["P0001"]


def test_byd_rol_invalido_es_error(tmp_path):
    with pytest.raises(ValueError, match="rol"):
        asociar_byd(byd(tmp_path, "BESS Sol,,bop,,,"), [reg("P0001", "BESS Sol")], Alias({}))


def test_byd_solo_cabecera_da_listas_vacias(tmp_path):
    assert asociar_byd(byd(tmp_path), [reg("P0001", "BESS Sol")], Alias({})) == ([], [])


# --- vigencia ---

def test_sin_dato_vence_a_los_90_dias():
    assert calcular_revisar_desde(date(2026, 11, 30)) == date(2027, 2, 28)
    assert calcular_revisar_desde(date(2026, 11, 30), dias=10) == date(2026, 12, 10)
    sd = dato(valor="", estado="sin_dato", revisar_desde="2027-02-28")
    assert vencidos([sd], date(2027, 2, 28)) == [sd]
    assert vencidos([sd], date(2027, 2, 27)) == []


def test_vencidos_ignora_confirmados_y_trata_sin_fecha_como_vencido():
    conf = dato(revisar_desde="2020-01-01")
    conf_sin_fecha = dato(revisar_desde="")
    sin_fecha = dato(estado="sin_dato", revisar_desde="")
    futuro = dato(estado="sin_dato", revisar_desde="2031-01-01")
    assert vencidos([conf, conf_sin_fecha, sin_fecha, futuro], date(2030, 1, 1)) == [sin_fecha]


@pytest.mark.parametrize("col, malo", [
    ("fecha_fuente", "20261001"), ("fecha_fuente", "2026-W40-3"),
    ("fecha", "20261001"), ("revisar_desde", "2026-W40-3"),
])
def test_fecha_solo_acepta_aaaa_mm_dd_estricto(tmp_path, col, malo):
    f = {"fecha": "2026-11-30", "revisar_desde": "", "fecha_fuente": ""}
    f[col] = malo
    fila = (f"P0001,bateria,CATL,https://x/a,prensa,{f['fecha']},confirmado,"
            f"{f['revisar_desde']},c,{f['fecha_fuente']}")
    with pytest.raises(ValueError, match=f"fila 2.*{col}"):
        cargar_proveedores(prov(tmp_path, fila))


# --- clase deducido y rechazos ---

def test_deducido_es_tipo_valido_y_entre_prensa_e_inferencia():
    assert RANGO["prensa"] > RANGO["deducido"] > RANGO["inferencia"]
    assert "deducido" in TIPOS_FUENTE


def test_deducido_con_varias_url_falla(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a http://b,deducido,2026-11-30,"
                          "confirmado,,c,")
    with pytest.raises(ValueError, match="una sola URL"):
        cargar_proveedores(ruta)


def test_deducido_sin_cita_falla(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a,deducido,2026-11-30,confirmado,,,")
    with pytest.raises(ValueError, match="sin cita"):
        cargar_proveedores(ruta)


def test_deducido_con_una_url_y_cita_es_valido(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a,deducido,2026-11-30,confirmado,,c,")
    assert cargar_proveedores(ruta)[0].tipo_fuente == "deducido"


def test_resolver_prensa_gana_a_deducido_y_hay_discrepancia():
    prensa = dato(valor="BYD", tipo="prensa", url="https://x/p")
    deducido = dato(valor="Sungrow", tipo="deducido", url="https://x/d")
    vigentes, disc = resolver([deducido, prensa], con_interno=False)
    assert vigentes[("P0001", "bateria")].valor == "BYD"
    assert len(disc) == 1 and deducido in disc[0]["otros"]


def test_resolver_deducido_gana_a_inferencia():
    inf = dato(valor="CATL", tipo="inferencia")
    ded = dato(valor="Sungrow", tipo="deducido", url="https://x/d")
    vigentes, _ = resolver([inf, ded], con_interno=False)
    assert vigentes[("P0001", "bateria")].valor == "Sungrow"


# --- clase candidato (orden de la dueña) ---

def test_candidato_es_tipo_valido_con_rango_de_deducido():
    assert "candidato" in TIPOS_FUENTE
    assert RANGO["candidato"] == RANGO["deducido"] > RANGO["inferencia"]


def test_candidato_con_varias_url_falla(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a http://b,candidato,2026-11-30,"
                          "confirmado,2027-02-28,c,")
    with pytest.raises(ValueError, match="una sola URL"):
        cargar_proveedores(ruta)


def test_candidato_sin_cita_falla(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a,candidato,2026-11-30,confirmado,2027-02-28,,")
    with pytest.raises(ValueError, match="sin cita"):
        cargar_proveedores(ruta)


def test_candidato_sin_revisar_desde_falla(tmp_path):
    ruta = prov(tmp_path, "P0001,bateria,CATL,http://a,candidato,2026-11-30,confirmado,,c,")
    with pytest.raises(ValueError, match="revisar_desde"):
        cargar_proveedores(ruta)


def test_candidato_valido_y_discrepa_como_deducido():
    ruta_ok = dato(valor="Sungrow", tipo="candidato", url="https://x/c")
    prensa = dato(valor="BYD", tipo="prensa", url="https://x/p")
    vigentes, disc = resolver([ruta_ok, prensa], con_interno=False)
    assert vigentes[("P0001", "bateria")].valor == "BYD"
    assert len(disc) == 1 and ruta_ok in disc[0]["otros"]
    inf = dato(valor="CATL", tipo="inferencia")
    vigentes, _ = resolver([inf, ruta_ok], con_interno=False)
    assert vigentes[("P0001", "bateria")].valor == "Sungrow"


def test_cargar_rechazos_lee_pares_y_tolera_archivo_ausente(tmp_path):
    assert cargar_rechazos(tmp_path) == set()
    (tmp_path / "datos").mkdir()
    (tmp_path / "datos" / "rechazos.csv").write_text(
        "id_proyecto,fuente_url\nP0001,http://a\nP0002,http://b\n", encoding="utf-8")
    assert cargar_rechazos(tmp_path) == {("P0001", "http://a"), ("P0002", "http://b")}
