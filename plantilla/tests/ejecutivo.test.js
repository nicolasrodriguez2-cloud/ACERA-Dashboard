"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const E = require("../ejecutivo.js");
const { proyectosE } = require("./fixtures_ejecutivo.js");

const TODOS = ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"];

test("oportunidades con todos los estados", () => {
  const o = E.oportunidades(proyectosE, TODOS);
  assert.equal(o.vacio, false);
  assert.deepEqual(o.grupos.map((g) => [g.grupo, g.mwh, g.proyectos]),
    [["Enel", 300, 1], ["Colbún", 200, 1], ["Zeta SpA", 50, 1]]);
  assert.equal(o.mwhTotal, 550);
  assert.equal(o.proyectosTotal, 3);
  assert.equal(o.notaEtapas, true);
});

test("oportunidades solo En Construcción", () => {
  const o = E.oportunidades(proyectosE, ["En Construcción", "En Operación"]);
  assert.deepEqual(o.grupos.map((g) => [g.grupo, g.mwh]), [["Enel", 300]]);
  assert.equal(o.notaEtapas, false);
});

test("oportunidades sin cartera en los estados elegidos", () => {
  for (const sel of [["En Operación"], []]) {
    const o = E.oportunidades(proyectosE, sel);
    assert.equal(o.vacio, true);
    assert.deepEqual(o.grupos, []);
    assert.equal(o.mwhTotal, 0);
  }
});

test("panorama devuelve los cinco estados en orden", () => {
  const p = E.panorama(proyectosE);
  assert.deepEqual(p.map((x) => x.estado), E.ESTADOS);
  const por = Object.fromEntries(p.map((x) => [x.estado, x]));
  assert.equal(por["En Construcción"].n, 2);
  assert.equal(por["En Construcción"].mwh, 400);
  assert.equal(por["En Construcción"].mw, 15);
  assert.equal(por["En Calificación"].mwh, 50);
  assert.equal(por["En Pruebas"].n, 0);
  assert.equal(por["En Pruebas"].mwh, 0);
});

// --- Task 2: cuota y generadoras clave --------------------------------------------------------
const M = require("../metricas.js");
const { proyectos, estadosPorDefecto } = require("./fixtures.js");
const defecto = () => M.filtrar(proyectos, { estados: estadosPorDefecto });
const cerca = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test("cuota: BYD usa mwh_byd como el Panel BYD y queda primero", () => {
  const c = E.cuota(defecto());
  assert.deepEqual(c.filas.map((f) => [f.valor, f.mwh, f.puesto]), [["BYD", 300, 1], ["LG", 110, 2], ["Sungrow", 80, 3]]);
  cerca(c.filas[0].pct, 300 / 790);
  assert.equal(c.filas[0].esBYD, true);
  assert.equal(c.byd.mwh, 300);
  assert.equal(c.byd.puesto, 1);
  assert.equal(c.byd.empatadoCon, null);
  cerca(c.cobertura.pctMwh, 0.79);
});

test("cuota: empate marca empate y nombra al otro proveedor", () => {
  const prov = (v) => ({ valor: v, tipo: "empresa", estado: "confirmado", mwh_byd: null });
  const sel = [
    { id: 1, estado: "En Operación", mw: 1, mw_alm: 1, mwh: 100, bateria: prov("BYD") },
    { id: 2, estado: "En Operación", mw: 1, mw_alm: 1, mwh: 100, bateria: prov("Sungrow") },
  ];
  const c = E.cuota(sel);
  assert.deepEqual(c.filas.map((f) => [f.valor, f.puesto, f.empate]), [["BYD", 1, true], ["Sungrow", 1, true]]);
  assert.equal(c.byd.empatadoCon, "Sungrow");
});

test("cuota: sin BYD y proveedores aproximados", () => {
  const sel = [{ id: 1, estado: "En Operación", mw: 1, mw_alm: 1, mwh: 50,
    bateria: { valor: "Sungrow", tipo: "candidato", estado: "confirmado", mwh_byd: null } }];
  const c = E.cuota(sel);
  assert.equal(c.byd.puesto, null);
  assert.equal(c.byd.pct, null);
  assert.equal(c.filas[0].aproximado, true);
  assert.deepEqual(E.cuota([]).filas, []);
});

test("generadorasClave: sin MW de generación devuelve []", () => {
  const sel = [{ id: 1, tecnologia: "BESS", mw: null, mwh: 10, grupo: "A", titular: "A SpA" }];
  assert.deepEqual(E.generadorasClave(sel, (t) => t === "BESS"), []);
});

test("generadorasClave: top 5 por MW, empate por nombre, tecnologías y MWh propio", () => {
  const mk = (grupo, mw, tec = "Solar", mwh = 0) => ({ id: grupo + mw + tec, tecnologia: tec, mw, mwh, grupo, titular: grupo + " SpA" });
  const sel = [mk("F", 10), mk("E", 20), mk("D", 20), mk("C", 30, "Eólica"), mk("C", 5, "Solar", 40), mk("B", 50), mk("A", 60),
    mk("G", 100, "BESS", 999)];
  const r = E.generadorasClave(sel, (t) => t === "BESS");
  assert.deepEqual(r.map((g) => [g.grupo, g.mw]), [["A", 60], ["B", 50], ["C", 35], ["D", 20], ["E", 20]]);
  assert.deepEqual(r[2].tecnologias, [{ tecnologia: "Eólica", mw: 30 }, { tecnologia: "Solar", mw: 5 }]);
  assert.equal(r[2].mwhPropio, 40);
});
