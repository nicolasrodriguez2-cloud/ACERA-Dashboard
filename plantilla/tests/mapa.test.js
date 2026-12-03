"use strict";
// Pruebas del mapa: posición determinista dentro del polígono de la región, radio y fallback.
//
// regiones_csv.json se genera con las regiones y los ids del CSV real (ver el volcado en el
// reporte de la tarea 10):
//   python3 -c "import sys,json; sys.path[:0]=['src','tests']; from render_fixture import datos_reales as d; \
//     p=d()['proyectos']; json.dump({'regiones':sorted({x['region'] for x in p}), \
//     'proyectos':[[x['id'],x['region']] for x in p]}, open('plantilla/tests/regiones_csv.json','w'), \
//     ensure_ascii=False, separators=(',',':'))"
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Mapa = require("../mapa.js");

const regiones = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "regiones.json"), "utf8"));
const csv = JSON.parse(fs.readFileSync(path.join(__dirname, "regiones_csv.json"), "utf8"));

// Punto en polígono par-impar, escrito aparte de la implementación bajo prueba.
function enPoligono(p, anillos) {
  let dentro = false;
  for (const a of anillos) {
    for (let i = 0, j = a.length - 1; i < a.length; j = i++) {
      const [xi, yi] = a[i], [xj, yj] = a[j];
      if ((yi > p.y) !== (yj > p.y) && p.x < ((xj - xi) * (p.y - yi)) / (yj - yi) + xi) dentro = !dentro;
    }
  }
  return dentro;
}
const enBbox = (p, [x0, y0, x1, y1]) => p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1;

test("las 16 regiones del CSV existen en regiones.json", () => {
  assert.equal(csv.regiones.length, 16);
  assert.deepEqual(Object.keys(regiones).sort(), [...csv.regiones].sort());
  for (const [id, region] of csv.proyectos) assert.ok(regiones[region], `${id}: región ${region}`);
});

test("posición determinista", () => {
  for (const [id, region] of csv.proyectos.slice(0, 200)) {
    assert.deepEqual(Mapa.posicion(id, region, regiones), Mapa.posicion(id, region, regiones));
  }
  const a = Mapa.posicion("P0001", "Atacama", regiones);
  const b = Mapa.posicion("P0002", "Atacama", regiones);
  assert.notDeepEqual(a, b); // ids distintos, puntos distintos
  assert.ok(Number.isFinite(a.x) && Number.isFinite(a.y));
});

test("posición fija para ids conocidos (no cambia entre ejecuciones ni navegadores)", () => {
  // Valores de referencia (P0001 comprobado con una implementación aparte en Python de FNV-1a +
  // mulberry32): si cambia el hash o el generador, los marcadores se moverían de sitio.
  const dorado = [
    ["P0001", "Atacama", 108.11789408510086, 249.94203106295316],
    ["P0594", "Maule", 76.59989540707319, 456.2421809230233],
    ["P1538", "Magallanes", 97.06655418544543, 929.3028707098216],
  ];
  for (const [id, region, x, y] of dorado) {
    const p = Mapa.posicion(id, region, regiones);
    assert.ok(Math.abs(p.x - x) < 1e-9 && Math.abs(p.y - y) < 1e-9, `${id}: ${p.x}, ${p.y}`);
  }
});

test("posición dentro del bbox y del polígono de la región (todos los proyectos reales)", () => {
  let fallback = 0;
  for (const [id, region] of csv.proyectos) {
    const p = Mapa.posicion(id, region, regiones);
    const r = regiones[region];
    assert.ok(enBbox(p, r.bbox), `${id} fuera del bbox de ${region}: ${p.x}, ${p.y}`);
    assert.ok(enPoligono(p, r.anillos), `${id} fuera del polígono de ${region}: ${p.x}, ${p.y}`);
    if (p.x === r.centro[0] && p.y === r.centro[1]) fallback++;
  }
  assert.ok(fallback / csv.proyectos.length < 0.01, `demasiados fallbacks: ${fallback}`);
});

test("cada una de las 16 regiones: 200 ids sintéticos caen dentro del polígono", () => {
  for (const region of Object.keys(regiones)) {
    const vistos = new Set();
    for (let i = 0; i < 200; i++) {
      const p = Mapa.posicion(`SINT-${i}`, region, regiones);
      assert.ok(enBbox(p, regiones[region].bbox), `${region} ${i} fuera del bbox`);
      assert.ok(enPoligono(p, regiones[region].anillos), `${region} ${i} fuera del polígono`);
      vistos.add(`${p.x},${p.y}`);
    }
    assert.ok(vistos.size > 190, `${region}: los puntos se repiten (${vistos.size} distintos)`);
  }
});

test("los puntos se reparten en la región, no se apilan", () => {
  const r = regiones.Antofagasta;
  const pts = Array.from({ length: 200 }, (_, i) => Mapa.posicion(`SINT-${i}`, "Antofagasta", regiones));
  const [x0, y0, x1, y1] = r.bbox;
  const cuadrantes = new Set(pts.map((p) => `${p.x < (x0 + x1) / 2}${p.y < (y0 + y1) / 2}`));
  assert.ok(cuadrantes.size >= 3);
});

test("región desconocida: sin posición", () => {
  assert.equal(Mapa.posicion("P1", "Narnia", regiones), null);
  assert.equal(Mapa.posicion("P1", "", regiones), null);
  assert.equal(Mapa.posicion("P1", "Atacama", null), null);
  assert.equal(Mapa.posicion("P1", "Atacama", {}), null);
});

