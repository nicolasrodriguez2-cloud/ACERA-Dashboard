"""Verificación de las filas confirmadas contra el texto de su fuente."""
import csv
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from servidor_local import Servidor, html

from acera import fuentes
from acera.cli import main
from acera.datos import COLUMNAS_PROVEEDORES, Dato
from acera.identidad import Registro, escribir_estado
from acera.normalizar import Alias
from acera.red import Sesion
from acera.verificar import (cifras_coinciden, cita_en_texto, proveedor_de_host, verificar_deducido,
                             verificar_fila)

ROBOTS_ABIERTO = (404, {}, b"")


@pytest.fixture(autouse=True)
def copias_de_servidores_locales(monkeypatch):
    """Las copias reales son https; los servidores de prueba son http."""
    monkeypatch.setattr(fuentes, "ESQUEMAS", ("http", "https"))
CITA = "BYD suministrará las baterías del proyecto Kimal BESS"
NOTA = ("Colbún informó que BYD suministrará las baterías del proyecto Kimal BESS, "
        "de 100 MW y 400 MWh, en la región de Antofagasta.")


def registro(**kw) -> Registro:
    base = dict(id="P0001", clave_url="", nombre="Kimal BESS", titular="Colbún S.A.",
                nombre_norm="kimal bess", titular_norm="colbun", region="Antofagasta",
                tecnologia="BESS", estado="En Construcción", mw_alm=100.0, mwh=400.0,
                retirado=False)
    base.update(kw)
    return Registro(**base)


def dato(**kw) -> Dato:
    base = dict(id_proyecto="P0001", campo="bateria", valor="BYD", fuente_url="http://x/n",
                tipo_fuente="prensa", fecha="2026-11-30", estado="confirmado", revisar_desde="",
                cita=CITA, fecha_fuente="2026-11-01")
    base.update(kw)
    return Dato(**base)


# --- cita_en_texto ---------------------------------------------------------------------------


def test_cita_literal_presente_y_ausente():
    assert cita_en_texto(CITA, NOTA)
    assert not cita_en_texto("Tesla suministrará las baterías del proyecto Kimal BESS", NOTA)
    assert not cita_en_texto("", NOTA)
    assert not cita_en_texto(CITA, "")


def test_cita_tolerante_a_espacios_saltos_de_linea_tildes_y_comillas():
    texto = "…que  BYD\n suministrará\tlas baterías   del proyecto «Kimal BESS»."
    assert cita_en_texto("BYD suministrará las baterias del proyecto Kimal BESS", texto)
    assert cita_en_texto('"BYD suministrará las baterías del proyecto Kimal BESS."', texto)


def test_cita_no_coincide_con_palabra_parcial():
    assert not cita_en_texto("suministrará las baterías", "resuministrará las baterías")


# --- cifras_coinciden --------------------------------------------------------------------------


def test_cifras_dentro_y_fuera_de_15_porciento():
    assert cifras_coinciden("El sistema tendrá 210 MWh", None, 200.0) is True
    assert cifras_coinciden("El sistema tendrá 400 MWh", None, 200.0) is False
    assert cifras_coinciden("El proyecto no menciona cifras", None, 200.0) is None
    assert cifras_coinciden("210 MWh", None, 200.0, tolerancia=0.01) is False


@pytest.mark.parametrize("texto, mw, mwh, esperado", [
    ("de 100 MW y 400 MWh", 100.0, 400.0, True),
    ("100MW/400MWh", 100.0, 400.0, True),
    ("100 MW / 400 MWh", 100.0, None, True),
    ("100 MW/400 MWh", None, 400.0, True),
    ("1.234 MWh de capacidad", None, 1234.0, True),
    ("1,234 MWh de capacidad", None, 1234.0, True),
    ("1,5 GWh de capacidad", None, 1500.0, True),
    ("1.5 GWh de capacidad", None, 1500.0, True),
    ("2 GWh de capacidad", None, 2000.0, True),
    ("1.234,5 MWh", None, 1234.5, True),
    ("20,5 MW", 20.5, None, True),
    ("la potencia es de 0,5 GW", 500.0, None, True),
    ("500 kW", 0.5, None, True),
    ("400 MWH", None, 400.0, True),
    ("400 mwh", None, 400.0, True),
    ("400 megawatts hora", None, 400.0, True),
    ("100 megawatts", 100.0, None, True),
    # las unidades no se mezclan
    ("400 MW", None, 400.0, False),
    ("400 MWh", 400.0, None, False),
    # años, porcentajes y números sueltos no son cifras
    ("En 2026 el 30 % de la matriz y 15% más", 100.0, 400.0, None),
    ("En 2030 habrá 12 proyectos", 100.0, 400.0, None),
    ("desde 2026 el proyecto de 100 MW", 100.0, None, True),
    ("en 2026 se conectó 300 MW", 100.0, None, False),
    ("100 MWp fotovoltaicos", 100.0, 400.0, None),  # MWp no es almacenamiento
    # sin cifras en el CSV pero con cifras en el texto: no hay con qué coincidir
    ("tiene 100 MW", None, None, False),
    ("", 100.0, 400.0, None),
])
def test_extraccion_de_cifras(texto, mw, mwh, esperado):
    assert cifras_coinciden(texto, mw, mwh) is esperado


def test_basta_que_una_cifra_coincida():
    assert cifras_coinciden("Otro parque de 50 MW; Kimal tiene 100 MW", 100.0, None) is True


# --- verificar_fila -------------------------------------------------------------------------------


ALIAS = Alias({("proyecto", "bess kimal"): "Kimal BESS", ("proveedor", "byd company"): "BYD"})


def test_fila_correcta_no_tiene_fallos():
    assert verificar_fila(dato(), NOTA, registro(), ALIAS) == []


CITA_POSESIVO = ("The deal covers 468 batteries of BYD’s MC Cube T model, which will be deployed "
                 "across phases I, II, III, and IV of Central Oasis: Gran Teno, Planchón, Tamango, "
                 "and Monte Águila.")


def test_el_posesivo_ingles_no_impide_nombrar_al_proveedor():
    """Cita real de ess-news: "BYD’s" es BYD. El proyecto es P0102, con el nombre comercial
    "Gran Teno" guardado; los otros tres son proyectos conocidos de la misma lista."""
    reg = registro(id="P0102", nombre="BESS Gran Teno", nombre_norm="bess gran teno")
    texto = f"Grenergy ordered batteries for Chile. {CITA_POSESIVO} More text follows here."
    conocidos = ["Parque Fotovoltaico Planchón", "BESS Tamango", "Parque Fotovoltaico Monte Águila"]
    fila_ = dato(id_proyecto="P0102", cita=CITA_POSESIVO)
    assert verificar_fila(fila_, texto, reg, ALIAS, conocidos=conocidos,
                          nombres_extra=["Gran Teno"]) == []
    # el texto de la fuente con el apóstrofo recto ("BYD's") y la cita con el curvo también cuadran
    assert verificar_fila(fila_, texto.replace("’", "'"), reg, ALIAS, conocidos=conocidos,
                          nombres_extra=["Gran Teno"]) == []
    # sin ser posesivo, el proveedor sigue siendo exigido
    sin = dato(id_proyecto="P0102", valor="CATL", cita=CITA_POSESIVO)
    assert any("no nombra al proveedor CATL" in f for f in verificar_fila(
        sin, texto, reg, ALIAS, conocidos=conocidos, nombres_extra=["Gran Teno"]))


def test_fila_con_cita_ausente_falla():
    fallos = verificar_fila(dato(cita="Tesla entregará las baterías de Kimal BESS"), NOTA,
                            registro(), ALIAS)
    assert any("cita" in f for f in fallos)


def test_fila_sin_mencion_del_proyecto_falla():
    texto = ("BYD suministrará las baterías del proyecto de almacenamiento, de 100 MW y "
             "400 MWh.")
    fallos = verificar_fila(
        dato(cita="BYD suministrará las baterías del proyecto de almacenamiento"), texto,
        registro(), ALIAS)
    assert any("no menciona al proyecto" in f for f in fallos)


def test_alias_proyecto_cuenta_como_mencion():
    texto = "BYD suministrará las baterías de BESS Kimal, de 100 MW y 400 MWh."
    assert verificar_fila(dato(cita="BYD suministrará las baterías de BESS Kimal"), texto,
                          registro(), ALIAS) == []


def test_titular_con_region_sin_cifras_en_la_ventana_no_basta():
    # Plan original: "titular + región" confirmaba. Contradice la regla de precisión (un titular
    # con varios proyectos en la región heredaría el proveedor): ahora exige cifras coherentes.
    cita = "BYD suministrará las baterías del nuevo sistema"
    texto = f"Colbún, en Antofagasta: {cita}."
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS)
    assert any("no menciona al proyecto" in f for f in fallos)


def test_titular_con_region_y_cifras_coherentes_en_la_ventana_pasa():
    cita = "BYD suministrará las baterías del nuevo sistema"
    texto = f"Colbún, en Antofagasta: {cita}, de 100 MW y 400 MWh."
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS) == []


def test_fila_sin_mencion_del_proveedor_falla():
    cita = "Colbún construirá el proyecto Kimal BESS en Antofagasta"
    texto = f"{cita}, de 100 MW y 400 MWh. BYD fabrica baterías."
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS)
    assert any("la cita no nombra al proveedor" in f for f in fallos)


def test_alias_de_proveedor_cuenta_como_mencion():
    texto = "BYD suministrará las baterías de Kimal BESS, 100 MW y 400 MWh."
    assert verificar_fila(dato(valor="BYD Company",
                               cita="BYD suministrará las baterías de Kimal BESS"),
                          texto, registro(), ALIAS) == []


def test_cifras_incoherentes_fallan_y_sin_cifras_pasan():
    texto = "BYD suministrará las baterías de Kimal BESS, de 900 MW y 2.000 MWh."
    fallos = verificar_fila(dato(cita="BYD suministrará las baterías de Kimal BESS"), texto,
                            registro(), ALIAS)
    assert any("cifras" in f for f in fallos)
    sin = "BYD suministrará las baterías de Kimal BESS."
    assert verificar_fila(dato(cita="BYD suministrará las baterías de Kimal BESS"), sin,
                          registro(), ALIAS) == []


def test_verificar_fila_usa_la_tolerancia_de_cifras_que_recibe():
    cita = "BYD suministrará las baterías de Kimal BESS"
    texto = f"{cita}, de 150 MW y 480 MWh."  # 20 % sobre los 400 MWh del proyecto
    assert any("cifras" in f for f in verificar_fila(dato(cita=cita), texto, registro(), ALIAS))
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS, tolerancia=0.25) == []


def test_cifras_se_miran_junto_a_la_cita_no_en_todo_el_articulo():
    cita = "BYD suministrará las baterías de Kimal BESS"
    lejos = "relleno " * 200 + "Otro dato: 100 MW y 400 MWh."
    fallos = verificar_fila(dato(cita=cita), f"{cita}, de 900 MW. {lejos}", registro(), ALIAS)
    assert any("cifras" in f for f in fallos)
    assert verificar_fila(dato(cita=cita), f"{lejos} {cita}, de 100 MW.", registro(), ALIAS) == []


RELLENO = "relleno sin importancia " * 40  # ~900 caracteres, fuera de la ventana de 300
DOMEYKO = dict(id="P0002", nombre="Domeyko BESS", nombre_norm="domeyko bess", titular="Engie",
               titular_norm="engie")


def test_pagina_resumen_con_dos_proyectos_no_confirma_el_segundo():
    # Kimal tiene a BYD; Domeyko solo aparece lejos, en otra noticia de la misma página.
    cita = "BYD suministrará las baterías del proyecto"
    texto = (f"{cita} Kimal BESS, de 100 MW y 400 MWh. {RELLENO} "
             "Engie avanza con Domeyko BESS en Antofagasta.")
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS) == []  # Kimal sí
    fallos = verificar_fila(dato(id_proyecto="P0002", cita=cita), texto,
                            registro(**DOMEYKO), ALIAS)
    assert any("no menciona al proyecto" in f for f in fallos)


def test_proveedor_generico_en_otra_parte_de_la_pagina_no_basta():
    cita = "el proyecto Kimal BESS usará electrónica de potencia avanzada"
    texto = f"Colbún dijo que {cita}, de 100 MW. {RELLENO} El sector usa power electronics hoy."
    fallos = verificar_fila(dato(valor="Power Electronics", cita=cita), texto, registro(), ALIAS)
    assert any("la cita no nombra al proveedor Power Electronics" in f for f in fallos)


