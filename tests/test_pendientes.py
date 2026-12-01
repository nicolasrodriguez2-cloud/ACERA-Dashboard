from datetime import date

from acera.datos import Dato
from acera.identidad import Registro
from acera.pendientes import generar_pendientes

HOY = date(2026, 11, 30)
SIN_CAMBIOS = {"nuevos": [], "retirados": [], "cambios_estado": [], "posibles_renombres": []}


def reg(id_, mwh=None, mw_alm=None, retirado=False, renombre="", region="Atacama",
        titular="Titular", nombre=None, estado="Aprobado") -> Registro:
    nombre = nombre or f"Proyecto {id_}"
    return Registro(id=id_, clave_url="", nombre=nombre, titular=titular,
                    nombre_norm=nombre.lower(), titular_norm=titular.lower(), region=region,
                    tecnologia="BESS", estado=estado, mw_alm=mw_alm, mwh=mwh,
                    retirado=retirado, posible_renombre_de=renombre)


def dato(id_, estado="confirmado", revisar_desde="", interno=False, campo="bateria") -> Dato:
    return Dato(id_proyecto=id_, campo=campo, valor="BYD" if estado == "confirmado" else "",
                fuente_url="", tipo_fuente="interno" if interno else "oficial", fecha="",
                estado=estado, revisar_desde=revisar_desde, cita="", fecha_fuente="",
                interno=interno)


def cmp(**kw) -> dict:
    return {**SIN_CAMBIOS, **kw}


def motivos(items) -> dict[str, str]:
    return {i["id"]: i["motivo"] for i in items}


def test_grande_sin_proveedor_entra():
    regs = [reg("P0001", mwh=100), reg("P0002", mwh=99.9), reg("P0003", mwh=500, retirado=True)]
    items = generar_pendientes(regs, [], SIN_CAMBIOS, HOY)
    assert items == [{"id": "P0001", "nombre": "Proyecto P0001", "titular": "Titular",
                      "mwh": 100, "region": "Atacama", "motivo": "sin_proveedor_grande"}]


def test_umbral_configurable_y_mwh_cero_o_none_nunca_grande():
    regs = [reg("P0001", mwh=50), reg("P0002", mwh=0, mw_alm=10), reg("P0003", mwh=None,
                                                                       mw_alm=10)]
    assert motivos(generar_pendientes(regs, [], SIN_CAMBIOS, HOY, umbral_mwh=50)) == {
        "P0001": "sin_proveedor_grande"}
    # aun con umbral 0, mwh 0 o None no cuentan como grandes
    assert motivos(generar_pendientes(regs, [], SIN_CAMBIOS, HOY, umbral_mwh=0)) == {
        "P0001": "sin_proveedor_grande"}


def test_confirmado_publico_no_se_reinvestiga():
    regs = [reg("P0001", mwh=300), reg("P0002", mwh=300)]
    items = generar_pendientes(regs, [dato("P0001")], cmp(nuevos=["P0001"]), HOY)
    assert motivos(items) == {"P0002": "sin_proveedor_grande"}


def test_un_dato_interno_nunca_cubre_un_proyecto_aunque_llegue_a_la_funcion():
    """R45: `pendientes.json` es público; lo que BYD lista internamente no decide qué se
    investiga (si no, qué proyectos desaparecen delataría la lista interna)."""
    regs = [reg("P0001", mwh=300), reg("P0002", mwh=300), reg("P0003", mwh=300)]
    datos = [dato("P0001"), dato("P0002", interno=True),
             dato("P0003", "sin_dato", revisar_desde="2026-12-01", interno=True)]
    items = generar_pendientes(regs, datos, cmp(nuevos=["P0001", "P0002"]), HOY)
    assert motivos(items) == {"P0002": "nuevo", "P0003": "sin_proveedor_grande"}
    assert generar_pendientes(regs, [dato("P0001")], cmp(nuevos=["P0001", "P0002"]), HOY) \
        == generar_pendientes(regs, [dato("P0001"), dato("P0002", interno=True)],
                              cmp(nuevos=["P0001", "P0002"]), HOY)


def test_confirmado_de_epc_no_cubre_la_pregunta_de_bateria():
    regs = [reg("P0001", mwh=300)]
    items = generar_pendientes(regs, [dato("P0001", campo="epc")], SIN_CAMBIOS, HOY)
    assert motivos(items) == {"P0001": "sin_proveedor_grande"}


