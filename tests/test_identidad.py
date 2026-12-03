from dataclasses import replace
from pathlib import Path

from acera.identidad import (Registro, asignar_ids, emparejar, escribir_estado,
                             leer_estado)
from acera.lectura import Fila, leer_csv
from acera.normalizar import Alias, normalizar

RAIZ = Path(__file__).resolve().parent.parent
FIX = RAIZ / "tests" / "fixtures"
CSV_REAL = RAIZ / "entrada" / "Mapa de Proyectos ACERA.csv"
ALIAS = Alias({})


def fila(n, nombre, titular="Titular T", region="Atacama", tecnologia="BESS",
         url="", estado="Aprobado", mw_alm=None, mwh=None) -> Fila:
    return Fila(fila=n, nombre=nombre, estado=estado, titular=titular,
                fecha_estado="01/01/2025", tecnologia=tecnologia, segmento="Utility Scale",
                sistema="SEN", region=region, clasificacion="Almacenamiento", url_seia=url,
                incluye_almacenamiento=False, mw=None, mw_alm=mw_alm, mwh=mwh)


def prev(filas):
    return asignar_ids(filas, [], ALIAS)[0]


def test_url_duplicada_no_fusiona():
    # misma Url SEIA en dos filas del mes actual: no es clave, cada una recibe su id
    previos = prev([fila(2, "Proyecto P", url="u1"), fila(3, "Proyecto Q", url="u2")])
    actuales = [fila(2, "Proyecto Q", url="u1"), fila(3, "Proyecto P", url="u1")]
    em = emparejar(actuales, previos, ALIAS)
    ids = {p.nombre: p.id for p in previos}
    assert em.pares == {2: ids["Proyecto Q"], 3: ids["Proyecto P"]}
    # misma Url SEIA en dos registros del mes previo: tampoco es clave
    previos2 = prev([fila(2, "Proyecto P", url="u1"), fila(3, "Proyecto Q", url="u1")])
    assert [r.clave_url for r in previos2] == ["", ""]
    em2 = emparejar([fila(2, "Proyecto Z", url="u1")], previos2, ALIAS)
    assert em2.pares == {} and em2.nuevos == [2]


def test_url_unica_en_ambos_meses_une_aunque_cambie_el_nombre():
    previos = prev([fila(2, "Solar Beta", url="u2")])
    em = emparejar([fila(5, "Solar Beta Ampliación", url="u2")], previos, ALIAS)
    assert em.pares == {5: previos[0].id}
    assert em.nuevos == [] and em.retirados == []


def test_nombre_titular_repetido_ids_distintos():
    filas = [fila(2, "BESS Repetido", "Titular Rep", mw_alm=10, mwh=40),
             fila(3, "BESS Repetido", "Titular Rep", mw_alm=20, mwh=80)]
    regs, ids = asignar_ids(filas, [], ALIAS)
    assert ids[2] != ids[3]
    # el orden de las filas cambia y cada una conserva su id (se distinguen por MW/MWh)
    invertidas = [fila(2, "BESS Repetido", "Titular Rep", mw_alm=20, mwh=80),
                  fila(3, "BESS Repetido", "Titular Rep", mw_alm=10, mwh=40)]
    _, ids2 = asignar_ids(invertidas, regs, ALIAS)
    assert ids2 == {2: ids[3], 3: ids[2]}


def test_un_id_previo_se_usa_una_sola_vez():
    previos = prev([fila(2, "Proyecto P", "Titular T")])
    actuales = [fila(2, "Proyecto P", "Titular T"), fila(3, "Proyecto P", "Titular T")]
    em = emparejar(actuales, previos, ALIAS)
    assert len(em.pares) == 1
    assert len(set(em.pares.values())) == 1
    assert len(em.nuevos) == 1
    _, ids = asignar_ids(actuales, previos, ALIAS)
    assert len(set(ids.values())) == 2


def test_paso_3_nombre_region_tecnologia_con_titular_cambiado():
    previos = prev([fila(2, "BESS Eta", "Titular Eta SpA")])
    em = emparejar([fila(2, "BESS Eta", "Titular Nuevo SpA")], previos, ALIAS)
    assert em.pares == {2: previos[0].id}
    # otra región: es otro proyecto
    em2 = emparejar([fila(2, "BESS Eta", "Titular Nuevo SpA", region="Coquimbo")],
                    previos, ALIAS)
    assert em2.pares == {} and em2.nuevos == [2] and em2.retirados == [previos[0].id]


def test_ids_estables_entre_corridas():
    filas = leer_csv(FIX / "mes_a.csv")
    regs1, ids1 = asignar_ids(filas, [], ALIAS)
    regs2, ids2 = asignar_ids(filas, regs1, ALIAS)
    assert ids2 == ids1
    assert regs2 == regs1
    assert emparejar(filas, regs1, ALIAS).nuevos == []
    assert len(set(ids1.values())) == len(filas)