def test_cita_que_no_nombra_al_proveedor_falla_aunque_la_pagina_lo_nombre():
    cita = "Colbún construirá el proyecto Kimal BESS en Antofagasta"
    texto = f"{cita}. {RELLENO} BYD es una empresa china."
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS)
    assert any("no nombra al proveedor" in f for f in fallos)


def test_cita_de_menos_de_6_palabras_falla():
    cita = "BYD suministrará Kimal BESS"
    fallos = verificar_fila(dato(cita=cita), f"{cita}, de 100 MW.", registro(), ALIAS)
    assert any("menos de 6 palabras" in f for f in fallos)
    cita6 = "BYD suministrará baterías a Kimal BESS"
    assert verificar_fila(dato(cita=cita6), f"{cita6}, de 100 MW.", registro(), ALIAS) == []


def test_proyecto_solo_en_la_ventana_de_la_cita_pasa():
    cita = "BYD suministrará las baterías, según informó la empresa"
    texto = f"{RELLENO} El proyecto Kimal BESS de Colbún es grande. {cita}. {RELLENO}"
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS) == []


def test_cita_repetida_basta_una_aparicion_cerca_del_proyecto():
    cita = "BYD suministrará las baterías del proyecto"
    texto = (f"Domeyko BESS: {cita}. {RELLENO} {RELLENO} "
             f"Sobre Kimal BESS, de 100 MW: {cita}. {RELLENO}")
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS) == []
    assert verificar_fila(dato(id_proyecto="P0002", cita=cita), texto,
                          registro(**DOMEYKO), ALIAS) == []  # la otra aparición es la suya
    tercero = registro(id="P0003", nombre="Cardones BESS", nombre_norm="cardones bess")
    assert any("no menciona al proyecto" in f
               for f in verificar_fila(dato(id_proyecto="P0003", cita=cita), texto, tercero, ALIAS))


# --- R41: nombres más largos, otro proyecto en la cita, rol y hermanos en la región ---------------


def sub(nombre: str, **kw) -> Registro:
    return registro(nombre=nombre, nombre_norm=nombre.lower(), **kw)


@pytest.mark.parametrize("objetivo, largo", [
    ("BESS Arica", "BESS Arica II"), ("Domeyko", "Domeyko II"),
    ("Oasis", "Oasis de Atacama"), ("Kimal", "Kimal BESS"),
])
def test_nombre_dentro_de_un_proyecto_mas_largo_no_es_mencion(objetivo, largo):
    cita = f"BYD suministrará las baterías del proyecto {largo}"
    fallos = verificar_fila(dato(cita=cita), f"{cita}.", sub(objetivo), ALIAS,
                            conocidos=[largo.lower()])
    assert any("la cita nombra otro proyecto" in f for f in fallos), fallos
    # sin conocidos (llamada antigua) no se distingue: comportamiento anterior
    assert verificar_fila(dato(cita=cita), f"{cita}.", sub(objetivo), ALIAS) == []


def test_el_nombre_mas_largo_gana_tambien_cuando_el_objetivo_es_el_largo():
    cita = "BYD suministrará las baterías del proyecto Domeyko II"
    assert verificar_fila(dato(cita=cita), f"{cita}.", sub("Domeyko II"), ALIAS,
                          conocidos=["domeyko"]) == []


def test_mencion_solo_dentro_de_la_ventana_tampoco_cuenta_si_es_parte_de_otro_nombre():
    cita = "BYD suministrará las baterías, según informó la empresa"
    texto = f"El proyecto Kimal BESS Norte avanza. {cita}."
    fallos = verificar_fila(dato(cita=cita), texto, sub("Kimal BESS"), ALIAS,
                            conocidos=["kimal bess norte"])
    assert any("ambiguo" in f and "kimal bess norte" in f for f in fallos)  # y no hay mención


LISTA = ("Adjudicaciones: Domeyko BESS — Sungrow; Kimal BESS — BYD suministrará las baterías "
         "del sistema; Llanos BESS — Huawei.")
OTROS = ["kimal bess", "llanos bess", "domeyko bess"]


def test_cita_que_nombra_otro_proyecto_falla_aunque_el_objetivo_este_cerca():
    cita = "Kimal BESS — BYD suministrará las baterías del sistema"
    fallos = verificar_fila(dato(id_proyecto="P0002", cita=cita), LISTA,
                            registro(**DOMEYKO), ALIAS, conocidos=OTROS)
    assert any("la cita nombra otro proyecto: kimal bess" in f for f in fallos), fallos
    assert verificar_fila(dato(cita=cita), LISTA, registro(), ALIAS,
                          conocidos=["domeyko bess", "llanos bess"]) == []  # Kimal sí


def test_cita_que_nombra_al_objetivo_en_la_lista_pasa():
    texto = ("Adjudicaciones: Domeyko BESS — BYD suministrará las baterías del sistema; "
             "Kimal BESS — Sungrow.")
    cita = "Domeyko BESS — BYD suministrará las baterías del sistema"
    assert verificar_fila(dato(id_proyecto="P0002", cita=cita), texto, registro(**DOMEYKO),
                          ALIAS, conocidos=["kimal bess"]) == []


def test_cita_que_nombra_al_objetivo_y_a_otro_proyecto_pasa():
    cita = "Kimal BESS y Domeyko BESS: BYD suministrará las baterías"
    assert verificar_fila(dato(id_proyecto="P0002", cita=cita), f"{cita}.",
                          registro(**DOMEYKO), ALIAS, conocidos=["kimal bess"]) == []


def test_alias_del_objetivo_no_cuenta_como_otro_proyecto():
    cita = "BYD suministrará las baterías de BESS Kimal"
    assert verificar_fila(dato(cita=cita), f"{cita}.", registro(), ALIAS,
                          conocidos=["bess kimal", "domeyko bess"]) == []


CITAS_ROL = {
    "bateria": "BYD suministrará las baterías del proyecto Kimal BESS",
    "epc": "Sacyr será el contratista EPC del proyecto Kimal BESS",
    "bop": "Sacyr ejecutará las obras civiles y el balance de planta del proyecto Kimal BESS",
}


@pytest.mark.parametrize("campo", ["bateria", "epc", "bop"])
def test_cita_legitima_de_cada_rol_pasa(campo):
    cita = CITAS_ROL[campo]
    valor = "BYD" if campo == "bateria" else "Sacyr"
    assert verificar_fila(dato(campo=campo, valor=valor, cita=cita), f"{cita}.", registro(),
                          ALIAS) == []


@pytest.mark.parametrize("campo, cita_de", [
    ("epc", "bateria"), ("bop", "bateria"), ("bateria", "epc"), ("bateria", "bop"),
    ("epc", "bop"), ("bop", "epc"),
])
def test_rol_de_la_cita_distinto_del_campo_falla(campo, cita_de):
    cita = CITAS_ROL[cita_de]
    valor = "BYD" if cita_de == "bateria" else "Sacyr"
    fallos = verificar_fila(dato(campo=campo, valor=valor, cita=cita), f"{cita}.", registro(),
                            ALIAS)
    assert f"la cita no habla del rol {campo}" in fallos, fallos


def test_el_estado_en_construccion_y_el_nombre_del_proyecto_no_son_pistas_de_rol():
    cita = "BYD suministrará las baterías del proyecto Kimal BESS en construcción"
    fallos = verificar_fila(dato(campo="epc", cita=cita), f"{cita}.", registro(), ALIAS)
    assert "la cita no habla del rol epc" in fallos
    cita = "Trina Storage será el contratista EPC del proyecto Kimal BESS"
    fallos = verificar_fila(dato(campo="bateria", valor="Trina Storage", cita=cita),
                            f"{cita}.", registro(), ALIAS)
    assert "la cita no habla del rol bateria" in fallos  # ni "BESS" ni "Storage" lo son


CITA_COYA = ("DC-Coupled with the Coya solar plant, the BESS Coya will also be installed with "
             "232 units of Sungrow liquid cooled ESS containers.")


def test_caso_real_coya_ess_containers_pasa_de_punta_a_punta():
    reg = registro(id="P0089", nombre="BESS Coya", titular="ENGIE Energía Chile S.A.",
                   nombre_norm="bess coya", titular_norm="engie energia chile",
                   region="Antofagasta", mw_alm=None, mwh=630.56)
    texto = f"Engie Chile avanza en Coya. {CITA_COYA} The system totals 638 MWh of energy."
    fila = dato(id_proyecto="P0089", campo="bateria", valor="Sungrow", tipo_fuente="empresa",
                cita=CITA_COYA)
    conocidos = ["BESS Kimal", "Domeyko BESS", "BESS Arica"]
    assert verificar_fila(fila, texto, reg, ALIAS, conocidos=conocidos) == []


@pytest.mark.parametrize("cita", [
    "Sungrow suministrará los ESS del proyecto Kimal BESS",
    "Sungrow suministrará ESS containers para el proyecto Kimal BESS",
    "Sungrow will supply the ess units of the Kimal BESS project",
    "Sungrow suministrará el sistema de almacenamiento de energía del proyecto Kimal BESS",
    "Sungrow will deliver the energy storage system of the Kimal BESS project",
    "Sungrow suministrará el sistema de almacenamiento del proyecto Kimal BESS",
])
def test_ess_y_sistema_de_almacenamiento_son_pistas_del_rol_bateria(cita):
    fallos = verificar_fila(dato(valor="Sungrow", cita=cita), f"{cita}.", registro(), ALIAS)
    assert fallos == []


@pytest.mark.parametrize("cita", [
    "Sungrow supplies the process engineers of the Kimal BESS project",
    "Sungrow supplies the sessions and less of the Kimal BESS project",
    "Sungrow supplies the Kimal BESS project, a harmless and fearless process",
])
def test_ess_no_coincide_dentro_de_otras_palabras(cita):
    fallos = verificar_fila(dato(valor="Sungrow", cita=cita), f"{cita}.", registro(), ALIAS)
    assert "la cita no habla del rol bateria" in fallos, fallos


def test_proyecto_con_ess_en_el_nombre_no_se_satisface_a_si_mismo():
    reg = registro(nombre="ESS Norte", nombre_norm="ess norte")
    cita = "Sungrow suministrará a ESS Norte"
    fallos = verificar_fila(dato(valor="Sungrow", cita=cita), f"{cita}.", reg, ALIAS)
    assert "la cita no habla del rol bateria" in fallos, fallos
    cita = "Sungrow suministrará los ESS containers de ESS Norte"
    assert verificar_fila(dato(valor="Sungrow", cita=cita), f"{cita}.", reg, ALIAS) == []


def test_nombre_del_proyecto_y_proveedor_solos_no_son_evidencia_de_rol():
    reg = registro(nombre="BESS Coya", nombre_norm="bess coya")
    cita = "Sungrow suministrará a BESS Coya"
    fallos = verificar_fila(dato(valor="Sungrow", cita=cita), f"{cita}.", reg, ALIAS)
    assert "la cita no habla del rol bateria" in fallos, fallos


@pytest.mark.parametrize("campo", ["epc", "bop"])
def test_ess_no_satisface_los_roles_epc_ni_bop(campo):
    cita = "Sacyr supplies the ESS containers of the Kimal BESS project"
    fallos = verificar_fila(dato(campo=campo, valor="Sacyr", cita=cita), f"{cita}.",
                            registro(), ALIAS)
    assert f"la cita no habla del rol {campo}" in fallos, fallos


def test_bateria_con_solo_pistas_de_epc_sigue_fallando():
    cita = "Sacyr será el contratista EPC del proyecto Kimal BESS"
    fallos = verificar_fila(dato(valor="Sacyr", cita=cita), f"{cita}.", registro(), ALIAS)
    assert "la cita no habla del rol bateria" in fallos, fallos


def test_titular_con_region_se_desactiva_con_hermanos_en_la_region():
    cita = "BYD suministrará las baterías del nuevo sistema"
    texto = f"Colbún, en Antofagasta: {cita}, de 100 MW y 400 MWh."
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS, hermanos_en_region=1) == []
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS, hermanos_en_region=2)
    assert any("no menciona al proyecto" in f for f in fallos)


# --- R42: cita sin nombre de proyecto en una lista, y ordinales (2, II, fase 2) ---------------------