def test_sin_dato_vigente_no_entra_y_vencido_si():
    regs = [reg("P0001", mwh=300), reg("P0002", mwh=300), reg("P0003", mwh=10),
            reg("P0004", mwh=300)]
    datos = [dato("P0001", "sin_dato", revisar_desde="2026-12-01"),  # vigente
             dato("P0002", "sin_dato", revisar_desde="2026-11-30"),  # vence hoy
             dato("P0003", "sin_dato", revisar_desde="2026-01-01"),  # vencido y chico
             dato("P0004", "sin_dato", revisar_desde="2026-01-01"),
             dato("P0004", "sin_dato", revisar_desde="2027-02-01")]  # re-revisado: vigente
    items = generar_pendientes(regs, datos, SIN_CAMBIOS, HOY)
    assert motivos(items) == {"P0002": "sin_dato_vencido", "P0003": "sin_dato_vencido"}


def test_sin_dato_con_revisar_desde_vacio_es_vencido_y_entra():
    regs = [reg("P0001", mwh=10), reg("P0002", mwh=300), reg("P0003", mwh=300)]
    datos = [dato("P0001", "sin_dato", revisar_desde=""),
             dato("P0002", "sin_dato", revisar_desde=""),
             dato("P0003", "sin_dato", revisar_desde="2026-12-01")]  # vigente: sigue oculto
    c = cmp(cambios_estado=[{"id": "P0002", "de": "A", "a": "B"}])
    assert motivos(generar_pendientes(regs, datos, c, HOY)) == {
        "P0001": "sin_dato_vencido", "P0002": "cambio_estado"}


def test_confirmado_gana_a_sin_dato_vencido():
    regs = [reg("P0001", mwh=300)]
    datos = [dato("P0001", "sin_dato", revisar_desde="2026-01-01"), dato("P0001")]
    assert generar_pendientes(regs, datos, SIN_CAMBIOS, HOY) == []


def test_orden_por_mwh_desc_y_solo_campos_minimos():
    regs = [reg("P0003", mwh=200), reg("P0001", mwh=200), reg("P0004", mwh=900),
            reg("P0002", mwh=None, mw_alm=5)]
    items = generar_pendientes(regs, [], cmp(nuevos=["P0002"]), HOY)
    assert [i["id"] for i in items] == ["P0004", "P0001", "P0003", "P0002"]
    for item in items:
        assert set(item) == {"id", "nombre", "titular", "mwh", "region", "motivo"}
    assert items[-1]["mwh"] is None


def test_un_id_un_motivo_con_prioridad():
    regs = [reg("P0001", mwh=300), reg("P0002", mwh=300), reg("P0003", mwh=300)]
    datos = [dato("P0002", "sin_dato", revisar_desde="2026-01-01"),
             dato("P0003", "sin_dato", revisar_desde="2026-01-01")]
    c = cmp(nuevos=["P0001"],
            cambios_estado=[{"id": "P0001", "de": "A", "a": "B"},
                            {"id": "P0002", "de": "A", "a": "B"}])
    items = generar_pendientes(regs, datos, c, HOY)
    assert len(items) == 3
    assert motivos(items) == {"P0001": "nuevo", "P0002": "cambio_estado",
                              "P0003": "sin_dato_vencido"}


def test_nuevo_y_cambio_estado_aunque_sean_chicos():
    regs = [reg("P0001", mwh=5), reg("P0002", mw_alm=3)]
    c = cmp(nuevos=["P0001"], cambios_estado=[{"id": "P0002", "de": "A", "a": "B"}])
    assert motivos(generar_pendientes(regs, [], c, HOY)) == {
        "P0001": "nuevo", "P0002": "cambio_estado"}


def test_sin_almacenamiento_nunca_entra():
    regs = [reg("P0001", mwh=None, mw_alm=None), reg("P0002", mwh=0, mw_alm=0)]
    datos = [dato("P0001", "sin_dato", revisar_desde="2026-01-01")]
    c = cmp(nuevos=["P0001", "P0002"], cambios_estado=[{"id": "P0002", "de": "A", "a": "B"}])
    assert generar_pendientes(regs, datos, c, HOY) == []


def test_retirados_nunca_entran():
    regs = [reg("P0001", mwh=300, retirado=True)]
    datos = [dato("P0001", "sin_dato", revisar_desde="2026-01-01")]
    c = cmp(nuevos=["P0001"], cambios_estado=[{"id": "P0001", "de": "A", "a": "B"}],
            retirados=["P0001"])
    assert generar_pendientes(regs, datos, c, HOY) == []


