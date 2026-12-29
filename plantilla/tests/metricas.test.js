"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../metricas.js");
const { proyectos, estadosPorDefecto } = require("./fixtures.js");

const defecto = () => M.filtrar(proyectos, { estados: estadosPorDefecto });
const ids = (sel) => sel.map((p) => p.id);
const cerca = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test("filtro por defecto reconcilia", () => {
  const sel = defecto();
  assert.deepEqual(ids(sel), [1, 2, 3, 4, 6, 7, 8, 9]);
  assert.deepEqual(M.tarjetas(sel), { proyectos: 8, mwGeneracion: 400, mwAlm: 355, mwhAlm: 1000 });
  // todos los estados reconcilian con la suma de las dos partes
  const todos = M.filtrar(proyectos, { estados: ["En Operación", "En Pruebas", "En Construcción"] });
  assert.deepEqual(M.tarjetas(todos), { proyectos: 9, mwGeneracion: 430, mwAlm: 435, mwhAlm: 1320 });
  assert.deepEqual(ids(M.filtrar(proyectos, { estados: ["En Construcción"] })), [5]);
});

test("sin_dato en denominador, no en numerador", () => {
  const c = M.cobertura(defecto(), "bateria");
  assert.equal(c.mwhTotal, 1000); // incluye id 4 (sin_dato, 120) en el denominador
  assert.equal(c.mwhConProveedor, 790); // 200+400+80+110: el id 4 no suma
  cerca(c.pctMwh, 0.79);
  // un proyecto cuyo bateria es null también cuenta en el denominador y no en el numerador
  const sel = M.filtrar(proyectos, { estados: ["En Operación"], tecnologia: "BESS" }); // ids 3,4,9
  const e = M.cobertura(sel, "epc"); // 3 sin MWh; 4 epc null (120); 9 sin_dato (110)
  assert.equal(e.mwhTotal, 230);
  assert.equal(e.mwhConProveedor, 0);
  assert.equal(e.pctMwh, 0);
});

test("inferencia no entra al numerador", () => {
  const e = M.cobertura(defecto(), "epc");
  // id 2 (Sungrow, inferencia, 400 MWh) y id 8 (Acciona, inferencia, 90 MWh) quedan fuera
  assert.equal(e.mwhConProveedor, 200);
  assert.equal(e.mwhTotal, 1000);
  cerca(e.pctMwh, 0.2);
  assert.equal(e.proyectosConDato, 2); // ids 1 y 3
  assert.equal(e.proyectosTotal, 7); // 1,2,3,4,7,8,9; el id 6 no tiene almacenamiento
  // un dato interno sí cuenta (id 9, LG)
  const b = M.cobertura(defecto(), "bateria");
  assert.equal(b.proyectosConDato, 5);
  assert.equal(b.proyectosTotal, 7);
});

test("proyectos con MW sin MWh se cuentan aparte", () => {
  const c = M.cobertura(defecto(), "bateria");
  assert.equal(c.sinMwh, 1); // id 3: mw_alm 20, sin MWh
  assert.equal(c.mwhTotal, 1000); // no suma al denominador
  // el id 6 no tiene almacenamiento: no es "sin MWh" ni cuenta en la cobertura de almacenamiento
  assert.equal(M.cobertura([proyectos[5]], "bateria").sinMwh, 0);
  assert.equal(M.cobertura([proyectos[5]], "epc").proyectosTotal, 0);
});

test("filtro vacío no produce NaN ni Infinity", () => {
  const vacio = M.filtrar(proyectos, { estados: [] });
  assert.deepEqual(vacio, []);
  assert.deepEqual(M.tarjetas(vacio), { proyectos: 0, mwGeneracion: 0, mwAlm: 0, mwhAlm: 0 });
  for (const campo of ["bateria", "epc", "bop"]) {
    const c = M.cobertura(vacio, campo);
    assert.deepEqual(c, { mwhConProveedor: 0, mwhTotal: 0, pctMwh: null, proyectosConDato: 0,
      proyectosTotal: 0, sinMwh: 0, mwhDeducido: 0 });
    assert.equal(M.fmt(c.pctMwh), "—");
    assert.equal(M.fmtPct(c.pctMwh), "—");
  }
  assert.deepEqual(M.porProveedor(vacio, "bateria"), []);
  assert.deepEqual(M.pesoBYD(vacio), { mwhBYD: 0, pctSobreTotal: null, pctSobreIdentificado: null,
    proyectosBYD: 0 });
});