@pytest.mark.parametrize("id_, datos_, conocidos", [
    ("P0002", DOMEYKO, ["kimal bess", "llanos bess"]),
    ("P0003", dict(nombre="Llanos BESS", nombre_norm="llanos bess"),
     ["kimal bess", "domeyko bess"]),
])
def test_cita_sin_proyecto_en_una_lista_con_otros_proyectos_es_ambigua(id_, datos_, conocidos):
    cita = "BYD suministrará las baterías del sistema"
    fallos = verificar_fila(dato(id_proyecto=id_, cita=cita), LISTA, registro(**datos_), ALIAS,
                            conocidos=conocidos)
    assert any(f.startswith("ambiguo: la cita no nombra proyecto y la ventana menciona a otro: ")
               for f in fallos), fallos


def test_cita_sin_proyecto_en_una_tabla_con_otros_proyectos_es_ambigua():
    cita = "BYD, proveedor de baterías de la planta"
    texto = f"Domeyko BESS: Sungrow. Kimal BESS: {cita}."
    fallos = verificar_fila(dato(id_proyecto="P0002", cita=cita), texto, registro(**DOMEYKO),
                            ALIAS, conocidos=["kimal bess"])
    assert any("ambiguo: la cita no nombra proyecto" in f and "kimal bess" in f for f in fallos)


def test_cita_sin_proyecto_pasa_si_la_ventana_solo_tiene_al_objetivo():
    cita = "BYD suministrará las baterías, según informó la empresa"
    texto = f"{RELLENO} El proyecto Kimal BESS de Colbún es grande. {cita}. {RELLENO}"
    assert verificar_fila(dato(cita=cita), texto, registro(), ALIAS,
                          conocidos=["domeyko bess", "llanos bess"]) == []
    lejos = f"Domeyko BESS avanza. {RELLENO}{RELLENO} Kimal BESS: {cita}."
    assert verificar_fila(dato(cita=cita), lejos, registro(), ALIAS,
                          conocidos=["domeyko bess"]) == []  # el otro está fuera de la ventana


@pytest.mark.parametrize("escrito, conocido", [
    ("BESS Arica 2", "bess arica ii"), ("BESS Arica II", "bess arica 2"),
    ("BESS Arica III", "bess arica 3"), ("BESS Arica IV", "bess arica 4"),
    ("BESS Arica Fase 2", "bess arica ii"), ("BESS Arica Etapa II", "bess arica 2"),
    ("BESS Arica - 2", "bess arica ii"), ("BESS Arica 2", "bess arica fase 2"),
])
def test_ordinal_pegado_al_nombre_con_hermano_conocido_no_es_mencion_del_objetivo(
        escrito, conocido):
    cita = f"BYD suministrará las baterías del proyecto {escrito}"
    fallos = verificar_fila(dato(cita=cita), f"{cita}.", sub("BESS Arica"), ALIAS,
                            conocidos=[conocido])
    assert any(f.startswith("la cita nombra otro proyecto: ") for f in fallos), fallos


def test_ordinal_con_otro_numero_no_es_el_hermano_conocido():
    cita = "BYD suministrará las baterías del proyecto BESS Arica 3"
    assert verificar_fila(dato(cita=cita), f"{cita}.", sub("BESS Arica"), ALIAS,
                          conocidos=["bess arica ii"]) == []  # "3" no es "ii": sigue siendo mención


def test_limite_conocido_arica_2_sin_hermano_conocido_sigue_siendo_mencion():
    cita = "BYD suministrará las baterías del proyecto BESS Arica 2"
    assert verificar_fila(dato(cita=cita), f"{cita}.", sub("BESS Arica"), ALIAS,
                          conocidos=["domeyko bess"]) == []


def test_una_cifra_despues_del_nombre_no_se_confunde_con_un_ordinal():
    cita = "BYD suministrará las baterías del proyecto BESS Arica 150 MW y 600 MWh"
    reg = sub("BESS Arica", mw_alm=150.0, mwh=600.0)
    assert verificar_fila(dato(cita=cita), f"{cita}.", reg, ALIAS,
                          conocidos=["bess arica ii", "bess arica 2"]) == []
    cita = "BYD suministrará las baterías del proyecto BESS Arica 200 MW y 600 MWh"
    reg = sub("BESS Arica", mw_alm=200.0, mwh=600.0)
    assert verificar_fila(dato(cita=cita), f"{cita}.", reg, ALIAS,
                          conocidos=["bess arica ii"]) == []  # "200" no es "2"


def test_cifras_de_otro_proyecto_en_la_ventana_fallan():
    cita = "BYD suministrará las baterías del proyecto"
    texto = f"Kimal BESS: {cita}, de 900 MW y 2.000 MWh."
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS)
    assert any("cifras" in f for f in fallos)
    assert not any("no menciona" in f for f in fallos)


def test_varios_fallos_se_listan_todos():
    fallos = verificar_fila(dato(cita="Nada de esto está"), "Texto sin relación.",
                            registro(), ALIAS)
    assert len(fallos) >= 3


def test_interno_y_sin_dato_no_se_verifican():
    interno = dato(tipo_fuente="interno", interno=True, cita="nota de Nicolás", fuente_url="")
    assert verificar_fila(interno, "texto cualquiera", registro(), ALIAS) == []
    assert verificar_fila(dato(estado="sin_dato", valor="", cita=""), "x", registro(), ALIAS) == []


# --- subcomando `verificar-datos` -------------------------------------------------------------------


@pytest.fixture
def raiz(tmp_path) -> Path:
    (tmp_path / "datos").mkdir()
    (tmp_path / "datos" / "alias.csv").write_text(
        "tipo,variante,canonico\nproyecto,BESS Kimal,Kimal BESS\n", encoding="utf-8")
    escribir_estado(tmp_path / "estado", [registro(), registro(id="P0002", nombre="Sol Norte",
                                                              nombre_norm="sol norte")])
    return tmp_path


def escribir_proveedores(raiz: Path, filas: list[dict]) -> None:
    with open(raiz / "datos" / "proveedores.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS_PROVEEDORES)
        w.writeheader()
        for fila in filas:
            w.writerow({c: "" for c in COLUMNAS_PROVEEDORES} | fila)


def fila(url: str, **kw) -> dict:
    base = {"id_proyecto": "P0001", "campo": "bateria", "valor": "BYD", "fuente_url": url,
            "tipo_fuente": "prensa", "fecha": "2026-11-30", "estado": "confirmado",
            "cita": CITA, "fecha_fuente": "2026-11-01"}
    return base | kw


def verificar(capsys, raiz: Path, *args: str):
    capsys.readouterr()
    codigo = main(["verificar-datos", "--raiz", str(raiz), *args],
                  sesion=Sesion(permitir_local=True, pausa=lambda s: None))
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


def test_cli_verificar_datos_todo_correcto(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err
    assert "1 fila" in err


def test_cli_verificar_datos_imprime_cada_fallo_con_id_campo_valor_y_url(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/n": html("<p>Colbún construirá Kimal BESS en Antofagasta.</p>")}) as srv:
        escribir_proveedores(raiz, [
            fila(srv.url("/n")),
            fila(srv.url("/n"), campo="epc", valor="Tesla",
                 cita="Colbún construirá Kimal BESS en Antofagasta con ayuda"),
        ])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1
    lineas = out.strip().splitlines()
    assert len(lineas) >= 2
    assert all("P0001" in l and srv.url("/n") in l for l in lineas)
    assert any("bateria BYD" in l and "cita no aparece" in l for l in lineas)
    assert any("epc Tesla" in l and "no nombra al proveedor" in l for l in lineas)


def test_cli_verificar_datos_fuente_inaccesible_es_no_verificable_y_cuenta_como_fallo(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": (403, {}, b"no")}) as bloqueado, \
            Servidor({"/robots.txt": ROBOTS_ABIERTO, "/m": html(f"<p>{NOTA}</p>")}) as bueno:
        escribir_proveedores(raiz, [fila(bloqueado.url("/n")),
                                    fila(bueno.url("/m")),
                                    fila(bloqueado.url("/n"), campo="bop")])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1
    lineas = out.strip().splitlines()
    assert len(lineas) == 2 and all("no verificable" in l and "403" in l for l in lineas)
    assert bloqueado.rutas_pedidas == ["/robots.txt", "/n"]  # una sola petición, sin reintento
    assert bueno.rutas_pedidas == ["/robots.txt", "/m"]  # otro host sigue su curso


def test_cli_verificar_datos_robots_prohibe_es_no_verificable(raiz, capsys):
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /n", "text/plain"),
                   "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable" in out and "robots" in out
    assert srv.rutas_pedidas == ["/robots.txt"]


def test_cli_verificar_datos_tipo_no_soportado_es_no_verificable(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/n": (200, {"Content-Type": "image/png"}, b"%PDF")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable" in out and "tipo no soportado" in out


def test_cli_verificar_datos_desde_filtra_por_fecha(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/v": html("<p>nada</p>"),
                   "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/v"), fecha="2026-10-15"),
                                    fila(srv.url("/n"), fecha="2026-11-30")])
        codigo, out, _ = verificar(capsys, raiz, "--desde", "2026-11-01")
        assert codigo == 0 and out == ""
        assert srv.rutas_pedidas == ["/robots.txt", "/n"]  # lo anterior a --desde no se baja
        codigo, out, _ = verificar(capsys, raiz)  # sin --desde: todas
        assert codigo == 1 and srv.url("/v") in out


def test_cli_verificar_datos_ignora_internos_sin_dato_y_repite_url_una_vez(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [
            fila(srv.url("/n")),
            fila(srv.url("/n")),
            fila("byd_interno", tipo_fuente="interno", cita="nota interna", campo="bop"),
            fila("", estado="sin_dato", valor="", cita="", tipo_fuente="", campo="bop",
                 revisar_desde="2027-02-28"),
        ])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0, out + err
    assert srv.rutas_pedidas == ["/robots.txt", "/n"]


def test_cli_verificar_datos_inferencia_y_proyecto_desconocido_se_reportan(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [
            fila(f"{srv.url('/n')} {srv.url('/n')}", tipo_fuente="inferencia"),
            fila(srv.url("/n"), id_proyecto="P9999"),
        ])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1
    assert "inferencia" in out and "P9999" in out and "estado/proyectos.csv" in out
    assert srv.rutas_pedidas == []  # ninguna de las dos se pudo verificar: no se baja nada


def test_cli_verificar_datos_entradas_incorrectas(raiz, capsys):
    codigo, out, err = verificar(capsys, raiz)  # falta datos/proveedores.csv
    assert codigo == 1 and "proveedores.csv" in err and "Traceback" not in err
    with pytest.raises(SystemExit):  # argparse: fecha mal escrita
        verificar(capsys, raiz, "--desde", "ayer")


def test_cli_verificar_datos_nombre_dentro_de_otro_proyecto_conocido_falla(raiz, capsys):
    escribir_estado(raiz / "estado", [
        registro(nombre="BESS Arica", nombre_norm="bess arica"),
        registro(id="P0002", nombre="BESS Arica II", nombre_norm="bess arica ii",
                 titular="Engie", region="Tarapacá")])
    cita = "BYD suministrará las baterías del proyecto BESS Arica II"
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{cita}.</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"), cita=cita)])
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 1 and "la cita nombra otro proyecto: bess arica ii" in out
        escribir_proveedores(raiz, [fila(srv.url("/n"), id_proyecto="P0002", cita=cita)])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 0, out  # la misma frase sí es de BESS Arica II


def test_cli_verificar_datos_titular_con_region_solo_si_no_hay_hermanos(raiz, capsys):
    cita = "BYD suministrará las baterías del nuevo sistema"
    nota = f"Colbún, en Antofagasta: {cita}, de 100 MW y 400 MWh."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"), cita=cita)])
        # fixture: P0001 y P0002 son de Colbún en Antofagasta, ambos activos
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 1 and "no menciona al proyecto" in out
        escribir_estado(raiz / "estado", [
            registro(), registro(id="P0002", nombre="Sol Norte", nombre_norm="sol norte",
                                 titular="Engie")])
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 0, out
        escribir_estado(raiz / "estado", [
            registro(), registro(id="P0002", nombre="Sol Norte", nombre_norm="sol norte",
                                 retirado=True)])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 0, out  # un hermano retirado no cuenta


def test_cli_verificar_datos_hermanos_cuentan_grafias_del_mismo_titular_juntas(raiz, capsys):
    cita = "BYD suministrará las baterías del nuevo sistema"
    nota = f"Colbún, en Antofagasta: {cita}, de 100 MW y 400 MWh."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"), cita=cita)])
        escribir_estado(raiz / "estado", [
            registro(titular="Colbún S.A."),
            registro(id="P0002", nombre="Sol Norte", nombre_norm="sol norte",
                     titular="COLBÚN S.A.")])  # otra grafía del mismo titular: es hermano
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no menciona al proyecto" in out


# --- copias archivadas (datos/fuentes/) --------------------------------------------------------------

BLOQUEADO = {"/robots.txt": ROBOTS_ABIERTO, "/n": (403, {}, b"no")}  # 403 de la PÁGINA
ROBOTS_PROHIBE = {"/robots.txt": html("User-agent: *\nDisallow: /n", "text/plain"),
                  "/n": html(f"<p>{NOTA}</p>")}


def copiar(raiz: Path, url: str, texto: str, fecha: str = "2026-12-01") -> None:
    fuentes.guardar(raiz, url, texto, date.fromisoformat(fecha))


def test_descarga_fallida_con_copia_valida_se_verifica_contra_la_copia(raiz, capsys):
    with Servidor(ROBOTS_PROHIBE) as srv:
        copiar(raiz, srv.url("/n"), NOTA)
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err
    assert "verificada contra copia archivada" in err and "P0001 bateria BYD" in err
    assert "1 fila(s) verificada(s) solo contra copia archivada" in err
    assert srv.rutas_pedidas == ["/robots.txt"]  # el artículo prohibido nunca se pidió


def test_copia_con_robots_que_prohibe_tambien_sirve_sin_saltarse_el_robots(raiz, capsys):
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /n", "text/plain"),
                   "/n": html(f"<p>{NOTA}</p>")}) as srv:
        copiar(raiz, srv.url("/n"), NOTA)
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and "verificada contra copia archivada" in err
    assert srv.rutas_pedidas == ["/robots.txt"]  # el artículo no se pidió


