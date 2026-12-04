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