test("pctBYD con dos denominadores", () => {
  const p = M.pesoBYD(defecto());
  // BYD: id 1 (200), id 2 (mwh_byd 100, no 400), id 3 (sin MWh: cuenta como proyecto, 0 MWh).
  // id 4 es sin_dato: su mwh_byd viejo (120) se ignora; id 8 es inferencia.
  assert.equal(p.mwhBYD, 300);
  assert.equal(p.proyectosBYD, 3);
  cerca(p.pctSobreTotal, 300 / 1000);
  cerca(p.pctSobreIdentificado, 300 / 790);
  assert.notEqual(p.pctSobreTotal, p.pctSobreIdentificado);
  // dato interno en minúsculas ("byd"): cuenta como BYD
  const e = M.pesoBYD([proyectos[4]]);
  assert.deepEqual(e, { mwhBYD: 320, pctSobreTotal: 1, pctSobreIdentificado: 1, proyectosBYD: 1 });
  // sin proveedor identificado: el denominador identificado es 0 -> null, nunca NaN
  const sinId = M.pesoBYD([proyectos[3]]);
  assert.deepEqual(sinId, { mwhBYD: 0, pctSobreTotal: 0, pctSobreIdentificado: null, proyectosBYD: 0 });
  assert.equal(M.esBYD(proyectos[1]), true);
  assert.equal(M.esBYD(proyectos[7]), false); // inferencia
  assert.equal(M.esBYD(proyectos[3]), false); // sin_dato
});

test("porProveedor agrega solo identificados, desc por MWh", () => {
  const r = M.porProveedor(defecto(), "bateria");
  assert.deepEqual(r, [
    { valor: "BYD", mwh: 600, mw: 150, proyectos: 2 }, // "BYD " y "BYD" se agrupan
    { valor: "LG", mwh: 110, mw: 55, proyectos: 1 },
    { valor: "Sungrow", mwh: 80, mw: 40, proyectos: 1 },
  ]);
  // la suma de la dona es el numerador de la cobertura
  assert.equal(r.reduce((a, x) => a + x.mwh, 0), M.cobertura(defecto(), "bateria").mwhConProveedor);
  assert.deepEqual(M.porProveedor(defecto(), "epc"), [{ valor: "Acciona", mwh: 200, mw: 50, proyectos: 1 }]);
  assert.deepEqual(M.porProveedor(defecto(), "bop"), []);
});

test("filtrar: tecnología, solo almacenamiento y todos los filtros en AND", () => {
  assert.deepEqual(ids(M.filtrar(proyectos, { estados: estadosPorDefecto, tecnologia: "BESS" })),
    [2, 3, 4, 7, 9]);
  assert.deepEqual(ids(M.filtrar(proyectos, { estados: estadosPorDefecto, soloAlmacenamiento: true })),
    [1, 2, 3, 4, 7, 8, 9]); // sale el id 6 (eólico sin almacenamiento)
  assert.deepEqual(ids(M.filtrar(proyectos, { estados: estadosPorDefecto, tecnologia: "Solar",
    busqueda: "acciona" })), [1, 8]); // 8: Acciona inferido, también se busca
});

test("filtrar: búsqueda sin distinguir tildes ni mayúsculas", () => {
  const f = (busqueda) => ids(M.filtrar(proyectos, { estados: ["En Operación", "En Pruebas", "En Construcción"], busqueda }));
  assert.deepEqual(f("EPSILON"), [5]); // nombre
  assert.deepEqual(f("nuble energia"), [8]); // titular
  assert.deepEqual(f("region metropolitana"), [3]); // región
  assert.deepEqual(f("acciona"), [1, 3, 6, 8]); // epc (incluye el inferido del id 8)
  assert.deepEqual(f("lg"), [9]); // bateria
  assert.deepEqual(f("   "), [1, 2, 3, 4, 5, 6, 7, 8, 9]); // vacía = sin filtro
  assert.deepEqual(f("no existe"), []);
});