def test_la_copia_se_compara_con_la_misma_logica_que_el_texto_web(raiz, capsys):
    """Una copia con cifras que contradicen al CSV se trata igual que la página: la cita nombra
    al proyecto, así que es un aviso de cifras (no un fallo)."""
    with Servidor(ROBOTS_PROHIBE) as srv:
        copiar(raiz, srv.url("/n"), NOTA.replace("100 MW y 400 MWh", "500 MW y 900 MWh"))
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and "aviso: P0001 bateria BYD: cifras de la fuente (500 MW, 900 MWh)" in out
    assert "verificada contra copia archivada" in err  # el aviso no es un fallo
    assert "1 fila(s) con aviso de cifras" in err


def test_cita_ausente_en_la_copia_es_fallo(raiz, capsys):
    with Servidor(ROBOTS_PROHIBE) as srv:
        copiar(raiz, srv.url("/n"), "Colbún construirá Kimal BESS en Antofagasta.")
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "la cita no aparece en la fuente" in out
    assert "verificada contra copia archivada" not in err


def test_copia_alterada_a_mano_es_fallo_copia_alterada(raiz, capsys):
    with Servidor(ROBOTS_PROHIBE) as srv:
        copiar(raiz, srv.url("/n"), "Texto inicial sin nada que ver con el proyecto.")
        ruta = fuentes.ruta_copia(raiz, srv.url("/n"))
        ruta.write_text(ruta.read_text(encoding="utf-8").replace(
            "Texto inicial sin nada que ver con el proyecto.", NOTA), encoding="utf-8")
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "copia alterada" in out and "P0001 bateria BYD" in out
    assert "verificada contra copia archivada" not in err


def test_sin_copia_sigue_siendo_no_verificable(raiz, capsys):
    with Servidor(BLOQUEADO) as srv:
        copiar(raiz, srv.url("/otra"), NOTA)  # copia de otra URL: no aplica
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable" in out and "403" in out
    assert "copia archivada" not in err.split("Verificación:")[0]


def test_si_la_descarga_en_vivo_funciona_nunca_se_usa_la_copia(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA}</p>")}) as srv:
        copiar(raiz, srv.url("/n"), "Una copia vieja que no dice nada del proyecto.")
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out
    assert "verificada contra copia archivada" not in err
    assert "0 fila(s) verificada(s) solo contra copia" in err


def test_la_web_manda_aunque_la_copia_traiga_la_cita(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO,
                   "/n": html("<p>La página cambió y ya no dice nada de eso.</p>")}) as srv:
        copiar(raiz, srv.url("/n"), NOTA)
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "la cita no aparece en la fuente" in out
    assert "verificada contra copia archivada" not in err


def test_el_resumen_cuenta_cuantas_filas_se_verificaron_solo_con_copia(raiz, capsys):
    epc = "BYD será el EPC del proyecto Kimal BESS en la región de Antofagasta"
    with Servidor(ROBOTS_PROHIBE) as bloqueado, \
            Servidor({"/robots.txt": ROBOTS_ABIERTO, "/m": html(f"<p>{NOTA}</p>")}) as bueno:
        copiar(raiz, bloqueado.url("/n"), f"{NOTA} {epc}.")
        escribir_proveedores(raiz, [fila(bloqueado.url("/n")),
                                    fila(bloqueado.url("/n"), campo="epc", cita=epc),
                                    fila(bueno.url("/m"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err
    assert "2 fila(s) verificada(s) solo contra copia archivada" in err
    assert err.count("verificada contra copia archivada: ") == 2
    assert bloqueado.rutas_pedidas == ["/robots.txt"]  # una sola lectura de robots por host


# --- la copia solo se usa si robots.txt bloquea la descarga --------------------------------------------


def verificar_con_copia(capsys, raiz: Path, url: str, sesion: Sesion | None = None):
    copiar(raiz, url, NOTA)
    escribir_proveedores(raiz, [fila(url)])
    capsys.readouterr()
    codigo = main(["verificar-datos", "--raiz", str(raiz)],
                  sesion=sesion or Sesion(permitir_local=True, pausa=lambda s: None))
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


@pytest.mark.parametrize("estado", [401, 403, 429])
def test_robots_ilegible_por_http_4xx_si_usa_la_copia(raiz, capsys, estado):
    with Servidor({"/robots.txt": (estado, {}, b"no"), "/n": html("<p>otra cosa</p>")}) as srv:
        codigo, out, err = verificar_con_copia(capsys, raiz, srv.url("/n"))
    assert codigo == 0 and out == "", out
    assert "verificada contra copia archivada" in err
    assert srv.rutas_pedidas == ["/robots.txt"]


CASOS_SIN_COPIA = {
    "403 de la página": ({"/robots.txt": ROBOTS_ABIERTO, "/n": (403, {}, b"no")}, "403"),
    "401 de la página": ({"/robots.txt": ROBOTS_ABIERTO, "/n": (401, {}, b"no")}, "401"),
    "429 de la página": ({"/robots.txt": ROBOTS_ABIERTO, "/n": (429, {}, b"no")}, "429"),
    "404": ({"/robots.txt": ROBOTS_ABIERTO}, "404"),
    "500": ({"/robots.txt": ROBOTS_ABIERTO, "/n": (500, {}, b"x")}, "500"),
    "robots.txt con 5xx": ({"/robots.txt": (503, {}, b"x"), "/n": html(f"<p>{NOTA}</p>")}, "503"),
    "tipo no soportado": ({"/robots.txt": ROBOTS_ABIERTO,
                           "/n": (200, {"Content-Type": "image/png"}, b"%PDF")},
                          "tipo no soportado"),
    "bucle de redirecciones": ({"/robots.txt": ROBOTS_ABIERTO,
                                "/n": (302, {"Location": "{base}/n"}, b"")},
                               "bucle de redirecciones"),
}


@pytest.mark.parametrize("caso", CASOS_SIN_COPIA)
def test_otras_causas_no_usan_la_copia_y_dicen_por_que(raiz, capsys, caso):
    rutas, motivo = CASOS_SIN_COPIA[caso]
    with Servidor(rutas) as srv:
        codigo, out, err = verificar_con_copia(capsys, raiz, srv.url("/n"))
    assert codigo == 1 and "no verificable" in out and motivo in out, out
    assert "solo se usa si robots.txt bloquea" in out  # hay copia, y por qué no se usa
    assert "verificada contra copia archivada" not in err
    assert "0 fila(s) verificada(s) solo contra copia" in err


def test_error_de_red_no_usa_la_copia_y_dice_por_que(raiz, capsys):
    with Servidor({}) as srv:
        url = srv.url("/n")  # el servidor se cierra: conexión rechazada
    codigo, out, err = verificar_con_copia(capsys, raiz, url)
    assert codigo == 1 and "no verificable" in out and "error de red" in out
    assert "solo se usa si robots.txt bloquea" in out
    assert "verificada contra copia archivada" not in err


def test_dns_que_no_resuelve_no_usa_la_copia_y_dice_por_que(raiz, capsys):
    s = Sesion(pausa=lambda s: None)
    s._resolver = lambda host, puerto: []  # DNS sin respuesta
    codigo, out, err = verificar_con_copia(capsys, raiz, "https://noticias.example/n", s)
    assert codigo == 1 and "no verificable" in out and "no resuelve" in out
    assert "solo se usa si robots.txt bloquea" in out
    assert "verificada contra copia archivada" not in err


def test_sin_copia_el_motivo_no_menciona_copias(raiz, capsys):
    with Servidor(BLOQUEADO) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "copia" not in out


def test_copia_invalida_con_robots_que_bloquea_es_fallo_copia_alterada(raiz, capsys):
    with Servidor(ROBOTS_PROHIBE) as srv:
        copiar(raiz, srv.url("/n"), NOTA)
        ruta = fuentes.ruta_copia(raiz, srv.url("/n"))
        ruta.write_text(ruta.read_text(encoding="utf-8").replace("via: firecrawl", "via: otro"),
                        encoding="utf-8")
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "copia alterada" in out and "via debe ser firecrawl" in out
    assert "verificada contra copia archivada" not in err


# --- nombres comerciales (datos/cruces.csv) -------------------------------------------------------

CITA_AURORA = ("Zelestra signs a deal with Sungrow to supply the batteries of its Aurora "
               "hybrid project")
NOTA_AURORA = (f"{CITA_AURORA}, with 935 MWh of storage, in the Tarapacá region.")


def estela(**kw) -> Registro:
    base = dict(id="P0099", nombre="BESS Estela", nombre_norm="bess estela",
                titular="Tamarugal Solar SpA", titular_norm="tamarugal solar",
                region="Tarapacá", mw_alm=250.0, mwh=935.0)
    return registro(**{**base, **kw})


def cruce(id_="P0099", nombre="Aurora", **kw):
    from acera.cruces import Cruce
    base = dict(id_proyecto=id_, nombre_comercial=nombre, nombre_registro="BESS Estela",
                anclas=("nombre", "region"), fuerza="fuerte", estado_distinto=False,
                mes_registro="2026-10", fuente_url="https://x/reporte.pdf",
                cita="BESS Estela (Ex-BESS PFV Aurora Solar) | Zelestra Energy | Tarapacá | "
                     "Pozo Almonte | 935 MWh", fecha="2026-12-02")
    return Cruce(**{**base, **kw})


def cruzar(raiz: Path, nombre: str, fila_reg) -> None:
    """Guarda `fila_reg` en el registro y el cruce que `cruzar-nombres` guardaría hoy para `nombre`
    (evaluado de verdad contra el estado de `raiz`): los consumidores re-evalúan los cruces, así
    que uno inventado a mano no cuenta."""
    from acera import cruces, registro as reg_mod
    from acera.identidad import leer_estado
    previas = reg_mod.cargar(raiz) if (raiz / "datos" / "registro_ministerio.csv").is_file() else []
    reg_mod._guardar(raiz, [*previas, fila_reg])
    c = cruces.evaluar(nombre, [fila_reg], leer_estado(raiz / "estado"), {}, {}, date(2026, 12, 2))
    assert not isinstance(c, str), c
    cruces.guardar(raiz, c)


def fila_estela(**kw):
    from acera import registro as reg_mod
    base = dict(mes="2026-10", nombre="BESS Estela", nombre_anterior="BESS PFV Aurora Solar",
                grupo="Zelestra Energy", region="Tarapacá", comuna="Pozo Almonte", mw=None,
                mwh=935.0, estado="operacion", fecha_prevista="")
    return reg_mod.FilaRegistro(**{**base, **kw})


def fila_aurora(**kw) -> dict:
    return fila("http://x/n", id_proyecto="P0099", valor="Sungrow", cita=CITA_AURORA, **kw)


def con_estela(raiz: Path) -> None:
    escribir_estado(raiz / "estado", [registro(), estela()])


def test_verificar_fila_acepta_nombres_extra_solo_para_ese_proyecto():
    d = dato(id_proyecto="P0099", valor="Sungrow", cita=CITA_AURORA)
    reg = estela()
    assert verificar_fila(d, NOTA_AURORA, reg, Alias({})) != []
    assert verificar_fila(d, NOTA_AURORA, reg, Alias({}), nombres_extra=("Aurora",)) == []
    # y no se vuelve "conocido" de otro: la cita de Kimal que solo dice Aurora sigue sin nombrarlo
    d_kimal = dato(valor="Sungrow", cita=CITA_AURORA)
    assert verificar_fila(d_kimal, NOTA_AURORA, registro(), Alias({})) != []


def test_verificar_acepta_nombre_comercial_con_cruce(raiz, capsys):
    from acera import cruces
    con_estela(raiz)
    cruzar(raiz, "Aurora", fila_estela())
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA_AURORA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila_aurora() | {"fuente_url": srv.url("/n")}])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err


def test_verificar_rechaza_nombre_comercial_sin_cruce(raiz, capsys):
    con_estela(raiz)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA_AURORA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila_aurora() | {"fuente_url": srv.url("/n")}])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no menciona al proyecto BESS Estela" in out