test("fallback al centro cuando se agotan los intentos", () => {
  const c = regiones.Coquimbo.centro;
  assert.deepEqual(Mapa.posicion("P1", "Coquimbo", regiones, 0), { x: c[0], y: c[1] });
  // una astilla casi sin área dentro de un bbox enorme: 50 intentos no la aciertan
  const astilla = {
    X: {
      d: "", bbox: [0, 0, 1000, 1000], centro: [500, 500.0005],
      anillos: [[[0, 0], [1000, 1000], [1000, 1000.001]]],
    },
  };
  const p = Mapa.posicion("P1", "X", astilla);
  assert.deepEqual(p, { x: 500, y: 500.0005 });
  assert.deepEqual(Mapa.posicion("P2", "X", astilla), p); // el fallback también es estable
  // sin `centro`, el centro del bbox
  const sin = { X: { d: "", bbox: [10, 20, 30, 60], anillos: [[[0, 0], [1, 0], [0, 1]]] } };
  assert.deepEqual(Mapa.posicion("P1", "X", sin), { x: 20, y: 40 });
});

test("radio crece con MW y null usa el mínimo", () => {
  const min = Mapa.radio(null);
  assert.ok(min > 0);
  for (const raro of [undefined, 0, -5, NaN, Infinity, "12", {}]) {
    assert.equal(Mapa.radio(raro), min, String(raro));
  }
  assert.ok(Mapa.radio(1) >= min);
  let previo = min;
  for (const mw of [1, 5, 20, 50, 100, 200, 400, 800, 4000]) {
    const r = Mapa.radio(mw);
    assert.ok(r >= previo, `radio(${mw}) = ${r} < ${previo}`);
    previo = r;
  }
  assert.ok(Mapa.radio(100) > Mapa.radio(10));
});

test("el área del círculo es proporcional a los MW (sin llegar a los topes)", () => {
  const area = (mw) => Math.PI * Mapa.radio(mw) ** 2;
  const a50 = area(50), a100 = area(100), a200 = area(200);
  assert.ok(Math.abs(a100 / a50 - 2) < 1e-9);
  assert.ok(Math.abs(a200 / a100 - 2) < 1e-9);
});

test("el radio tiene un máximo: 4000 MW no tapa la región", () => {
  assert.equal(Mapa.radio(4000), Mapa.radio(1e9));
  assert.ok(Mapa.radio(4000) <= Mapa.RADIO_MAX);
  const r = regiones.Metropolitana.bbox;
  assert.ok(2 * Mapa.radio(4000) < Math.min(r[2] - r[0], r[3] - r[1]));
});

test("mwProyecto: MW de generación, o de almacenamiento si no hay", () => {
  assert.equal(Mapa.mwProyecto({ mw: 50, mw_alm: 20 }), 50);
  assert.equal(Mapa.mwProyecto({ mw: null, mw_alm: 15 }), 15);
  assert.equal(Mapa.mwProyecto({ mw: 0, mw_alm: 15 }), 15);
  assert.equal(Mapa.mwProyecto({ mw: null, mw_alm: null }), null);
});

test("viewBox: unión de los bbox con un margen", () => {
  const vb = Mapa.viewBox(regiones);
  const xs0 = Math.min(...Object.values(regiones).map((r) => r.bbox[0]));
  const ys1 = Math.max(...Object.values(regiones).map((r) => r.bbox[3]));
  assert.ok(vb.x < xs0 && vb.y < 0);
  assert.ok(vb.y + vb.alto > ys1 && vb.ancho > 0);
  assert.equal(Mapa.viewBox({}), null);
});

test("regiones de norte a sur según el bbox", () => {
  const orden = Mapa.regionesNorteSur(regiones);
  assert.equal(orden[0], "Arica y Parinacota");
  assert.equal(orden[15], "Magallanes");
  assert.equal(orden.length, 16);
});

test("dibujar no falla si faltan las regiones", () => {
  assert.equal(Mapa.dibujar(null, [], null), null);
  assert.equal(Mapa.dibujar(null, [], undefined), null);
  assert.equal(Mapa.dibujar(null, [], {}), null);
});

test("mapa.js no usa generador aleatorio del sistema", () => {
  const fuente = fs.readFileSync(path.join(__dirname, "..", "mapa.js"), "utf8");
  assert.doesNotMatch(fuente, /Math\.random|crypto\.getRandomValues/);
  assert.doesNotMatch(fuente, /innerHTML/);
});

test("resumenPorRegion suma por región y ignora las desconocidas", () => {
  const sel = [
    { region: "Atacama", mw: 10, mw_alm: 5, mwh: 20 },
    { region: "Atacama", mw: null, mw_alm: 7, mwh: null },
    { region: "Maule", mw: 3, mw_alm: null, mwh: 12 },
    { region: "Narnia", mw: 99, mw_alm: 99, mwh: 99 },
  ];
  const r = Mapa.resumenPorRegion(sel, regiones);
  assert.equal(r.size, 16);
  assert.deepEqual(r.get("Atacama"), { proyectos: 2, mw: 10, mwAlm: 12, mwh: 20 });
  assert.deepEqual(r.get("Maule"), { proyectos: 1, mw: 3, mwAlm: 0, mwh: 12 });
  assert.deepEqual(r.get("Coquimbo"), { proyectos: 0, mw: 0, mwAlm: 0, mwh: 0 });
  assert.equal(r.has("Narnia"), false);
});