def test_posible_renombre_pendiente_no_se_reinvestiga():
    regs = [reg("P0001", mwh=300, retirado=True),
            reg("P0002", mwh=300, renombre="P0001"),  # el retirado sigue retirado
            reg("P0003", mwh=300, renombre="P0009"),  # referencia que ya no está retirada
            reg("P0009", mwh=10)]
    datos = [dato("P0002", "sin_dato", revisar_desde="2026-01-01")]
    c = cmp(nuevos=["P0002", "P0003"], cambios_estado=[{"id": "P0002", "de": "A", "a": "B"}],
            posibles_renombres=[{"retirado": "P0001", "nuevo": "P0002"}])
    assert motivos(generar_pendientes(regs, datos, c, HOY)) == {
        "P0003": "nuevo"}


def test_renombre_se_lee_de_regs_no_de_cmp():
    regs = [reg("P0001", mwh=300, retirado=True), reg("P0002", mwh=300, renombre="P0001")]
    c = cmp(posibles_renombres=[])  # cmp no menciona el renombre: regs manda
    assert generar_pendientes(regs, [], c, HOY) == []


def test_ids_de_cmp_o_datos_desconocidos_se_ignoran():
    regs = [reg("P0001", mwh=300)]
    datos = [dato("P0099", "sin_dato", revisar_desde="2026-01-01")]
    c = cmp(nuevos=["P0098"], cambios_estado=[{"id": "P0097", "de": "A", "a": "B"}])
    assert motivos(generar_pendientes(regs, datos, c, HOY)) == {"P0001": "sin_proveedor_grande"}


def test_csv_sin_cambios_sin_pendientes_nuevos():
    regs = [reg("P0001", mwh=40), reg("P0002", mwh=60, mw_alm=20), reg("P0003", mwh=None)]
    assert generar_pendientes(regs, [], SIN_CAMBIOS, HOY) == []
    # con un grande sin proveedor, el único motivo posible es sin_proveedor_grande
    items = generar_pendientes(regs + [reg("P0004", mwh=250)], [], SIN_CAMBIOS, HOY)
    assert motivos(items) == {"P0004": "sin_proveedor_grande"}


# --- orden: etapa, luego MWh descendente, luego id ---------------------------------------------

ESTADOS = ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"]


def test_orden_por_etapa_luego_mwh_luego_id():
    regs = [reg("P0001", mwh=900, estado="En Calificación"),
            reg("P0002", mwh=800, estado="Aprobado"),
            reg("P0003", mwh=150, estado="En Operación"),
            reg("P0004", mwh=300, estado="En Construcción"),
            reg("P0005", mwh=200, estado="En Operación"),
            reg("P0006", mwh=200, estado="En Operación"),
            reg("P0007", mwh=120, estado="En Pruebas")]
    items = generar_pendientes(regs, [], SIN_CAMBIOS, HOY, orden_estados=ESTADOS)
    assert [i["id"] for i in items] == ["P0005", "P0006", "P0003", "P0007", "P0004", "P0002",
                                        "P0001"]


def test_sin_orden_de_estados_es_mwh_descendente_y_id_como_antes():
    regs = [reg("P0001", mwh=900, estado="En Calificación"),
            reg("P0002", mwh=150, estado="En Operación"),
            reg("P0003", mwh=900, estado="Aprobado")]
    esperado = ["P0001", "P0003", "P0002"]
    assert [i["id"] for i in generar_pendientes(regs, [], SIN_CAMBIOS, HOY)] == esperado
    assert [i["id"] for i in generar_pendientes(regs, [], SIN_CAMBIOS, HOY,
                                                orden_estados=())] == esperado


def test_estado_desconocido_va_despues_de_todos_los_listados():
    regs = [reg("P0001", mwh=900, estado="Otro estado"),
            reg("P0002", mwh=100, estado="En Calificación"),
            reg("P0003", mwh=500, estado="")]
    items = generar_pendientes(regs, [], SIN_CAMBIOS, HOY, orden_estados=ESTADOS)
    assert [i["id"] for i in items] == ["P0002", "P0001", "P0003"]


def test_los_items_conservan_exactamente_seis_claves_con_orden_de_estados():
    items = generar_pendientes([reg("P0001", mwh=100)], [], SIN_CAMBIOS, HOY,
                               orden_estados=ESTADOS)
    assert set(items[0]) == {"id", "nombre", "titular", "mwh", "region", "motivo"}