def test_nombre_comercial_de_otro_proyecto_sigue_siendo_ajeno(raiz, capsys):
    from acera import cruces
    con_estela(raiz)
    cruzar(raiz, "Aurora", fila_estela())  # Aurora es de P0099, no de Kimal (P0001)
    nota = ("Se informó que BYD suministrará las baterías del proyecto Aurora, "
            "de 100 MW y 400 MWh, en la región de Antofagasta.")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"), cita=nota.split(",")[0])])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no menciona al proyecto Kimal BESS" in out
    assert "nombra otro proyecto" not in out  # Aurora no se vuelve "conocido" de nadie


def test_cruce_dañado_hace_fallar_verificar_con_mensaje(raiz, capsys):
    con_estela(raiz)
    (raiz / "datos" / "cruces.csv").write_text("id_proyecto,nombre\nP0099,Aurora\n", encoding="utf-8")
    escribir_proveedores(raiz, [fila("http://x/n")])
    codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "cruces.csv" in err and "columnas" in err


def test_la_cifra_se_compara_con_el_mwh_corregido_si_el_mapa_trae_error_de_unidad(raiz, capsys):
    from acera.capacidades import Correccion, guardar
    escribir_estado(raiz / "estado", [registro(), estela(mwh=0.935, mw_alm=250.0)])
    nota = f"{CITA_AURORA}, with 935 MWh of storage. BESS Estela tendrá 935 MWh de capacidad."
    c = Correccion(id_proyecto="P0099", mwh_mapa=0.935, mwh_corregido=935.0, factor=1000.0,
                   duracion_antes=0.004, duracion_despues=3.7, fuente_url="http://x/c",
                   tipo_fuente="oficial", cita="x", fecha="2026-12-02", fecha_fuente="")
    cruzar(raiz, "Aurora", fila_estela())
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        escribir_proveedores(raiz, [fila_aurora() | {"fuente_url": srv.url("/n")}])
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 0 and "aviso: P0099 bateria Sungrow" in out  # 0,935 MWh frente a 935
        assert "distintas de las del mapa (250,0 MW, 0,935 MWh)" in out
        guardar(raiz, replace(c, fuente_url=srv.url("/n"), tipo_fuente="prensa",
                              cita="BESS Estela tendrá 935 MWh de capacidad"))
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and "aviso:" not in out, out + err


# --- correcciones de capacidad (datos/correcciones_mwh.csv) ---------------------------------------

CITA_ELENA = "Elena BESS tendrá 3.010 MWh de capacidad"
NOTA_ELENA = f"Grenergy informó que {CITA_ELENA} en la región de Antofagasta."


def elena(**kw) -> Registro:
    return registro(id="P0003", nombre="Elena BESS", nombre_norm="elena bess", titular="Grenergy",
                    titular_norm="grenergy", region="Antofagasta", mw_alm=430.0, mwh=3.01, **kw)


def correccion(url: str, **kw):
    from acera.capacidades import Correccion
    base = dict(id_proyecto="P0003", mwh_mapa=3.01, mwh_corregido=3010.0, factor=1000.0,
                duracion_antes=0.007, duracion_despues=7.0, fuente_url=url, tipo_fuente="prensa",
                cita=CITA_ELENA, fecha="2026-12-02", fecha_fuente="2026-11-20")
    return Correccion(**{**base, **kw})


def registrar(raiz: Path, c) -> None:
    from acera import capacidades
    escribir_estado(raiz / "estado", [registro(), elena()])
    escribir_proveedores(raiz, [])
    capacidades.guardar(raiz, c)


def test_verificar_datos_comprueba_correccion_de_prensa(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA_ELENA}</p>"),
                   "/otra": html("<p>Grenergy habló de otra cosa.</p>")}) as srv:
        registrar(raiz, correccion(srv.url("/otra")))  # la cita no está en la fuente
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 1 and "P0003" in out and "la cita no aparece en la fuente" in out
        assert srv.url("/otra") in out
        (raiz / "datos" / "correcciones_mwh.csv").unlink()
        registrar(raiz, correccion(srv.url("/n")))  # la cita está y dice 3.010 MWh
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err
    assert "1 corrección" in err


@pytest.mark.parametrize("cita, esperado", [
    ("Elena BESS tendrá 5.000 MWh de capacidad", "no coinciden"),
    ("El nuevo sistema tendrá 3.010 MWh de capacidad", "no nombra al proyecto"),
    ("Elena BESS tendrá una capacidad enorme", "ninguna cifra"),
    ("Kimal BESS tendrá 3.010 MWh de capacidad", "nombra otro proyecto"),
])
def test_correccion_con_cita_que_no_nombra_o_no_coincide_falla(raiz, capsys, cita, esperado):
    nota = f"Grenergy informó que {cita} en la región de Antofagasta."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        registrar(raiz, correccion(srv.url("/n"), cita=cita))
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and esperado in out and "P0003" in out


@pytest.mark.parametrize("cita", ["Elena BESS tendrá 3,01 GWh de capacidad",
                                  "Elena BESS tendrá 3010 MWh de capacidad"])
def test_correccion_entiende_gwh_con_coma_y_mwh_sin_punto(raiz, capsys, cita):
    nota = f"Grenergy informó que {cita} en la región de Antofagasta."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        registrar(raiz, correccion(srv.url("/n"), cita=cita))
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0, out + err


def test_correccion_acepta_el_nombre_comercial_con_cruce(raiz, capsys):
    from acera import cruces
    cita = "Aurora tendrá 3.010 MWh de capacidad"
    nota = f"Grenergy informó que {cita} en la región de Antofagasta."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        registrar(raiz, correccion(srv.url("/n"), cita=cita))
        codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 1 and "no nombra al proyecto" in out
        cruzar(raiz, "Aurora", fila_estela(nombre="BESS Elena", nombre_anterior="BESS Aurora",
                                            grupo="Grenergy", region="Antofagasta", mwh=3010.0))
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0, out + err


def test_correccion_con_fuente_inaccesible_es_no_verificable(raiz, capsys):
    with Servidor(BLOQUEADO) as srv:
        registrar(raiz, correccion(srv.url("/n")))
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable" in out and "P0003" in out and "403" in out


def test_correccion_con_robots_que_bloquea_se_verifica_contra_la_copia(raiz, capsys):
    with Servidor({"/robots.txt": html("User-agent: *\nDisallow: /n", "text/plain"),
                   "/n": html("<p>otra cosa</p>")}) as srv:
        copiar(raiz, srv.url("/n"), NOTA_ELENA)
        registrar(raiz, correccion(srv.url("/n")))
        codigo, out, err = verificar(capsys, raiz)
        assert codigo == 0 and out == "", out + err
        assert "verificada contra copia archivada" in err and "P0003" in err
        assert srv.rutas_pedidas == ["/robots.txt"]
        # una copia sin la cita sigue siendo fallo
        copiar(raiz, srv.url("/n"), "Grenergy habló de otra cosa.", fecha="2026-12-02")
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "la cita no aparece en la fuente" in out


def test_correccion_a_un_id_que_no_existe_se_reporta(raiz, capsys):
    from acera import capacidades
    escribir_proveedores(raiz, [])
    capacidades.guardar(raiz, correccion("http://x/n", id_proyecto="P7777"))
    codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "P7777" in out and "no está en estado/proyectos.csv" in out


def test_desde_tambien_filtra_las_correcciones(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/otra": html("<p>nada</p>")}) as srv:
        registrar(raiz, correccion(srv.url("/otra"), fecha="2026-11-01"))
        codigo, out, _ = verificar(capsys, raiz, "--desde", "2026-12-01")
        assert codigo == 0 and srv.rutas_pedidas == []
        codigo, out, _ = verificar(capsys, raiz, "--desde", "2026-11-01")
    assert codigo == 1


# --- correcciones oficiales: la línea del registro del Ministerio ---------------------------------

URL_PLANTILLA = ("https://energia.gob.cl/sites/default/files/documentos/"
                 "reporte_de_proyectos_-_{mes_nombre}_{anio}.pdf")
URL_OCTUBRE = URL_PLANTILLA.format(mes_nombre="octubre", anio="2026")


class SinRed:
    """Un descargador que falla si alguien intenta bajar algo: el registro es un archivo local."""
    def descargar(self, url):
        raise AssertionError(f"no debía descargar {url}")


def con_registro(raiz: Path, mwh: float = 3010.0):
    """Config con la plantilla, registro de octubre con Elena, cruce fuerte y corrección oficial."""
    import json
    from acera import cruces, registro as reg_mod
    (raiz / "config").mkdir(exist_ok=True)
    (raiz / "config" / "pais.json").write_text(
        json.dumps({"tolerancia": 0.15, "plantilla_url_reporte": URL_PLANTILLA}), encoding="utf-8")
    f = reg_mod.FilaRegistro(mes="2026-10", nombre="BESS Elena", nombre_anterior="",
                             grupo="Grenergy", region="Antofagasta", comuna="María Elena",
                             mw=None, mwh=mwh, estado="operacion", fecha_prevista="")
    reg_mod._guardar(raiz, [f])
    cita = cruces._cita(f)
    cruces.guardar(raiz, cruce(id_="P0003", nombre="BESS Elena", nombre_registro=f.nombre,
                               cita=cita, fuente_url=URL_OCTUBRE,
                               anclas=("region", "mwh_unidad", "grupo")))
    registrar(raiz, correccion(URL_OCTUBRE, tipo_fuente="oficial", cita=cita, fecha_fuente=""))
    return f


def cruce_deja_de_sostenerse(raiz: Path, id_: str = "P0003") -> None:
    """El mapa cambia: `id_` pasa a otra región y el cruce guardado ya no re-evalúa a ese
    proyecto. `cruces.csv` queda igual (dice "fuerte"): R13, la fuerza guardada no cuenta, solo la
    de hoy."""
    from acera.identidad import leer_estado
    proyectos = [replace(p, region="Atacama") if p.id == id_ else p
                 for p in leer_estado(raiz / "estado")]
    escribir_estado(raiz / "estado", proyectos)


def verificar_sin_red(capsys, raiz: Path):
    capsys.readouterr()
    codigo = main(["verificar-datos", "--raiz", str(raiz)], sesion=SinRed())
    salida = capsys.readouterr()
    return codigo, salida.out, salida.err


LINEA_FALTA = ("la cita no es una línea del reporte de 2026-10 en "
               "datos/registro_ministerio.csv (falta ese mes o esa línea, o cambió)")
SIN_CRUCE = ("no hay un cruce fuerte en datos/cruces.csv entre P0003 y la línea "
             "«BESS Elena» del registro de 2026-10")
MWH_DISTINTO = "el MWh del registro (3.010) no coincide con mwh_corregido (700; ±15%)"


def test_verificar_datos_correccion_oficial_exige_linea_en_el_registro(raiz, capsys):
    from acera import registro as reg_mod
    f = con_registro(raiz)
    codigo, out, err = verificar_sin_red(capsys, raiz)  # la línea existe: pasa, sin red
    assert codigo == 0 and out == "", out + err
    reg_mod._guardar(raiz, [replace(f, mwh=700.0)])  # el registro ya no dice 3.010 MWh
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and "P0003" in out and LINEA_FALTA in out
    assert MWH_DISTINTO not in out and "cruce fuerte" not in out
    reg_mod._guardar(raiz, [replace(f, mes="2026-09")])  # el mes citado ya no está
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and LINEA_FALTA in out
    (raiz / "datos" / "registro_ministerio.csv").unlink()  # sin registro
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and LINEA_FALTA in out


def test_correccion_oficial_de_factor_libre_se_verifica_igual_con_su_linea_y_su_cruce(raiz, capsys):
    """El factor libre (confirmado por la persona dueña) lo revisa `validar`; aquí la línea del
    registro, su MWh y el cruce fuerte se exigen igual que con el factor 1000."""
    con_registro(raiz)
    ruta = raiz / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(",3.01,3010,1000,", ",3762.5,3010,0.8,"),
                    encoding="utf-8")
    assert ",0.8," in ruta.read_text(encoding="utf-8")
    assert verificar_sin_red(capsys, raiz)[0] == 0
    cruce_deja_de_sostenerse(raiz)
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and SIN_CRUCE in out