test("filtrar no muta la entrada", () => {
  const copia = JSON.parse(JSON.stringify(proyectos));
  const estados = ["En Operación"];
  M.filtrar(proyectos, { estados, busqueda: "x", tecnologia: "BESS" });
  M.tarjetas(proyectos); M.cobertura(proyectos, "bateria"); M.porProveedor(proyectos, "bateria");
  M.pesoBYD(proyectos);
  assert.deepEqual(proyectos, copia);
  assert.deepEqual(estados, ["En Operación"]);
  assert.notEqual(M.filtrar(proyectos, { estados: ["En Operación", "En Pruebas", "En Construcción"] }), proyectos);
});

test("formato: fmt, fmtPct y fmtNum", () => {
  for (const v of [null, undefined, NaN, Infinity, -Infinity]) {
    assert.equal(M.fmt(v), "—");
    assert.equal(M.fmtPct(v), "—");
    assert.equal(M.fmtNum(v), "—");
  }
  assert.equal(M.fmt(0), "0");
  assert.equal(M.fmt(1234), "1.234");
  assert.equal(M.fmtPct(0.123), "12,3 %");
  assert.equal(M.fmtPct(0), "0,0 %");
  assert.equal(M.fmtPct(1), "100,0 %");
  assert.equal(M.fmtNum(1234567.891, 1), "1.234.567,9");
  assert.equal(M.fmtNum(1234567.891), "1.234.568");
  assert.equal(M.fmtNum(-1234.5, 1), "-1.234,5");
  assert.equal(M.fmtNum(12.5, 2), "12,50");
});

test("un dato confirmado con valor vacío no cuenta como identificado (R30)", () => {
  const base = { estado: "En Operación", tecnologia: "BESS", mw: 10, mw_alm: 10, epc: null, bop: null };
  const vacio = (valor) => ({ valor, url: "https://x/y", tipo: "oficial", interno: false, estado: "confirmado", mwh_byd: null });
  const sel = [
    { ...base, id: 1, nombre: "Con CATL", mwh: 200, bateria: vacio("CATL") },
    { ...base, id: 2, nombre: "Vacío", mwh: 400, bateria: vacio("") },
    { ...base, id: 3, nombre: "Blancos", mwh: 100, bateria: vacio("   ") },
    { ...base, id: 4, nombre: "Nulo", mwh: 50, bateria: vacio(null) },
  ];
  const c = M.cobertura(sel, "bateria");
  assert.equal(c.mwhTotal, 750);
  assert.equal(c.mwhConProveedor, 200); // como un sin_dato: denominador sí, numerador no
  assert.equal(c.proyectosConDato, 1);
  assert.deepEqual(M.porProveedor(sel, "bateria").map((g) => [g.valor, g.mwh]), [["CATL", 200]]);
  // la cobertura y la suma de porProveedor coinciden
  assert.equal(M.porProveedor(sel, "bateria").reduce((a, g) => a + g.mwh, 0), c.mwhConProveedor);
  assert.equal(M.pesoBYD(sel).pctSobreIdentificado, 0);
});

// --- marca de capacidad corregida ---------------------------------------------------------------
const corregido = (extra = {}) => ({ id: 1, mwh: 3010, mwh_mapa: 3.01, corregido: true,
  fuente_url: "https://energia.example/reporte.pdf", tipo_fuente: "oficial", ...extra });

test("notaCorreccion devuelve cadena vacía sin corrección", () => {
  assert.equal(M.notaCorreccion({ id: 1, mwh: 3010, mwh_mapa: null, corregido: false }), "");
  assert.equal(M.notaCorreccion({ id: 1, mwh: 3010 }), "");
  assert.equal(M.notaCorreccion(null), "");
  assert.equal(M.notaCorreccion(corregido({ corregido: false })), "");
  assert.equal(M.notaCorreccion(corregido({ mwh_mapa: null })), ""); // sin valor del mapa no hay nota
});