def test_ids_nuevos_max_mas_uno_en_orden_estable():
    previos = [Registro("P0007", "", "Viejo", "T", "viejo", "t", "Atacama", "BESS",
                        "Aprobado", None, None, False)]
    actuales = [fila(2, "Zeta"), fila(3, "Alfa", "B"), fila(4, "Alfa", "A"),
                fila(5, "Viejo", "T")]
    _, ids = asignar_ids(actuales, previos, ALIAS)
    assert ids == {5: "P0007", 4: "P0008", 3: "P0009", 2: "P0010"}
    # el orden de las filas no cambia los ids nuevos
    reordenadas = [fila(10, "Alfa", "A"), fila(11, "Viejo", "T"),
                   fila(12, "Zeta"), fila(13, "Alfa", "B")]
    _, ids2 = asignar_ids(reordenadas, previos, ALIAS)
    assert ids2 == {10: "P0008", 11: "P0007", 12: "P0010", 13: "P0009"}


def test_primer_mes_ids_desde_p0001():
    _, ids = asignar_ids([fila(2, "B"), fila(3, "A")], [], ALIAS)
    assert ids == {3: "P0001", 2: "P0002"}


def test_fila_nueva_y_retirado_se_conserva():
    a = leer_csv(FIX / "mes_a.csv")
    b = leer_csv(FIX / "mes_b.csv")
    regs_a, ids_a = asignar_ids(a, [], ALIAS)
    em = emparejar(b, regs_a, ALIAS)
    assert sorted(em.nuevos) == [8, 13]  # Solar X II y Nuevo Eólico Austral
    regs_b, ids_b = asignar_ids(b, regs_a, ALIAS)
    nombre_a = {r.id: r.nombre for r in regs_a}
    assert sorted(nombre_a[i] for i in em.retirados) == ["Hidro Epsilon", "Solar X"]
    por_id = {r.id: r for r in regs_b}
    assert len(regs_b) == len(regs_a) + 2
    for i in em.retirados:
        assert por_id[i].retirado is True
    assert [r.retirado for r in regs_b].count(False) == len(b)
    assert set(ids_b.values()).isdisjoint(em.retirados)
    assert len(set(ids_b.values())) == len(b)
    # un retirado que reaparece recupera su id
    _, ids_c = asignar_ids(a, regs_b, ALIAS)
    assert ids_c == ids_a


def test_posible_renombre():
    a = leer_csv(FIX / "mes_a.csv")
    b = leer_csv(FIX / "mes_b.csv")
    regs_a, _ = asignar_ids(a, [], ALIAS)
    em = emparejar(b, regs_a, ALIAS)
    id_solar_x = next(r.id for r in regs_a if r.nombre == "Solar X")
    assert em.posibles_renombres == [(id_solar_x, 8)]
    assert 8 in em.nuevos  # no se reinvestiga: queda como nuevo
    assert 8 not in em.pares


def test_sin_renombre_si_otra_region_o_nombre_distinto():
    previos = prev([fila(2, "Solar X", region="Valparaíso"),
                    fila(3, "Hidro Epsilon", region="Del Maule")])
    em = emparejar([fila(2, "Solar X II", region="Atacama"),
                    fila(3, "Parque Completamente Distinto", region="Del Maule")],
                   previos, ALIAS)
    assert em.posibles_renombres == []


def test_estado_roundtrip(tmp_path):
    regs = [
        Registro("P0001", "https://x/1", "Solar Ñandú", "Titular, S.A.", "solar nandu",
                 "titular", "Atacama", "BESS", "Aprobado", 10.5, None, False),
        Registro("P0002", "", "Otro", "T", "otro", "t", "Maule", "Eólica", "En Operación",
                 None, 40.0, True),
    ]
    carpeta = tmp_path / "estado"
    escribir_estado(carpeta, regs)
    assert leer_estado(carpeta) == regs


def test_leer_estado_primer_mes(tmp_path):
    assert leer_estado(tmp_path / "no_existe") == []
    assert leer_estado(tmp_path) == []


def test_csv_real_ids_unicos_y_estables():
    filas = leer_csv(CSV_REAL)
    alias = Alias.cargar(RAIZ / "datos" / "alias.csv")
    regs, ids = asignar_ids(filas, [], alias)
    assert len(ids) == 1829
    assert len(set(ids.values())) == 1829
    regs2, ids2 = asignar_ids(filas, regs, alias)
    assert ids2 == ids
    assert regs2 == regs
    assert emparejar(filas, regs, alias).nuevos == []


