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

// --- Task 3: titular --------------------------------------------------------------------------
test("titular con la fixture y los estados por defecto", () => {
  const t = E.titular(proyectos, estadosPorDefecto);
  assert.deepEqual(t, [
    "En Operación hay 390 MW de generación y 520 MWh de almacenamiento.",
    "En Construcción hay 320 MWh de almacenamiento en 1 proyecto.",
    "BYD es el proveedor n.º 1 con 38,0 % de los MWh identificados.",
    "El proveedor está identificado en 79,0 % de los MWh de los estados elegidos.",
  ]);
});

const op = (id, mwh, bateria) => ({ id, estado: "En Operación", tecnologia: "BESS", mw: 0, mw_alm: mwh / 4, mwh, grupo: null, titular: "T", bateria });
const pv = (valor, extra = {}) => ({ valor, tipo: "empresa", estado: "confirmado", mwh_byd: null, ...extra });

test("titular: cobertura bajo 50 % no afirma el puesto de BYD", () => {
  const t = E.titular([op(1, 40, pv("BYD")), op(2, 60, null)], ["En Operación"]);
  assert.ok(t.includes("Cobertura insuficiente para comparar proveedores (40,0 % de los MWh con proveedor identificado)."));
  assert.ok(!t.some((f) => f.includes("n.º")));
  assert.ok(!t.some((f) => f.startsWith("El proveedor está identificado")));
});

test("titular: empate usa «empatado con»", () => {
  const t = E.titular([op(1, 100, pv("BYD")), op(2, 100, pv("Sungrow"))], ["En Operación"]);
  assert.ok(t.includes("BYD es el proveedor n.º 1, empatado con Sungrow, con 50,0 % de los MWh identificados."));
});

test("titular: BYD ausente con cobertura suficiente", () => {
  const t = E.titular([op(1, 100, pv("Sungrow"))], ["En Operación"]);
  assert.ok(t.includes("BYD no figura entre los proveedores identificados."));
});

test("titular: sin estados o sin datos devuelve []", () => {
  assert.deepEqual(E.titular(proyectos, []), []);
  assert.deepEqual(E.titular([], ["En Operación"]), []);
});

// --- pasada final de revisión ----------------------------------------------------------------
test("filtrar: la búsqueda encuentra por grupo aunque el titular no lo nombre", () => {
  const ps = [{ id: "G1", nombre: "Planta X", titular: "Sociedad Uno SpA", grupo: "Marca Grande", estado: "Aprobado", mwh: 10 }];
  assert.equal(M.filtrar(ps, { estados: ["Aprobado"], busqueda: "marca grande" }).length, 1);
});

test("oportunidades: la nota de etapas solo sale si Aprobado/En Calificación no tienen ningún proveedor identificado", () => {
  const sin = { id: "A", nombre: "A", titular: "T", estado: "Aprobado", mwh: 10, bateria: null };
  const con = { id: "B", nombre: "B", titular: "T", estado: "Aprobado", mwh: 20,
    bateria: { valor: "BYD", tipo: "prensa", estado: "confirmado" } };
  assert.equal(E.oportunidades([sin], ["Aprobado"]).notaEtapas, true);
  assert.equal(E.oportunidades([sin, con], ["Aprobado"]).notaEtapas, false);
});

test("titular: con cobertura 0 y MWh dice cobertura insuficiente", () => {
  const ps = [{ id: "A", nombre: "A", titular: "T", estado: "Aprobado", mwh: 100, mw: 10, tecnologia: "BESS", bateria: null }];
  assert.ok(E.titular(ps, ["Aprobado"]).some((f) => /Cobertura insuficiente/.test(f)));
});
