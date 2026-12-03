"use strict";
// Fixture mínimo, calculado a mano. Misma forma que `datos.proyectos` (render.construir_datos).
//
// id  estado           tecn.   mw   mw_alm  mwh   bateria                    epc
//  1  En Operación     Solar   100   50     200   BYD confirmado (oficial)   Acciona (empresa)
//  2  En Pruebas       BESS    null  100    400   "BYD " (empresa, mwh_byd 100)  Sungrow (inferencia)
//  3  En Operación     BESS    50    20     null  BYD confirmado (oficial)   Acciona (empresa)
//  4  En Operación     BESS    null  60     120   sin_dato (mwh_byd 120 viejo)  null
//  5  En Construcción  BESS    30    80     320   "byd" interno              Sungrow (prensa)
//  6  En Operación     Eólica  200   null   null  null                       Acciona (empresa)
//  7  En Pruebas       BESS    10    40     80    Sungrow (prensa)           null
//  8  En Operación     Solar   null  30     90    "BYD" inferencia           inferencia "Acciona"
//  9  En Operación     BESS    40    55     110   LG interno                 sin_dato
//
// Selección por defecto (En Operación + En Pruebas) = ids 1,2,3,4,6,7,8,9:
//   tarjetas: proyectos 8, mwGeneracion 100+50+200+10+40 = 400,
//             mwAlm 50+100+20+60+40+30+55 = 355, mwhAlm 200+400+120+80+90+110 = 1000
//   con MWh (denominador): 1,2,4,7,8,9 -> 1000 ; sinMwh: id 3 (MW sin MWh) ; id 6 sin almacenamiento
//   cobertura bateria: identificados (confirmado, no inferencia) con MWh: 1,2,7,9 -> 200+400+80+110 = 790
//        pctMwh 0.79 ; proyectosConDato 5 (1,2,3,7,9) de 7 con almacenamiento (1,2,3,4,7,8,9)
//   cobertura epc: identificado con MWh sólo el 1 -> 200 ; pctMwh 0.2 ; proyectosConDato 2 (1,3) de 7
//   porProveedor bateria: BYD 600 MWh / 150 MW / 2 proyectos ; LG 110 / 55 / 1 ; Sungrow 80 / 40 / 1
//   pesoBYD: BYD = ids 1 (200), 2 (mwh_byd 100), 3 (sin MWh -> 0); 4 es sin_dato (mwh_byd ignorado) y 8 inferencia
//        mwhBYD 300 ; proyectosBYD 3 ; pctSobreTotal 300/1000 = 0.3 ; pctSobreIdentificado 300/790
const prov = (valor, tipo, extra = {}) => ({
  valor, url: tipo === "interno" ? "" : "https://ejemplo.cl/" + valor.trim().toLowerCase(),
  tipo, interno: tipo === "interno", estado: "confirmado", mwh_byd: null, ...extra,
});
const sinDato = (extra = {}) => ({
  valor: "", url: "", tipo: "empresa", interno: false, estado: "sin_dato", mwh_byd: null, ...extra,
});

const proyectos = [
  { id: 1, nombre: "Alfa Solar", estado: "En Operación", tecnologia: "Solar", mw: 100, mw_alm: 50, mwh: 200,
    titular: "Alfa SpA", region: "Antofagasta",
    bateria: prov("BYD", "oficial"), epc: prov("Acciona", "empresa"), bop: null },
  { id: 2, nombre: "Beta Storage", estado: "En Pruebas", tecnologia: "BESS", mw: null, mw_alm: 100, mwh: 400,
    titular: "Beta Energía", region: "Atacama",
    bateria: prov("BYD ", "empresa", { mwh_byd: 100 }), epc: prov("Sungrow", "inferencia"), bop: null },
  { id: 3, nombre: "Gamma BESS", estado: "En Operación", tecnologia: "BESS", mw: 50, mw_alm: 20, mwh: null,
    titular: "Gamma SA", region: "Región Metropolitana",
    bateria: prov("BYD", "oficial"), epc: prov("Acciona", "empresa"), bop: null },
  { id: 4, nombre: "Delta BESS", estado: "En Operación", tecnologia: "BESS", mw: null, mw_alm: 60, mwh: 120,
    titular: "Delta SpA", region: "Coquimbo",
    bateria: sinDato({ mwh_byd: 120 }), epc: null, bop: null },
  { id: 5, nombre: "Épsilon BESS", estado: "En Construcción", tecnologia: "BESS", mw: 30, mw_alm: 80, mwh: 320,
    titular: "Épsilon SpA", region: "Antofagasta",
    bateria: prov("byd", "interno"), epc: prov("Sungrow", "prensa"), bop: null },
  { id: 6, nombre: "Zeta Eólico", estado: "En Operación", tecnologia: "Eólica", mw: 200, mw_alm: null, mwh: null,
    titular: "Zeta Eólica", region: "Biobío",
    bateria: null, epc: prov("Acciona", "empresa"), bop: null },
  { id: 7, nombre: "Eta BESS", estado: "En Pruebas", tecnologia: "BESS", mw: 10, mw_alm: 40, mwh: 80,
    titular: "Eta SpA", region: "Atacama",
    bateria: prov("Sungrow", "prensa"), epc: null, bop: sinDato() },
  { id: 8, nombre: "Theta Solar", estado: "En Operación", tecnologia: "Solar", mw: null, mw_alm: 30, mwh: 90,
    titular: "Ñuble Energía SpA", region: "Ñuble",
    bateria: prov("BYD", "inferencia"), epc: prov("Acciona", "inferencia"), bop: null },
  { id: 9, nombre: "Iota BESS", estado: "En Operación", tecnologia: "BESS", mw: 40, mw_alm: 55, mwh: 110,
    titular: "Iota SpA", region: "Valparaíso",
    bateria: prov("LG", "interno"), epc: sinDato(), bop: null },
];

const estadosPorDefecto = ["En Operación", "En Pruebas"];

module.exports = { proyectos, estadosPorDefecto };