def test_correccion_oficial_con_mwh_corregido_distinto_del_registro_falla(raiz, capsys):
    con_registro(raiz)  # la línea existe y dice 3.010 MWh; la corrección dice 700
    ruta = raiz / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(",3010,", ",700,"), encoding="utf-8")
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and MWH_DISTINTO in out
    assert LINEA_FALTA not in out and "cruce fuerte" not in out


def test_correccion_con_url_del_ministerio_y_otro_tipo_de_fuente_falla(raiz, capsys):
    con_registro(raiz)
    ruta = raiz / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(",oficial,", ",prensa,"),
                    encoding="utf-8")
    assert ",prensa," in ruta.read_text(encoding="utf-8")
    codigo, out, _ = verificar_sin_red(capsys, raiz)  # no descarga: la URL es la del Ministerio
    assert codigo == 1 and "tipo_fuente debe ser oficial (dice prensa)" in out


def test_correccion_oficial_con_cruce_que_hoy_no_se_sostiene_falla(raiz, capsys):
    """R13: el cruce guardado dice "fuerte", pero con el mapa de hoy ya no lleva a P0003."""
    con_registro(raiz)
    assert verificar_sin_red(capsys, raiz)[0] == 0
    cruce_deja_de_sostenerse(raiz)
    assert ",fuerte," in (raiz / "datos" / "cruces.csv").read_text(encoding="utf-8")
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and SIN_CRUCE in out
    assert LINEA_FALTA not in out and MWH_DISTINTO not in out


def test_correccion_oficial_con_dos_filas_del_mismo_nombre_exige_el_cruce_de_esa_linea(raiz, capsys):
    """Dos filas "BESS Aurora" en octubre: el cruce fuerte de P0099 es con la de Tarapacá; una
    corrección que cita la línea de Antofagasta (otro proyecto) no pasa."""
    import json
    from acera import capacidades, cruces, registro as reg_mod
    (raiz / "config").mkdir(exist_ok=True)
    (raiz / "config" / "pais.json").write_text(
        json.dumps({"tolerancia": 0.15, "plantilla_url_reporte": URL_PLANTILLA}), encoding="utf-8")
    tarapaca = reg_mod.FilaRegistro(
        mes="2026-10", nombre="BESS Aurora", nombre_anterior="", grupo="Zelestra Energy",
        region="Tarapacá", comuna="Pozo Almonte", mw=None, mwh=935.0, estado="operacion",
        fecha_prevista="")
    antofagasta = replace(tarapaca, grupo="Otro Grupo", region="Antofagasta", comuna="Calama",
                          mwh=120.0)
    reg_mod._guardar(raiz, [tarapaca, antofagasta])
    escribir_estado(raiz / "estado", [registro(), estela(
        mwh=0.935, titular="Zelestra Energy SpA", titular_norm="zelestra energy spa")])
    c = cruces.evaluar("Aurora", [tarapaca], [registro(), estela(mwh=0.935, titular="Zelestra Energy SpA",
                                                    titular_norm="zelestra energy spa")],
                       {}, {}, date(2026, 12, 2))
    assert not isinstance(c, str), c
    cruces.guardar(raiz, c)
    escribir_proveedores(raiz, [])

    def corregir(linea, mwh):
        (raiz / "datos" / "correcciones_mwh.csv").unlink(missing_ok=True)
        capacidades.guardar(raiz, correccion(
            URL_OCTUBRE, id_proyecto="P0099", mwh_mapa=0.935 if mwh > 500 else 0.12,
            mwh_corregido=mwh, tipo_fuente="oficial", cita=cruces._cita(linea), fecha_fuente=""))
        return verificar_sin_red(capsys, raiz)

    codigo, out, err = corregir(tarapaca, 935.0)  # la línea del cruce: pasa
    assert codigo == 0 and out == "", out + err
    codigo, out, _ = corregir(antofagasta, 120.0)  # la otra fila con el mismo nombre
    assert codigo == 1 and "no hay un cruce fuerte en datos/cruces.csv entre P0099 y la línea " \
        "«BESS Aurora» del registro de 2026-10" in out


def test_correccion_oficial_con_la_linea_de_otro_proyecto_falla(raiz, capsys):
    from acera import cruces
    f = con_registro(raiz)
    ruta = raiz / "datos" / "cruces.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace("P0003", "P0001"), encoding="utf-8")
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and "cruce fuerte" in out
    assert cruces.cargar(raiz)[0].nombre_registro == f.nombre


def test_correccion_oficial_con_cita_que_no_es_la_linea_del_registro_falla(raiz, capsys):
    from acera import capacidades
    con_registro(raiz)
    ruta = raiz / "datos" / "correcciones_mwh.csv"
    ruta.write_text(ruta.read_text(encoding="utf-8").replace("Grenergy", "Otro grupo"),
                    encoding="utf-8")
    codigo, out, _ = verificar_sin_red(capsys, raiz)
    assert codigo == 1 and "registro_ministerio.csv" in out
    assert capacidades.cargar(raiz)[0].tipo_fuente == "oficial"


def test_verificar_datos_usa_tolerancia_cifras_y_no_la_de_totales(raiz, capsys):
    import json
    nota = NOTA.replace("100 MW y 400 MWh", "150 MW y 480 MWh")  # 20 % sobre los 400 MWh del proyecto

    def correr(**claves):
        """Cuántos avisos de cifras da la corrida (la cita nombra al proyecto: no hay fallo)."""
        (raiz / "config").mkdir(exist_ok=True)
        (raiz / "config" / "pais.json").write_text(
            json.dumps({"tolerancia": 0.15, **claves}), encoding="utf-8")
        with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
            escribir_proveedores(raiz, [fila(srv.url("/n"))])
            codigo, out, _ = verificar(capsys, raiz)
        assert codigo == 0
        return out.count("aviso: ")

    assert correr() == 1
    assert correr(tolerancia=0.5) == 1  # la tolerancia de totales no cambia la verificación
    assert correr(tolerancia_cifras=0.25) == 0


# --- cifras distintas: aviso (no rechazo) cuando la cita nombra el proyecto -------------------------

PAGINA_GRAN_TENO = ("The Central Oasis complex totals 2600 MWh and 241 MW. "
                    f"{CITA_POSESIVO} Gran Teno has 939 MWh of storage and 108 MW, Planchón 402 MWh "
                    "and 49 MW, Tamango 168 MWh and 340 MW, and Monte Águila 1.1 GWh. More text.")
CONOCIDOS_OASIS = ["Parque Fotovoltaico Planchón", "BESS Tamango", "Parque Fotovoltaico Monte Águila"]


def gran_teno() -> Registro:
    return registro(id="P0102", nombre="BESS Gran Teno", nombre_norm="bess gran teno",
                    region="Maule", mw_alm=200.0, mwh=800.0)


def fila_gran_teno(**kw) -> Dato:
    return dato(id_proyecto="P0102", cita=CITA_POSESIVO, **kw)


def test_cifras_distintas_con_proyecto_nombrado_en_la_cita_son_aviso():
    """Caso real (ess-news): la prensa da 939 MWh y el mapa 800; la cita nombra "Gran Teno"
    (nombre comercial con cruce) y a BYD: no se rechaza, se avisa a la persona dueña."""
    avisos: list[str] = []
    fallos = verificar_fila(fila_gran_teno(), PAGINA_GRAN_TENO, gran_teno(), ALIAS,
                            conocidos=CONOCIDOS_OASIS, nombres_extra=["Gran Teno"], avisos=avisos)
    assert fallos == []
    assert len(avisos) == 1
    assert "cifras de la fuente (" in avisos[0] and "939 MWh" in avisos[0]
    assert "distintas de las del mapa (200,0 MW, 800,0 MWh)" in avisos[0]


def test_cifras_distintas_sin_nombre_en_la_cita_siguen_siendo_fallo():
    """El proyecto solo está en la ventana (la cita no lo nombra): la regla de cifras bloquea."""
    cita = "BYD suministrará las baterías del nuevo proyecto de almacenamiento"
    texto = f"Colbún informó sobre Kimal BESS. {cita}, de 900 MW y 2.000 MWh, en la zona."
    avisos: list[str] = []
    fallos = verificar_fila(dato(cita=cita), texto, registro(), ALIAS, avisos=avisos)
    assert any("las cifras junto a la cita" in f and "no coinciden" in f for f in fallos)
    assert avisos == []


def test_sin_parametro_avisos_conserva_el_rechazo():
    fallos = verificar_fila(fila_gran_teno(), PAGINA_GRAN_TENO, gran_teno(), ALIAS,
                            conocidos=CONOCIDOS_OASIS, nombres_extra=["Gran Teno"])
    assert len(fallos) == 1 and "las cifras junto a la cita" in fallos[0]
    assert "no coinciden (±15%) con las del proyecto (200.0 MW, 800.0 MWh)" in fallos[0]


def test_el_aviso_no_oculta_otros_fallos():
    """Si además la cita no nombra al proveedor, la fila sigue fallando."""
    avisos: list[str] = []
    fallos = verificar_fila(fila_gran_teno(valor="CATL"), PAGINA_GRAN_TENO, gran_teno(), ALIAS,
                            conocidos=CONOCIDOS_OASIS, nombres_extra=["Gran Teno"], avisos=avisos)
    assert any("no nombra al proveedor CATL" in f for f in fallos)
    assert not any("cifras" in f for f in fallos)


def test_cifras_que_coinciden_no_dan_aviso():
    avisos: list[str] = []
    texto = PAGINA_GRAN_TENO.replace("939 MWh", "800 MWh")
    assert verificar_fila(fila_gran_teno(), texto, gran_teno(), ALIAS, conocidos=CONOCIDOS_OASIS,
                          nombres_extra=["Gran Teno"], avisos=avisos) == []
    assert avisos == []


# --- subcomando: archivo datos/avisos_verificacion.csv ------------------------------------------

COLUMNAS_AVISOS = ["id_proyecto", "campo", "valor", "fuente_url", "aviso", "fecha"]


def con_gran_teno(raiz: Path) -> None:
    """P0102 BESS Gran Teno (200 MW, 800 MWh, Maule) con el nombre comercial "Gran Teno"."""
    from acera import registro as reg_mod
    escribir_estado(raiz / "estado", [registro(), registro(id="P0002", nombre="Sol Norte",
                                                           nombre_norm="sol norte"), gran_teno()])
    cruzar(raiz, "Gran Teno", reg_mod.FilaRegistro(
        mes="2026-10", nombre="BESS Gran Teno", nombre_anterior="", grupo="Grenergy", region="Maule",
        comuna="Teno", mw=None, mwh=800.0, estado="operacion", fecha_prevista=""))


def fila_cli_gran_teno(url: str, **kw) -> dict:
    return fila(url, id_proyecto="P0102", cita=CITA_POSESIVO, **kw)


