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
      notaEtapas: estados.includes("Aprobado") || estados.includes("En Calificación"), grupos: [] };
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

  return { ESTADOS, ESTADOS_CARTERA, oportunidades, panorama };
});
