"use strict";
// Fixture del Resumen, calculado a mano. Solo los campos que usa Ejecutivo.
const prov = (valor, tipo, estado = "confirmado") => ({ valor, url: "", tipo, interno: false, estado, mwh_byd: null });
const sin = () => ({ valor: "", url: "", tipo: "empresa", interno: false, estado: "sin_dato", mwh_byd: null });

const proyectosE = [
  { id: 101, nombre: "E1", estado: "En Construcción", tecnologia: "BESS", mw: 10, mw_alm: 75, mwh: 300, grupo: "Enel", titular: "Enel SpA", bateria: sin() },
  { id: 102, nombre: "E2", estado: "En Construcción", tecnologia: "BESS", mw: 5, mw_alm: 25, mwh: 100, grupo: "Enel", titular: "Enel Sur", bateria: prov("Sungrow", "candidato") },
  { id: 103, nombre: "E3", estado: "Aprobado", tecnologia: "BESS", mw: 0, mw_alm: 50, mwh: 200, grupo: "Colbún", titular: "Colbún SA", bateria: sin() },
  { id: 104, nombre: "E4", estado: "En Calificación", tecnologia: "BESS", mw: 0, mw_alm: 12, mwh: 50, grupo: null, titular: "Zeta SpA", bateria: null },
  { id: 105, nombre: "E5", estado: "Aprobado", tecnologia: "BESS", mw: 0, mw_alm: 20, mwh: null, grupo: "Colbún", titular: "Colbún SA", bateria: sin() },
  { id: 106, nombre: "E6", estado: "En Operación", tecnologia: "BESS", mw: 20, mw_alm: 125, mwh: 500, grupo: "Enel", titular: "Enel SpA", bateria: prov("BYD", "oficial") },
];

module.exports = { proyectosE };