def test_alias_nuevo_no_rompe_el_emparejamiento():
    # el registro se escribió sin alias; después se agrega un alias de proyecto y de titular
    previos = prev([fila(2, "Parque Uno", "Titular Uno")])
    alias = Alias({("proyecto", normalizar("Parque Uno")): "Parque Uno Solar",
                   ("titular", normalizar("Titular Uno")): "Uno Energía"})
    em = emparejar([fila(2, "Parque Uno", "Titular Uno")], previos, alias)
    assert em.pares == {2: previos[0].id}
    assert em.nuevos == [] and em.retirados == []
    regs, ids = asignar_ids([fila(2, "Parque Uno", "Titular Uno")], previos, alias)
    assert ids == {2: previos[0].id}
    assert [r.retirado for r in regs] == [False]


def test_gemelos_no_cambian_de_id_cuando_cambian_las_filas():
    # tres gemelos A, B, C; A desaparece y B cambia de MW/MWh: B conserva su id
    def gemelo(n, mw, mwh):
        return fila(n, "BESS Gemelo", "Titular G", mw_alm=mw, mwh=mwh)

    regs, ids = asignar_ids([gemelo(2, 10, 40), gemelo(3, 20, 80), gemelo(4, 30, 120)],
                            [], ALIAS)
    id_a, id_b, id_c = ids[2], ids[3], ids[4]
    em = emparejar([gemelo(3, 25, 100), gemelo(4, 30, 120)], regs, ALIAS)
    assert em.pares == {3: id_b, 4: id_c}
    assert em.retirados == [id_a]
    assert em.nuevos == []


def test_gemelos_desempate_por_id_y_luego_fila():
    regs, ids = asignar_ids([fila(2, "G", "T", mw_alm=10, mwh=40),
                             fila(3, "G", "T", mw_alm=10, mwh=40)], [], ALIAS)
    # ambos previos son iguales entre sí; la fila 7 toma el id menor, la 8 el siguiente
    em = emparejar([fila(7, "G", "T", mw_alm=11, mwh=40),
                    fila(8, "G", "T", mw_alm=11, mwh=40)], regs, ALIAS)
    assert em.pares == {7: ids[2], 8: ids[3]}


def _mes_renombre():
    previos = prev([fila(2, "Solar X", "Titular X", region="Valparaíso"),
                    fila(3, "Otro", "Titular O", region="Del Maule")])
    id_x = previos[0].id if previos[0].nombre == "Solar X" else previos[1].id
    mes2 = [fila(2, "Solar X II", "Titular X", region="Valparaíso"),
            fila(3, "Otro", "Titular O", region="Del Maule")]
    return previos, id_x, mes2


def test_posible_renombre_se_marca_en_el_registro_y_persiste():
    previos, id_x, mes2 = _mes_renombre()
    regs2, ids2 = asignar_ids(mes2, previos, ALIAS)
    por_id = {r.id: r for r in regs2}
    assert por_id[ids2[2]].posible_renombre_de == id_x
    assert por_id[ids2[3]].posible_renombre_de == ""
    assert por_id[id_x].retirado is True
    # mes siguiente con el mismo CSV: la marca sigue, aunque ya no haya "nuevos"
    regs3, ids3 = asignar_ids(mes2, regs2, ALIAS)
    assert ids3 == ids2
    assert {r.id: r.posible_renombre_de for r in regs3} == {
        r.id: r.posible_renombre_de for r in regs2}


def test_posible_renombre_se_limpia_si_el_id_se_revive():
    previos, id_x, mes2 = _mes_renombre()
    regs2, ids2 = asignar_ids(mes2, previos, ALIAS)
    mes3 = mes2 + [fila(4, "Solar X", "Titular X", region="Valparaíso")]
    regs3, ids3 = asignar_ids(mes3, regs2, ALIAS)
    assert ids3[4] == id_x
    assert all(r.posible_renombre_de == "" for r in regs3)


def test_posible_renombre_ignora_otra_region():
    previos = prev([fila(2, "Solar X", region="Valparaíso")])
    regs, ids = asignar_ids([fila(2, "Solar X II", region="Atacama")], previos, ALIAS)
    assert all(r.posible_renombre_de == "" for r in regs)


def test_posible_renombre_viaja_en_el_estado(tmp_path):
    previos, id_x, mes2 = _mes_renombre()
    regs2, _ = asignar_ids(mes2, previos, ALIAS)
    escribir_estado(tmp_path, regs2)
    assert leer_estado(tmp_path) == regs2
    assert any(r.posible_renombre_de == id_x for r in leer_estado(tmp_path))


def test_leer_estado_sin_columna_posible_renombre(tmp_path):
    (tmp_path / "proyectos.csv").write_text(
        "id,clave_url,nombre,titular,nombre_norm,titular_norm,region,tecnologia,estado,"
        "mw_alm,mwh,retirado\nP0001,,A,T,a,t,Atacama,BESS,Aprobado,,,0\n", encoding="utf-8")
    assert leer_estado(tmp_path)[0].posible_renombre_de == ""
