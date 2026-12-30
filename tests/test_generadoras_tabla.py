from acera.generadoras import cargar_generadoras, generadora_de, cargar_reglas


def _csv(tmp_path, estado="no_verificado"):
    p = tmp_path / "g.csv"
    p.write_text("titular,grupo,evidencia,estado,fuente_clase,fuente_url,cita,proyectos,mw,nota\n"
                 f"Pleiades S.A,Atlas,socio_acera,{estado},inferencia,https://x,Socio ACERA: Atlas,1,854,\n"
                 "Sin Dueño SpA,,socio_acera,no_verificado,inferencia,,,1,1,\n", encoding="utf-8")
    return p


def test_tabla_y_prioridad_del_nombre(tmp_path):
    tabla = cargar_generadoras(_csv(tmp_path))
    assert list(tabla) == ["pleiades s a"] or len(tabla) == 1  # la fila sin grupo se omite
    reglas = cargar_reglas("datos/grupos_titular.csv")
    assert generadora_de("Pleiades S.A.", reglas, tabla)["estado"] == "no_verificado"
    assert generadora_de("Colbún S.A.", reglas, tabla) == {"grupo": "Colbún", "estado": "verificado", "url": ""}
    assert generadora_de("Desconocida SpA", reglas, tabla) is None


def test_estado_invalido(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        cargar_generadoras(_csv(tmp_path, "quizas"))


def test_fuente_publica_gana_al_nombre_y_trae_operador(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("titular,grupo,evidencia,estado,fuente_clase,fuente_url,cita,proyectos,mw,nota,operador,operador_estado,operador_nota\n"
                 "GR Chañar SpA,ContourGlobal,fuente_publica,verificado,empresa,https://x,t,1,1,,Grenergy,no_verificado,\n", encoding="utf-8")
    g = generadora_de("GR Chañar SpA", cargar_reglas("datos/grupos_titular.csv"), cargar_generadoras(p))
    assert g["grupo"] == "ContourGlobal" and g["operador"] == "Grenergy"