test("notaCorreccion usa coma decimal y punto de miles", () => {
  assert.equal(M.notaCorreccion(corregido()),
    "Corregido: el mapa dice 3,01 MWh. Fuente (oficial): https://energia.example/reporte.pdf");
  assert.match(M.notaCorreccion(corregido({ mwh_mapa: 1.334, mwh: 1334 })), /^Corregido: el mapa dice 1,334 MWh\./);
  assert.match(M.notaCorreccion(corregido({ mwh_mapa: 1334, mwh: 1067.2 })), /^Corregido: el mapa dice 1\.334 MWh\./);
  assert.match(M.notaCorreccion(corregido({ mwh_mapa: 100, mwh: 80 })), /^Corregido: el mapa dice 100 MWh\./); // no asume el factor
});

test("notaCorreccion no inyecta HTML ni acepta esquemas que no son http(s)", () => {
  for (const malo of ["javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "ftp://x/y",
    "https://x.example/<script>alert(1)</script>", 'https://x.example/" onmouseover="alert(1)', "//x.example/a",
    "https://x.example/a b", "", null, undefined, 42]) {
    const nota = M.notaCorreccion(corregido({ fuente_url: malo }));
    assert.equal(nota, "Corregido: el mapa dice 3,01 MWh.", `se coló ${malo}`);
    assert.doesNotMatch(nota, /[<>"]|javascript:|script/);
  }
  assert.match(M.notaCorreccion(corregido({ fuente_url: "http://x.example/a?b=1&c=2" })), /Fuente \(oficial\): http:\/\/x\.example\/a\?b=1&c=2$/);
  // la clase de fuente tampoco puede meter marcas
  const nota = M.notaCorreccion(corregido({ tipo_fuente: "<b>x</b>" }));
  assert.doesNotMatch(nota, /[<>]/);
});

test("la marca no cambia tarjetas, cobertura ni proveedores", () => {
  const marcados = proyectos.map((p) => (p.id === 2 ? { ...p, corregido: true, mwh_mapa: 0.4,
    fuente_url: "https://x.example/r", tipo_fuente: "oficial" } : p));
  const sel = (ps) => M.filtrar(ps, { estados: estadosPorDefecto });
  assert.deepEqual(M.tarjetas(sel(marcados)), M.tarjetas(sel(proyectos)));
  assert.deepEqual(M.cobertura(sel(marcados), "bateria"), M.cobertura(sel(proyectos), "bateria"));
  assert.deepEqual(M.porProveedor(sel(marcados), "bateria"), M.porProveedor(sel(proyectos), "bateria"));
  assert.deepEqual(M.pesoBYD(sel(marcados)), M.pesoBYD(sel(proyectos)));
  assert.deepEqual(M.tarjetas(sel(marcados)), { proyectos: 8, mwGeneracion: 400, mwAlm: 355, mwhAlm: 1000 });
});

// --- deducido (el titular de una nota nombra al proveedor): cuenta en la cobertura ---------
const conDeducido = (id, valor, mwh) => ({
  id, nombre: "Deducido " + id, estado: "En Operación", tecnologia: "BESS", mw: null, mw_alm: 50, mwh,
  titular: "X", region: "Atacama",
  bateria: { valor, url: "https://ejemplo.cl/n", tipo: "deducido", interno: false, estado: "confirmado", mwh_byd: null },
  epc: null, bop: null,
});

test("deducido cuenta en la cobertura y se informa aparte", () => {
  const sel = [conDeducido(101, "Clou", 100)];
  const c = M.cobertura(sel, "bateria");
  assert.equal(c.mwhConProveedor, 100);
  assert.equal(c.mwhDeducido, 100);
  // sin deducidos, la cifra es 0 (los datos del fixture no tienen ninguno)
  assert.equal(M.cobertura(defecto(), "bateria").mwhDeducido, 0);
  // un deducido junto a otros datos: solo suma el suyo y ya está dentro de mwhConProveedor
  const mezcla = M.cobertura([...defecto(), conDeducido(102, "Clou", 60)], "bateria");
  assert.equal(mezcla.mwhDeducido, 60);
  assert.equal(mezcla.mwhConProveedor, 850);
});

test("deducido entra en porProveedor y en pesoBYD", () => {
  const sel = [conDeducido(103, "BYD", 70), conDeducido(104, "Clou", 30)];
  assert.deepEqual(M.porProveedor(sel, "bateria").map((g) => [g.valor, g.mwh]), [["BYD", 70], ["Clou", 30]]);
  const antes = M.pesoBYD(defecto());
  const despues = M.pesoBYD([...defecto(), conDeducido(105, "BYD", 70)]);
  assert.equal(despues.mwhBYD, antes.mwhBYD + 70);
  assert.equal(despues.proyectosBYD, antes.proyectosBYD + 1);
});

test("candidato (orden de la dueña) cuenta como deducido en la cobertura", () => {
  const cand = conDeducido(107, "Clou", 80);
  cand.bateria.tipo = "candidato";
  const c = M.cobertura([cand], "bateria");
  assert.equal(c.mwhConProveedor, 80);
  assert.equal(c.mwhDeducido, 80);
  assert.deepEqual(M.porProveedor([cand], "bateria").map((g) => [g.valor, g.mwh]), [["Clou", 80]]);
  const mezcla = M.cobertura([conDeducido(108, "Clou", 20), cand], "bateria");
  assert.equal(mezcla.mwhDeducido, 100);
});

test("inferencia sigue fuera (regresión con deducido presente)", () => {
  const inf = conDeducido(106, "Clou", 100);
  inf.bateria.tipo = "inferencia";
  const c = M.cobertura([inf], "bateria");
  assert.equal(c.mwhConProveedor, 0);
  assert.equal(c.mwhDeducido, 0);
});

test("conciliar compara En Operación del Mapa con el boletín y no inventa lo que el Mapa no lista", () => {
  const mapeo = { "Solar fotovoltaica": "ernc", "Eólica": "ernc", "Eólica + H2": "ernc_h2", BESS: "almacenamiento" };
  const pot = { periodo: "2026-10", total_mw: 1000, almacenamiento_mwh: 300, por_tecnologia: [
    { clave: "termica", nombre: "Térmica", mw: 400, pct: 0.4 },
    { clave: "ernc", nombre: "ERNC", mw: 205, pct: 0.205 },
    { clave: "ernc_h2", nombre: "ERNC + H2", mw: 3, pct: 0.003 },
    { clave: "almacenamiento", nombre: "Almacenamiento", mw: 50, pct: 0.05 }] };
  const ps = [
    { estado: "En Operación", tecnologia: "Solar fotovoltaica", mw: 150, mw_alm: 10, mwh: 40 },
    { estado: "En Operación", tecnologia: "Eólica", mw: 50, mw_alm: 0, mwh: 0 },
    { estado: "En Operación", tecnologia: "Eólica + H2", mw: 3 },
    { estado: "En Operación", tecnologia: "BESS", mw: null, mw_alm: 80, mwh: 320 },
    { estado: "En Pruebas", tecnologia: "Eólica", mw: 999 }, // no entra: el boletín no tiene En Pruebas
    { estado: "En Operación", tecnologia: "Carbón", mw: 7 }]; // sin categoría: no suma
  const c = M.conciliar(ps, pot, mapeo);
  const f = Object.fromEntries(c.filas.map((x) => [x.clave, x]));
  assert.equal(f.termica.mapa, null);
  assert.equal(f.termica.dif, null);
  assert.equal(f.ernc.mapa, 200);
  assert.equal(f.ernc.dif, -5);
  cerca(f.ernc.pct, -5 / 205);
  assert.equal(f.ernc_h2.dif, 0);
  assert.equal(f.almacenamiento.mapa, 80);
  assert.equal(f.almacenamiento.mwhMapa, 320);
  assert.equal(f.almacenamiento.mwhBoletin, 300);
  assert.deepEqual(c.acoplado, { mw: 10, mwh: 40, n: 1 });
  assert.equal(M.conciliar(ps, null, mapeo), null);
});

test("desgloseAlmacenamiento separa stand-alone del asociado y calza con las tarjetas", () => {
  const mapeo = { BESS: "almacenamiento", "Solar fotovoltaica": "ernc", "Eólica": "ernc" };
  const ps = [
    { tecnologia: "BESS", mw: null, mw_alm: 80, mwh: 320 },
    { tecnologia: "BESS", mw: null, mw_alm: 20, mwh: 0 },
    { tecnologia: "Solar fotovoltaica", mw: 150, mw_alm: 10, mwh: 40 },
    { tecnologia: "Solar fotovoltaica", mw: 90, mw_alm: 0, mwh: 0 }, // sin almacenamiento: no entra
    { tecnologia: "Eólica", mw: 50, mw_alm: 30, mwh: 60 }];
  const d = M.desgloseAlmacenamiento(ps, mapeo);
  assert.deepEqual(d.filas.map((f) => [f.nombre, f.n, f.mw, f.mwh]),
    [["Stand-alone", 2, 100, 320], ["Eólica", 1, 30, 60], ["Solar fotovoltaica", 1, 10, 40]]);
  assert.deepEqual(d.total, { n: 4, mw: 140, mwh: 420 });
  const t = M.tarjetas(ps);
  assert.equal(d.total.mw, t.mwAlm);
  assert.equal(d.total.mwh, t.mwhAlm);
  cerca(d.filas[0].pctMw, 100 / 140);
  assert.deepEqual(M.desgloseAlmacenamiento([], mapeo), { filas: [], total: { n: 0, mw: 0, mwh: 0 } });
});

test("desgloseAlmacenamiento: un BESS con tec_asociada cuenta con su planta, no como stand-alone", () => {
  const mapeo = { BESS: "almacenamiento", "Solar fotovoltaica": "ernc" };
  const ps = [
    { tecnologia: "BESS", mw: null, mw_alm: 80, mwh: 320 },
    { tecnologia: "BESS", mw: null, mw_alm: 20, mwh: 0, tec_asociada: "Solar fotovoltaica" },
    { tecnologia: "BESS", mw: null, mw_alm: 10, mwh: 40, tec_asociada: "Hidráulica" },
    { tecnologia: "Solar fotovoltaica", mw: 150, mw_alm: 10, mwh: 40 }];
  const d = M.desgloseAlmacenamiento(ps, mapeo);
  assert.deepEqual(d.filas.map((f) => [f.nombre, f.standAlone, f.n, f.mw]),
    [["Stand-alone", true, 1, 80], ["Solar fotovoltaica", false, 2, 30], ["Hidráulica", false, 1, 10]]);
  assert.equal(d.total.mw, 120);
});

test("mapa: familia, híbridas y filtro por tecnología", () => {
  const P = [
    { id: 1, tecnologia: "Solar fotovoltaica" },
    { id: 2, tecnologia: "Solar fotovoltaica", con_bess: true },
    { id: 3, tecnologia: "BESS", tec_asociada: "Solar fotovoltaica" },
    { id: 4, tecnologia: "BESS" },
    { id: 5, tecnologia: "Eólica", con_bess: true },
    { id: 6, tecnologia: "Mini Hidráulica Pasada" },
    { id: 7, tecnologia: "Solar fotovoltaica + Eólica" },
    { id: 8, tecnologia: "BESS", tec_asociada: "Hidráulica" },
  ];
  const f = (...a) => M.filtrarMapa(P, ...a).map((p) => p.id);
  assert.deepEqual(P.map(M.familiaMapa), ["solar", "solar", "solar", "bess", "eolica", "hidraulica", "otras", "hidraulica"]);
  assert.deepEqual(f("todas", "todos"), [1, 2, 3, 4, 5, 6, 7, 8]);
  assert.deepEqual(f("bess", "todos"), [4]); // solo stand-alone
  assert.deepEqual(f("solar", "solo"), [1]);
  assert.deepEqual(f("solar", "con"), [2, 3]);
  assert.deepEqual(f("hidraulica", "con"), [8]);
  assert.deepEqual(f("bess", "solo"), [4]); // el modo no aplica al stand-alone
  assert.ok(M.esBessDePlanta(P[2]) && !M.esBessDePlanta(P[3]));
});
