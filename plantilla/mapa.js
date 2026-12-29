// Mapa de proyectos por región. El CSV de ACERA no trae coordenadas, solo la región: cada proyecto
// se ubica en un punto REFERENCIAL dentro de su región, elegido de forma determinista a partir de
// su id (el mismo proyecto cae siempre en el mismo sitio, con cualquier filtro).
// UMD: `require` en node (pruebas), `window.Mapa` en el navegador. ES2020, sin librerías.
(function (raiz, fabrica) {
  if (typeof module === "object" && module.exports) module.exports = fabrica();
  else raiz.Mapa = fabrica();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg"; // espacio de nombres, no una petición
  const INTENTOS = 50;
  const MARGEN = 4; // unidades del dibujo alrededor de la unión de los bbox
  const RADIO_MIN = 1.5;
  const RADIO_MAX = 13;
  const K_RADIO = 0.5; // radio = K * sqrt(MW): el área crece en proporción a los MW

  const positivo = (x) => typeof x === "number" && Number.isFinite(x) && x > 0;
  const num = (x) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
  const tiene = (obj, clave) => !!obj && Object.prototype.hasOwnProperty.call(obj, clave);

  // --- azar determinista --------------------------------------------------------------------
  // FNV-1a de 32 bits sobre las unidades UTF-16 del id.
  function hash(texto) {
    let h = 0x811c9dc5;
    for (let i = 0; i < texto.length; i++) {
      h ^= texto.charCodeAt(i);
      h = Math.imul(h, 0x01000193);
    }
    return h >>> 0;
  }

  // mulberry32: generador de 32 bits con semilla; solo aritmética entera, igual en todo motor.
  function generador(semilla) {
    let a = semilla | 0;
    return function () {
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // Punto en polígono, regla par-impar sobre todos los anillos (partes y huecos).
  function dentro(x, y, anillos) {
    let en = false;
    for (const a of anillos) {
      for (let i = 0, j = a.length - 1; i < a.length; j = i++) {
        const xi = a[i][0], yi = a[i][1], xj = a[j][0], yj = a[j][1];
        if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) en = !en;
      }
    }
    return en;
  }

  // --- posición y tamaño --------------------------------------------------------------------
  // Punto dentro de la región, o null si la región no existe. Rechazo con punto-en-polígono; tras
  // `intentos` fallos, el `centro` interior precalculado (o el centro del bbox si no lo trae).
  function posicion(id, region, regiones, intentos = INTENTOS) {
    const r = tiene(regiones, region) ? regiones[region] : null;
    if (!r || !Array.isArray(r.bbox) || !Array.isArray(r.anillos)) return null;
    const [x0, y0, x1, y1] = r.bbox;
    const azar = generador(hash(String(id)));
    for (let i = 0; i < intentos; i++) {
      const x = x0 + azar() * (x1 - x0);
      const y = y0 + azar() * (y1 - y0);
      if (dentro(x, y, r.anillos)) return { x, y };
    }
    return Array.isArray(r.centro) ? { x: r.centro[0], y: r.centro[1] } : { x: (x0 + x1) / 2, y: (y0 + y1) / 2 };
  }

  // Radio en unidades del dibujo: área proporcional a los MW entre el mínimo y el máximo.
  // MW nulo, cero o inválido: el radio mínimo.
  function radio(mw) {
    if (!positivo(mw)) return RADIO_MIN;
    return Math.min(RADIO_MAX, Math.max(RADIO_MIN, K_RADIO * Math.sqrt(mw)));
  }

  // MW con que se dimensiona un proyecto: generación o, si no tiene, potencia de almacenamiento
  // (las baterías puras no informan MW de generación).
  function mwProyecto(p) {
    if (positivo(p.mw)) return p.mw;
    return positivo(p.mw_alm) ? p.mw_alm : null;
  }

  // --- geometría del conjunto ---------------------------------------------------------------
  function viewBox(regiones) {
    const bboxes = Object.values(regiones || {}).map((r) => r && r.bbox).filter(Array.isArray);
    if (!bboxes.length) return null;
    const x0 = Math.min(...bboxes.map((b) => b[0])) - MARGEN;
    const y0 = Math.min(...bboxes.map((b) => b[1])) - MARGEN;
    const x1 = Math.max(...bboxes.map((b) => b[2])) + MARGEN;
    const y1 = Math.max(...bboxes.map((b) => b[3])) + MARGEN;
    return { x: x0, y: y0, ancho: x1 - x0, alto: y1 - y0 };
  }

  function regionesNorteSur(regiones) {
    return Object.keys(regiones || {}).sort((a, b) => regiones[a].bbox[1] - regiones[b].bbox[1] || a.localeCompare(b, "es"));
  }

  // Suma por región de la selección: proyectos, MW de generación, MW y MWh de almacenamiento.
  function resumenPorRegion(sel, regiones) {
    const m = new Map(regionesNorteSur(regiones).map((r) => [r, { proyectos: 0, mw: 0, mwAlm: 0, mwh: 0 }]));
    for (const p of sel) {
      const r = m.get(p.region);
      if (!r) continue;
      r.proyectos += 1;
      r.mw += num(p.mw);
      r.mwAlm += num(p.mw_alm);
      r.mwh += num(p.mwh);
    }
    return m;
  }

  // --- dibujo -------------------------------------------------------------------------------
  function svg(tag, attrs) {
    const e = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null) continue;
      if (k === "text") e.textContent = v;
      else e.setAttribute(k, String(v));
    }
    return e;
  }

  function detalleProyecto(p, fmt) {
    const partes = [p.estado, p.con_bess ? `${p.tecnologia} + BESS` : p.tecnologia === "BESS" ? "BESS stand-alone" : p.tecnologia];
    if (positivo(p.mw)) partes.push(`${fmt(p.mw)} MW`);
    if (positivo(p.mw_alm)) partes.push(`${fmt(p.mw_alm)} MW almac.`);
    if (positivo(p.mwh)) partes.push(`${fmt(p.mwh)} MWh`);
    partes.push(p.region);
    return partes.filter(Boolean).join(" · ");
  }

  // Dibuja el mapa en `contenedor` (lo vacía). `opciones`: {color(p) -> color CSS,
  // enlazar(nodo, titulo, detalle) -> tooltip, fmt(n) -> texto, etiqueta}.
  // Devuelve {svg, dibujados, sinRegion}, o null si faltan las regiones (no toca el DOM).
  function dibujar(contenedor, sel, regiones, opciones) {
    const vb = viewBox(regiones);
    if (!contenedor || !vb) return null;
    const op = opciones || {};
    const fmt = op.fmt || String;
    const enlazar = op.enlazar || (() => {});
    const color = op.color || (() => "var(--otros)");

    const lienzo = svg("svg", {
      class: "mapa-svg", viewBox: `${vb.x} ${vb.y} ${vb.ancho} ${vb.alto}`, role: "img",
      "aria-label": op.etiqueta || "Mapa de proyectos por región", preserveAspectRatio: "xMidYMin meet",
    });

    const resumen = resumenPorRegion(sel, regiones);
    const capaRegiones = svg("g", { class: "regiones" });
    for (const nombre of resumen.keys()) {
      const r = resumen.get(nombre);
      const trazo = svg("path", { d: regiones[nombre].d, class: "region", "fill-rule": "evenodd" });
      enlazar(trazo, nombre, `${fmt(r.proyectos)} ${r.proyectos === 1 ? "proyecto" : "proyectos"} · ${fmt(r.mwh)} MWh`);
      capaRegiones.append(trazo);
    }
    lienzo.append(capaRegiones);

    const marcas = [];
    let sinRegion = 0;
    for (const p of sel) {
      if (op.sinPunto && op.sinPunto(p)) continue; // cuenta en el resumen, pero no se dibuja
      const pos = posicion(p.id, p.region, regiones);
      if (!pos) { sinRegion += 1; continue; }
      marcas.push({ p, pos, r: radio(mwProyecto(p)) });
    }
    // Los grandes primero: los pequeños quedan encima y se pueden señalar.
    marcas.sort((a, b) => b.r - a.r || String(a.p.id).localeCompare(String(b.p.id)));
    const capaMarcas = svg("g", { class: "proyectos" });
    for (const { p, pos, r } of marcas) {
      const c = svg("circle", { class: "proyecto", cx: pos.x.toFixed(2), cy: pos.y.toFixed(2), r: r.toFixed(2) });
      const col = color(p);
      c.style.fill = col;
      c.style.stroke = col;
      if (op.clase && op.clase(p)) c.setAttribute("class", `proyecto ${op.clase(p)}`);
      enlazar(c, p.nombre, detalleProyecto(p, fmt));
      capaMarcas.append(c);
    }
    lienzo.append(capaMarcas);

    while (contenedor.firstChild) contenedor.removeChild(contenedor.firstChild);
    contenedor.append(lienzo);
    return { svg: lienzo, dibujados: marcas.length, sinRegion };
  }

  // Píxeles por unidad del dibujo con que se ve el svg (el viewBox se ajusta sin deformarse).
  function escala(lienzo, regiones) {
    const vb = viewBox(regiones);
    const caja = lienzo.getBoundingClientRect();
    return vb && caja.width > 0 && caja.height > 0 ? Math.min(caja.width / vb.ancho, caja.height / vb.alto) : 1;
  }

  // Referencia de tamaños: círculos de `valores` MW dibujados a la misma escala que el mapa.
  function leyendaTamanos(valores, pxPorUnidad, fmt) {
    const formato = fmt || String;
    const items = valores.map((v) => {
      const rotulo = `${formato(v)} MW`;
      const r = radio(v) * pxPorUnidad;
      return { rotulo, r, ancho: 2 * r + 6 + rotulo.length * 6.5 + 14 }; // ~6,5 px por carácter a 11 px
    });
    const alto = 2 * Math.max(0, ...items.map((i) => i.r)) + 4;
    const s = svg("svg", { class: "mapa-tamanos", width: items.reduce((a, i) => a + i.ancho, 4), height: alto, role: "img",
      "aria-label": `Tamaño del círculo: ${items.map((i) => i.rotulo).join(", ")}` });
    let x = 4;
    for (const { rotulo, r, ancho } of items) {
      s.append(svg("circle", { cx: x + r, cy: alto / 2, r }));
      s.append(svg("text", { x: x + 2 * r + 6, y: alto / 2 + 4, text: rotulo }));
      x += ancho;
    }
    return s;
  }

  return { posicion, radio, mwProyecto, viewBox, regionesNorteSur, resumenPorRegion, dibujar, escala,
    leyendaTamanos, RADIO_MIN, RADIO_MAX };
});
