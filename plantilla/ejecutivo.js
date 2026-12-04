// Resumen ejecutivo: oportunidades, panorama, cuota, generadoras clave y titular.
// Funciones puras, sin DOM. UMD: `require` en node, `window.Ejecutivo` en el navegador.
(function (raiz, fabrica) {
  if (typeof module === "object" && module.exports) module.exports = fabrica(require("./metricas.js"));
  else raiz.Ejecutivo = fabrica(raiz.Metricas);
})(typeof self !== "undefined" ? self : this, function (M) {
  "use strict";

  const ESTADOS = ["En Operación", "En Pruebas", "En Construcción", "Aprobado", "En Calificación"];
  const ESTADOS_CARTERA = ["En Construcción", "Aprobado", "En Calificación"];

  const positivo = (x) => typeof x === "number" && Number.isFinite(x) && x > 0;
  const num = (x) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
  const porNombre = (a, b) => a.localeCompare(b, "es");

  // Oportunidad: proyecto de cartera con MWh y sin proveedor de baterías identificado.
  // Un candidato o deducido cuenta como identificado (ver Metricas.identificado).
  function oportunidades(proyectos, estadosSel) {
    const estados = ESTADOS_CARTERA.filter((e) => Array.isArray(estadosSel) && estadosSel.includes(e));
    const res = { vacio: estados.length === 0, mwhTotal: 0, proyectosTotal: 0,
      notaEtapas: false, grupos: [] };
    // la nota («aún sin proveedor identificado») solo se afirma si los datos lo dicen: ninguno identificado en esas etapas
    const etapas = proyectos.filter((p) => (p.estado === "Aprobado" || p.estado === "En Calificación") && estados.includes(p.estado));
    res.notaEtapas = etapas.length > 0 && !etapas.some((p) => M.identificado(p.bateria));
    const grupos = new Map();
    for (const p of proyectos) {
      if (!estados.includes(p.estado) || !positivo(p.mwh) || M.identificado(p.bateria)) continue;
      const nombre = p.grupo || p.titular || "(sin titular)";
      let g = grupos.get(nombre);
      if (!g) grupos.set(nombre, (g = { grupo: nombre, mwh: 0, proyectos: 0, estados: [] }));
      g.mwh += p.mwh;
      g.proyectos += 1;
      if (!g.estados.includes(p.estado)) g.estados.push(p.estado);
      res.mwhTotal += p.mwh;
      res.proyectosTotal += 1;
    }
    res.grupos = [...grupos.values()].sort((a, b) => b.mwh - a.mwh || porNombre(a.grupo, b.grupo));
    return res;
  }

  // Siempre los cinco estados, aun con cero proyectos.
  function panorama(proyectos) {
    return ESTADOS.map((estado) => {
      const fila = { estado, n: 0, mw: 0, mwh: 0 };
      for (const p of proyectos) {
        if (p.estado !== estado) continue;
        fila.n += 1;
        fila.mw += num(p.mw);
        fila.mwh += num(p.mwh);
      }
      return fila;
    });
  }

  const norm = (s) => String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

  // Cuota por proveedor de baterías (MWh con proveedor identificado). BYD cuenta `mwh_byd ?? mwh`,
  // igual que el Panel BYD del Detalle. `puesto` por MWh (los empates comparten puesto).
  function cuota(sel) {
    const cobertura = M.cobertura(sel, "bateria");
    const peso = M.pesoBYD(sel);
    const aprox = new Set();
    for (const p of sel) {
      const d = p.bateria;
      if (M.identificado(d) && (d.tipo === "deducido" || d.tipo === "candidato")) aprox.add(norm(d.valor));
    }
    const filas = M.porProveedor(sel, "bateria").map((f) => {
      const esBYD = norm(f.valor) === "byd";
      const mwh = esBYD && peso.mwhBYD > 0 ? peso.mwhBYD : f.mwh;
      return { valor: f.valor, mwh, proyectos: f.proyectos, pct: cobertura.mwhConProveedor > 0 ? mwh / cobertura.mwhConProveedor : null,
        puesto: 0, empate: false, esBYD, aproximado: aprox.has(norm(f.valor)) };
    }).sort((a, b) => b.mwh - a.mwh || porNombre(a.valor, b.valor));
    for (const f of filas) {
      f.puesto = 1 + filas.filter((o) => o.mwh > f.mwh).length;
      f.empate = filas.some((o) => o !== f && o.mwh === f.mwh);
    }
    const fb = filas.find((f) => f.esBYD);
    const otro = fb && fb.empate ? filas.find((o) => !o.esBYD && o.mwh === fb.mwh) : null;
    return { filas, cobertura,
      byd: { mwh: fb ? fb.mwh : 0, pct: fb ? fb.pct : null, puesto: fb ? fb.puesto : null, empatadoCon: otro ? otro.valor : null } };
  }

  // Top `n` grupos por MW de generación (el almacenamiento puro no cuenta como generación).
  function generadorasClave(sel, esAlmacenamiento, n = 5) {
    const grupos = new Map();
    for (const p of sel) {
      if (!positivo(p.mw) || (esAlmacenamiento && esAlmacenamiento(p.tecnologia))) continue;
      const nombre = p.grupo || p.titular || "(sin titular)";
      let g = grupos.get(nombre);
      if (!g) grupos.set(nombre, (g = { grupo: nombre, mw: 0, tec: new Map(), mwhPropio: 0 }));
      g.mw += p.mw;
      g.tec.set(p.tecnologia, (g.tec.get(p.tecnologia) || 0) + p.mw);
    }
    for (const p of sel) { // MWh de almacenamiento propio del grupo, incluidos sus proyectos BESS
      const g = grupos.get(p.grupo || p.titular || "(sin titular)");
      if (g) g.mwhPropio += num(p.mwh);
    }
    return [...grupos.values()].sort((a, b) => b.mw - a.mw || porNombre(a.grupo, b.grupo)).slice(0, n)
      .map((g) => ({ grupo: g.grupo, mw: g.mw, mwhPropio: g.mwhPropio,
        tecnologias: [...g.tec.entries()].sort((a, b) => b[1] - a[1] || porNombre(a[0], b[0]))
          .map(([tecnologia, mw]) => ({ tecnologia, mw })) }));
  }

  // Frases fijas del titular (3 a 4), sin adjetivos ni predicciones. Cada una se omite si falta su
  // dato. La posición de BYD solo se afirma con cobertura >= 50 % de los MWh de los estados elegidos.
  function titular(proyectos, estadosSel) {
    if (!Array.isArray(estadosSel) || estadosSel.length === 0) return [];
    const frases = [];
    const operacion = M.tarjetas(M.filtrar(proyectos, { estados: ["En Operación"] }));
    if (operacion.proyectos > 0 && (operacion.mwGeneracion > 0 || operacion.mwhAlm > 0)) {
      frases.push(`En Operación hay ${M.fmt(operacion.mwGeneracion)} MW de generación y ${M.fmt(operacion.mwhAlm)} MWh de almacenamiento.`);
    }
    const construccion = M.filtrar(proyectos, { estados: ["En Construcción"] }).filter((p) => positivo(p.mwh));
    if (construccion.length > 0) {
      const mwh = construccion.reduce((a, p) => a + p.mwh, 0);
      frases.push(`En Construcción hay ${M.fmt(mwh)} MWh de almacenamiento en ${construccion.length} ${construccion.length === 1 ? "proyecto" : "proyectos"}.`);
    }
    const c = cuota(M.filtrar(proyectos, { estados: estadosSel }));
    const pct = c.cobertura.pctMwh;
    if (pct != null && (c.filas.length > 0 || c.cobertura.mwhTotal > 0)) {
      if (pct < 0.5) {
        frases.push(`Cobertura insuficiente para comparar proveedores (${M.fmtPct(pct)} de los MWh con proveedor identificado).`);
      } else {
        const b = c.byd;
        if (b.puesto == null) frases.push("BYD no figura entre los proveedores identificados.");
        else {
          const emp = b.empatadoCon ? `, empatado con ${b.empatadoCon},` : "";
          frases.push(`BYD es el proveedor n.º ${b.puesto}${emp} con ${M.fmtPct(b.pct)} de los MWh identificados.`);
        }
        frases.push(`El proveedor está identificado en ${M.fmtPct(pct)} de los MWh de los estados elegidos.`);
      }
    }
    return frases;
  }

  return { ESTADOS, ESTADOS_CARTERA, oportunidades, panorama, cuota, generadorasClave, titular };
});