def leer_avisos(raiz: Path) -> list[dict]:
    with open(raiz / "datos" / "avisos_verificacion.csv", encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        assert lector.fieldnames == COLUMNAS_AVISOS
        return list(lector)


def test_verificar_datos_escribe_el_archivo_de_avisos_y_lo_reemplaza(raiz, capsys):
    con_gran_teno(raiz)
    otra = {"id_proyecto": "P0001", "campo": "epc", "valor": "Tesla", "fuente_url": "http://otra/x",
            "aviso": "cifras de la fuente (1 MWh) distintas de las del mapa (100,0 MW, 400,0 MWh)",
            "fecha": "2026-01-01"}
    vieja = {"id_proyecto": "P0102", "campo": "bateria", "valor": "BYD", "fuente_url": "",
             "aviso": "aviso viejo", "fecha": "2026-01-01"}
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{PAGINA_GRAN_TENO}</p>")}) as srv:
        url = srv.url("/n")
        # la otra fila existe pero es anterior a --desde: no se verifica en esta corrida
        escribir_proveedores(raiz, [fila_cli_gran_teno(url), fila(
            "http://otra/x", id_proyecto="P0001", campo="epc", valor="Tesla", fecha="2026-01-01")])
        ruta = raiz / "datos" / "avisos_verificacion.csv"
        with open(ruta, "w", encoding="utf-8", newline="") as f:  # una fila de esta corrida y otra no
            w = csv.DictWriter(f, fieldnames=COLUMNAS_AVISOS)
            w.writeheader()
            w.writerows([otra, {**vieja, "fuente_url": url}])
        codigo, out, err = verificar(capsys, raiz, "--desde", "2026-06-01")
    assert codigo == 0, out + err
    lineas = [l for l in out.splitlines() if l.startswith("aviso: ")]
    assert len(lineas) == 1 and lineas[0].startswith("aviso: P0102 bateria BYD: cifras de la fuente (")
    assert "939 MWh" in lineas[0] and lineas[0].endswith("distintas de las del mapa (200,0 MW, 800,0 MWh)")
    assert "1 fila(s) con aviso de cifras" in err
    filas = {(f["id_proyecto"], f["campo"], f["valor"]): f for f in leer_avisos(raiz)}
    assert set(filas) == {("P0102", "bateria", "BYD"), ("P0001", "epc", "Tesla")}
    nueva = filas[("P0102", "bateria", "BYD")]
    assert nueva["fuente_url"] == url and "aviso viejo" not in nueva["aviso"]
    assert "939 MWh" in nueva["aviso"] and nueva["fecha"] == date.today().isoformat()
    assert filas[("P0001", "epc", "Tesla")] == otra  # no se verificó en esta corrida: se conserva
    assert not list((raiz / "datos").glob(".*tmp*")) and not list((raiz / "datos").glob("tmp*"))


def test_las_filas_ya_sin_aviso_se_quitan_del_archivo(raiz, capsys):
    con_gran_teno(raiz)
    pagina_ok = PAGINA_GRAN_TENO.replace("939 MWh", "800 MWh")  # ahora la fuente coincide
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{pagina_ok}</p>")}) as srv:
        url = srv.url("/n")
        escribir_proveedores(raiz, [fila_cli_gran_teno(url)])
        with open(raiz / "datos" / "avisos_verificacion.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS_AVISOS)
            w.writeheader()
            w.writerow({"id_proyecto": "P0102", "campo": "bateria", "valor": "BYD",
                        "fuente_url": url, "aviso": "aviso viejo", "fecha": "2026-01-01"})
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and out == "", out + err
    assert "0 fila(s) con aviso de cifras" in err
    assert leer_avisos(raiz) == []


def test_un_aviso_cuya_fila_ya_no_esta_confirmada_se_quita(raiz, capsys):
    """Si la dueña cambia el valor o la URL de la fila, o la pasa a sin_dato, su aviso no queda
    huérfano en el archivo; y dos filas con la misma clave no duplican el aviso."""
    con_gran_teno(raiz)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{PAGINA_GRAN_TENO}</p>")}) as srv:
        url = srv.url("/n")
        escribir_proveedores(raiz, [fila_cli_gran_teno(url), fila_cli_gran_teno(url)])
        assert verificar(capsys, raiz)[0] == 0
        assert [(a["id_proyecto"], a["valor"]) for a in leer_avisos(raiz)] == [("P0102", "BYD")]
        # la fila cambia de proveedor: el aviso de BYD ya no corresponde a ninguna fila
        escribir_proveedores(raiz, [fila_cli_gran_teno(url, valor="Huawei")])
        verificar(capsys, raiz, "--desde", "2999-01-01")  # nada que verificar en esta corrida
    assert all(a["valor"] != "BYD" for a in leer_avisos(raiz))


def test_una_fila_que_no_se_pudo_verificar_conserva_su_aviso(raiz, capsys):
    con_gran_teno(raiz)
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": (500, {}, b"error")}) as srv:
        url = srv.url("/n")
        escribir_proveedores(raiz, [fila_cli_gran_teno(url)])
        previo = {"id_proyecto": "P0102", "campo": "bateria", "valor": "BYD", "fuente_url": url,
                  "aviso": "aviso previo", "fecha": "2026-01-01"}
        with open(raiz / "datos" / "avisos_verificacion.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS_AVISOS)
            w.writeheader()
            w.writerow(previo)
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable" in out
    assert leer_avisos(raiz) == [previo]


def test_sin_avisos_ni_archivo_previo_no_se_crea_el_archivo(raiz, capsys):
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{NOTA}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"))])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 0 and not (raiz / "datos" / "avisos_verificacion.csv").exists()
    assert "0 fila(s) con aviso de cifras" in err


def test_cifras_distintas_con_el_proyecto_solo_en_la_ventana_siguen_fallando_en_el_cli(raiz, capsys):
    cita = "BYD suministrará las baterías del nuevo proyecto de almacenamiento"
    nota = f"Colbún informó sobre Kimal BESS. {cita}, de 900 MW y 2.000 MWh, en la zona."
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/n": html(f"<p>{nota}</p>")}) as srv:
        escribir_proveedores(raiz, [fila(srv.url("/n"), cita=cita)])
        codigo, out, _ = verificar(capsys, raiz)
    assert codigo == 1 and "las cifras junto a la cita" in out and "aviso:" not in out
    assert not (raiz / "datos" / "avisos_verificacion.csv").exists()


# --- filas deducido: titular + apertura de la nota ------------------------------------------------

TITULAR = "Transelec y Clou Electronics firman acuerdo estratégico por sistema de almacenamiento"
APERTURA = ("La empresa chilena cerró la compra de las baterías del sistema BESS que desarrolla "
            "junto a Copec en el parque Granja Solar, de 105 MW y 420 MWh.")
NOTA_D = "Menú Inicio Energía " + TITULAR + " " + APERTURA
CARTERA = ("proyectos", "cartera")


def reg_d(**kw) -> Registro:
    return registro(nombre="BESS Granja Solar", titular="Transelec", mw_alm=105.0, mwh=420.0, **kw)


def dato_d(**kw) -> Dato:
    base = dict(tipo_fuente="deducido", valor="Clou Electronics", cita=TITULAR)
    return dato(**(base | kw))


def deducido(texto=NOTA_D, titular=TITULAR, d=None, **kw):
    kw.setdefault("nombres_extra", ["Granja Solar"])
    kw.setdefault("palabras_cartera", CARTERA)
    return verificar_deducido(d or dato_d(), texto, titular, reg_d(), ALIAS, **kw)


def test_deducido_titular_y_apertura_pasa():
    assert deducido() == []


def test_deducido_cita_fuera_del_titular_falla():
    relleno = " ".join(f"Párrafo {i} sin nada que ver." for i in range(1, 20))
    cita = "Clou Electronics suministrará las baterías del sistema de almacenamiento Granja Solar"
    nota = f"{NOTA_D} {relleno} {cita}. Fin."
    fallos = deducido(nota, d=dato_d(cita=cita))
    assert any("titular" in f and "posición" in f for f in fallos), fallos


def test_deducido_proyecto_fuera_de_la_ventana_falla():
    apertura = APERTURA.replace("parque Granja Solar", "parque lejano")
    nota = "Menú " + TITULAR + " " + apertura + " " + "x " * 500 + "Granja Solar"
    fallos = deducido(nota)
    assert any("junto a la cita la fuente no menciona al proyecto" in f for f in fallos), fallos


def test_deducido_con_otro_proyecto_en_la_ventana_falla():
    fallos = deducido(NOTA_D + " También Sol Norte.", conocidos=["sol norte"])
    assert any("otro proyecto" in f and "sol norte" in f for f in fallos), fallos


def test_deducido_cartera_falla():
    titular = "Metlen firma contrato por 3 proyectos BESS"
    nota = f"Menú {titular} Clou Electronics proveerá baterías para Granja Solar, de 105 MW."
    cita = "Metlen firma contrato por 3 proyectos BESS con Clou Electronics baterías"
    fallos = deducido(nota.replace(titular, cita), titular=cita, d=dato_d(cita=cita))
    assert any("cartera" in f for f in fallos), fallos


def test_deducido_titular_repetido_basta_una_aparicion():
    nota = ("Inicio > " + TITULAR + " " + "relleno " * 100 + TITULAR
            + " " + APERTURA)
    assert deducido(nota) == []


def test_deducido_sin_titular_no_es_verificable():
    fallos = deducido(titular="")
    assert any("no verificable: la fuente no tiene titular detectable" in f for f in fallos)


def test_deducido_con_cifras_incoherentes_falla():
    nota = NOTA_D.replace("105 MW y 420 MWh", "900 MW y 3.000 MWh")
    fallos = deducido(nota)
    assert any("cifras" in f for f in fallos), fallos


def test_deducido_rechazado_falla():
    fallos = deducido(rechazos={("P0001", "http://x/n")})
    assert fallos and "rechaz" in fallos[0]


def test_deducido_cita_corta_o_larga_falla():
    assert any("palabras" in f for f in deducido(d=dato_d(cita="Clou Electronics firma")))
    larga = TITULAR + " " + "palabra " * 60
    assert any("400" in f for f in deducido(d=dato_d(cita=larga)))


def test_deducido_cita_sin_proveedor_o_rol_falla():
    assert any("proveedor" in f for f in deducido(d=dato_d(valor="Tesla")))
    cita = "Transelec y Clou Electronics firman acuerdo estratégico por un contrato"
    nota = f"Menú {cita} {APERTURA}"
    assert any("rol" in f for f in deducido(nota, titular=cita, d=dato_d(cita=cita)))


def md_d(raiz, url, con_titular=True):
    texto = (f"# {TITULAR}\n\n" if con_titular else "") + APERTURA
    copiar(raiz, url, texto)


def test_deducido_en_copia_archivada_usa_titular_markdown(raiz, capsys):
    with Servidor(ROBOTS_PROHIBE) as srv:
        md_d(raiz, srv.url("/n"))
        escribir_proveedores(raiz, [fila(srv.url("/n"), tipo_fuente="deducido",
                                         valor="Clou Electronics", cita=TITULAR)])
        escribir_estado(raiz / "estado", [reg_d()])
        (raiz / "datos" / "alias.csv").write_text(
            "tipo,variante,canonico\nproyecto,Granja Solar,BESS Granja Solar\n", encoding="utf-8")
        codigo, out, err = verificar(capsys, raiz)
        assert codigo == 0, out + err
        md_d(raiz, srv.url("/n"), con_titular=False)
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "no verificable: la fuente no tiene titular detectable" in out


def test_verificar_datos_cli_con_deducido(raiz, capsys):
    pagina = f"<html><body><nav>Menú Inicio</nav><h1>{TITULAR}</h1><p>{APERTURA}</p></body></html>"
    malo = pagina.replace("105 MW y 420 MWh", "900 MW y 3.000 MWh")
    with Servidor({"/robots.txt": ROBOTS_ABIERTO, "/ok": html(pagina), "/mal": html(malo)}) as srv:
        escribir_estado(raiz / "estado", [reg_d()])
        alias = raiz / "datos" / "alias.csv"
        alias.write_text("tipo,variante,canonico\nproyecto,Granja Solar,BESS Granja Solar\n",
                         encoding="utf-8")
        f = dict(tipo_fuente="deducido", valor="Clou Electronics", cita=TITULAR)
        escribir_proveedores(raiz, [fila(srv.url("/ok"), **f)])
        codigo, out, err = verificar(capsys, raiz)
        assert codigo == 0 and out == "", out + err
        escribir_proveedores(raiz, [fila(srv.url("/mal"), **f)])
        codigo, out, err = verificar(capsys, raiz)
    assert codigo == 1 and "cifras" in out


def test_deducido_cartera_en_el_titular_antes_de_la_cita_falla():
    titular = ("Metlen cierra 3 proyectos BESS: Clou Electronics suministrará las baterías del "
               "sistema Granja Solar")
    cita = "Clou Electronics suministrará las baterías del sistema Granja Solar"
    nota = f"Menú {titular}. De 105 MW y 420 MWh."
    fallos = deducido(nota, titular=titular, d=dato_d(cita=cita), palabras_cartera=["proyectos"])
    assert any("cartera" in f for f in fallos), fallos


def test_deducido_otro_proyecto_en_el_titular_antes_de_la_cita_falla():
    titular = "Sol Norte y Granja Solar: Clou Electronics suministrará las baterías del sistema"
    cita = "Clou Electronics suministrará las baterías del sistema"
    nota = f"Menú {titular} de 105 MW y 420 MWh en Granja Solar."
    fallos = deducido(nota, titular=titular, d=dato_d(cita=cita), conocidos=["sol norte"])
    assert any("otro proyecto" in f for f in fallos), fallos


def test_deducido_titular_demasiado_corto_falla():
    fallos = deducido(titular="Energía")
    assert any("titular demasiado corto" in f for f in fallos), fallos


def test_deducido_sin_palabras_de_cartera_en_config_usa_la_lista_base():
    cita = "Metlen firma contrato por 3 proyectos BESS con Clou Electronics baterías"
    nota = f"Menú {cita} para Granja Solar, de 105 MW."
    fallos = deducido(nota, titular=cita, d=dato_d(cita=cita), palabras_cartera=())
    assert any("cartera" in f for f in fallos), fallos


def test_deducido_titular_repetido_tarde_en_la_pagina_falla():
    nota = "Menú " + "relleno " * 400 + TITULAR + " " + APERTURA
    fallos = deducido(nota)
    assert any("posición" in f for f in fallos), fallos


# --- página propia del proveedor ---------------------------------------------------------------

HOSTS = {"sungrowpower.com": "Sungrow", "fluenceenergy.com": "Fluence"}
CITA_LILE = ("BESS Lile The project has a total PCS capacity of 201 MW, a total battery capacity "
             "of 802 MWh, uses the PowerTitan 2.0 system, has an expected PO on December 31, and "
             "is located in Mejillones, Antofagasta, Chile.")
CITA_LILE_SIN_CIFRAS = ("BESS Lile The project uses the PowerTitan 2.0 battery system, has an "
                        "expected PO on December 31, and is located in Mejillones, Antofagasta.")
URL_SUNGROW = "https://www.sungrowpower.com/ongoing-projects"


def _verificar_lile(cita=CITA_LILE, host="Sungrow", conocidos=(), mwh=798.0, mw_alm=140.0, **kw):
    reg = registro(nombre="BESS Lile", mwh=mwh, mw_alm=mw_alm, titular="Lile SpA",
                   titular_norm="lile")
    d = dato(valor="Sungrow", tipo_fuente="empresa", fuente_url=URL_SUNGROW, cita=cita)
    d = replace(d, **kw)
    return verificar_fila(d, "Intro. " + cita + " Fin.", reg, Alias({}), conocidos=conocidos,
                          proveedor_del_host=host)


def test_pagina_del_proveedor_confirma_sin_nombrarlo_en_la_cita():
    assert _verificar_lile() == []


def test_pagina_del_proveedor_exige_cifras():
    fallos = _verificar_lile(CITA_LILE_SIN_CIFRAS)
    assert any("cifras obligatorias" in f for f in fallos)


def test_pagina_del_proveedor_con_cifras_lejanas_falla():
    fallos = _verificar_lile(mwh=400.0, mw_alm=100.0)
    assert fallos and any("cifras" in f for f in fallos)


def test_host_ajeno_sigue_exigiendo_proveedor_en_la_cita():
    fallos = _verificar_lile(host=None)
    assert any("la cita no nombra al proveedor" in f for f in fallos)


def test_pagina_del_proveedor_con_valor_de_otro_proveedor_exige_nombrarlo():
    fallos = _verificar_lile(valor="BYD")
    assert any("la cita no nombra al proveedor" in f for f in fallos)


def test_pagina_del_proveedor_no_vale_para_epc():
    fallos = _verificar_lile(campo="epc")
    assert any("la cita no nombra al proveedor" in f for f in fallos)


def test_pagina_del_proveedor_no_vale_si_la_fuente_no_es_empresa():
    fallos = _verificar_lile(tipo_fuente="prensa")
    assert any("la cita no nombra al proveedor" in f for f in fallos)


def test_pagina_del_proveedor_exige_nombrar_el_proyecto_en_la_cita():
    cita = ("The project has a total PCS capacity of 201 MW, a total battery capacity of 802 MWh, "
            "uses the PowerTitan 2.0 system, and is located in Mejillones.")
    assert _verificar_lile(cita)


def test_pagina_del_proveedor_rechaza_otro_proyecto_en_la_cita():
    cita = CITA_LILE + " Also BESS Kimal Norte is nearby."
    fallos = _verificar_lile(cita, conocidos=["BESS Kimal Norte"])
    assert any("otro proyecto" in f for f in fallos)


def test_pagina_del_proveedor_exige_hablar_de_baterias():
    cita = ("BESS Lile has a total capacity of 201 MW and 802 MWh, expected PO on "
            "December 31, located in Mejillones.")
    fallos = _verificar_lile(cita)
    assert any("rol" in f for f in fallos)


def test_proveedor_de_host_acepta_subdominios():
    assert proveedor_de_host("https://es.sungrowpower.com/x", HOSTS) == "Sungrow"
    assert proveedor_de_host("https://www.latam.fluenceenergy.com/x", HOSTS) == "Fluence"


def test_proveedor_de_host_normaliza_www_y_mayusculas():
    assert proveedor_de_host("https://www.SungrowPower.com/x", HOSTS) == "Sungrow"
    assert proveedor_de_host("https://sungrowpower.com/x", HOSTS) == "Sungrow"
    assert proveedor_de_host("https://www.fluenceenergy.com:443/a?b=1", HOSTS) == "Fluence"


@pytest.mark.parametrize("url", [
    "https://evilsungrowpower.com/x", "https://sungrowpower.com.evil.org/x",
    "https://evil.org/sungrowpower.com", "https://sungrowpower.com@evil.org/x",
    "", "no es url"])
def test_proveedor_de_host_rechaza_parecidos(url):
    assert proveedor_de_host(url, HOSTS) is None


# --- ronda de revisión final ----------------------------------------------------------------------

def _sungrow(cita, mw=100.0, mwh=400.0):
    reg = registro(mw_alm=mw, mwh=mwh)
    d = dato(valor="Sungrow", tipo_fuente="empresa", fuente_url=URL_SUNGROW, cita=cita)
    return verificar_fila(d, "Intro. " + cita + " Fin.", reg, Alias({}), proveedor_del_host="Sungrow")


def test_pagina_del_proveedor_falla_si_una_cifra_de_la_cita_esta_lejos():
    cita = "Kimal BESS battery energy storage system, 100MW/800MWh, Antofagasta"
    fallos = _sungrow(cita)
    assert any("cifras de la cita" in f for f in fallos), fallos


def test_pagina_del_proveedor_con_cifras_todas_cerca_pasa():
    assert _sungrow("Kimal BESS battery energy storage system, 100MW/400MWh, Antofagasta") == []


@pytest.mark.parametrize("cita", [
    "Sungrow 1500V PCS solution for Kimal BESS, 100MW/400MWh energy storage project",
    "Sungrow inverter solution for Kimal BESS, 100MW/400MWh energy storage system"])
def test_pagina_del_proveedor_con_pcs_sin_baterias_falla(cita):
    fallos = _sungrow(cita)
    assert any("PCS" in f for f in fallos), fallos


def test_pagina_del_proveedor_con_pcs_y_bateria_pasa():
    assert _sungrow("Kimal BESS PCS and PowerTitan battery energy storage system, "
                    "100MW/400MWh") == []


def test_deducido_cifra_de_la_cita_lejana_falla_aunque_la_ventana_coincida():
    cita = "Clou Electronics suministrará baterías de 900 MWh a Colbún"
    nota = f"Menú {cita}. La planta Kimal BESS de 100 MW, en Antofagasta."
    d = dato_d(cita=cita)
    fallos = verificar_deducido(d, nota, cita, registro(), ALIAS, nombres_extra=["Kimal BESS"],
                                palabras_cartera=CARTERA)
    assert any("cifras de la cita" in f for f in fallos), fallos


def test_deducido_rechazo_compara_urls_normalizadas():
    fallos = deducido(d=dato_d(fuente_url="https://x.cl/nota/?utm_source=a"),
                      rechazos={("P0001", "https://X.cl/nota/")})
    assert fallos and "rechaz" in fallos[0]


def test_url_normalizada():
    from acera.datos import url_normalizada
    assert (url_normalizada("HTTP://www.X.cl/nota/?utm_source=a&id=2#f")
            == url_normalizada("https://x.cl/nota?id=2") == "x.cl/nota?id=2")


def test_deducido_palabras_nuevas_de_cartera_fallan():
    cita = ("Clou Electronics suministrará baterías para tres sistemas de almacenamiento de "
            "Colbún. Entre ellos destaca Kimal BESS.")
    nota = f"Menú {cita} Antofagasta."
    fallos = verificar_deducido(dato_d(cita=cita), nota, cita, registro(), ALIAS,
                                nombres_extra=["Kimal BESS"], palabras_cartera=())
    assert any("cartera" in f for f in fallos), fallos


# --- PCS, otros proveedores y cifras de PCS (página propia del proveedor) ------------------------

CITA_LILE_SOLO_PCS = ("BESS Lile The project has a total PCS capacity of 201 MW, a total battery "
                      "capacity of 802 MWh, has an expected PO on December 31, and is located in "
                      "Mejillones, Antofagasta.")


def test_pagina_del_proveedor_solo_pcs_sin_producto_de_bateria_falla():
    fallos = _verificar_lile(CITA_LILE_SOLO_PCS)
    assert any("PCS" in f for f in fallos), fallos


def test_pagina_del_proveedor_celdas_sueltas_no_cuentan_como_bateria():
    cita = CITA_LILE_SOLO_PCS.replace("battery capacity", "cells capacity")
    assert any("PCS" in f for f in _verificar_lile(cita))


def test_pagina_del_proveedor_pcs_con_producto_de_otro_proveedor_falla():
    cita = CITA_LILE.replace("PowerTitan 2.0", "Megapack")
    assert any("PCS" in f for f in _verificar_lile(cita))


def test_pagina_del_proveedor_sin_pcs_basta_con_hablar_de_baterias():
    cita = ("BESS Lile The project has a battery capacity of 140 MW and 798 MWh, expected PO on "
            "December 31, located in Mejillones.")
    assert _verificar_lile(cita) == []


def test_pagina_del_proveedor_nombra_a_otro_proveedor_de_baterias_falla():
    cita = CITA_LILE + " Cells supplied by CATL."
    fallos = _verificar_lile(cita)
    assert any("CATL" in f for f in fallos), fallos


def test_pagina_del_proveedor_mw_de_pcs_se_ignora_pero_mwh_manda():
    assert _verificar_lile() == []  # 201 MW de PCS vs 140 MW del mapa: se ignora
    fallos = _verificar_lile(mwh=400.0)
    assert any("cifras" in f for f in fallos), fallos


def test_pagina_del_proveedor_mw_de_bateria_tras_el_pcs_no_se_ignora():
    cita = ("BESS Lile The project has PCS capacity of 201 MW, battery power of 300 MW, 798 MWh, "
            "uses the PowerTitan 2.0 system, located in Mejillones.")
    assert any("cifras" in f for f in _verificar_lile(cita))


def test_deducido_sistemas_solo_es_cartera_con_numero_o_cuantificador():
    cartera = ("proyectos", "sistemas", "systems")
    uno = "Clou Electronics suministrará baterías para un sistema de almacenamiento de Granja Solar"
    nota = f"Menú {uno}. Sistemas de control incluidos. Fin."
    assert verificar_deducido(dato_d(cita=uno), nota, uno, reg_d(), ALIAS,
                              nombres_extra=["Granja Solar"], palabras_cartera=cartera) == []
    for cita in ("Clou Electronics suministrará baterías para 3 sistemas de Granja Solar",
                 "Clou Electronics will supply batteries for several systems at Granja Solar"):
        fallos = verificar_deducido(dato_d(cita=cita), f"Menú {cita}.", cita, reg_d(), ALIAS,
                                    nombres_extra=["Granja Solar"], palabras_cartera=cartera)
        assert any("cartera" in f for f in fallos), fallos


# --- candidato: solo cita literal y >= 6 palabras --------------------------------------------

def test_verificar_candidato_solo_exige_cita_literal_y_seis_palabras():
    from acera.verificar import verificar_candidato
    texto = "Sungrow y BYD proveerán baterías para varios proyectos de la cartera del grupo."
    cita = "Sungrow y BYD proveerán baterías para varios proyectos"
    assert verificar_candidato(dato(valor="Otro", tipo_fuente="candidato", cita=cita), texto) == []
    f = verificar_candidato(dato(tipo_fuente="candidato", cita="Sungrow proveerá nada"), texto)
    assert any("menos de 6 palabras" in x for x in f)
    f = verificar_candidato(dato(tipo_fuente="candidato", cita="esta cita no aparece en la fuente"),
                            texto)
    assert any("cita" in x for x in f)
