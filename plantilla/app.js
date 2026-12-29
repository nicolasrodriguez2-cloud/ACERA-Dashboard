// Dashboard: lee el JSON incrustado (#datos), dibuja tarjetas, gráficos SVG, tabla y panel BYD.
// Todo texto que viene de los datos entra al DOM con textContent/setAttribute.
(function () {
  "use strict";

  const M = window.Metricas;
  const MAPA = window.Mapa;
  const SVG_NS = "http://www.w3.org/2000/svg"; // espacio de nombres, no una petición
  const SIN = "—";
  const SLOTS = 7; // colores categóricos validados; el resto se agrupa en "otros"
  const POR_PAGINA = 100;
  const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre"];

  const datos = JSON.parse(document.getElementById("datos").textContent);
  const proyectos = datos.proyectos;
  // Polígonos de las regiones (#regiones); sin ellos el mapa queda oculto y el resto sigue igual.
  const datosRegiones = (() => {
    const nodo = document.getElementById("regiones");
    try { return nodo && MAPA ? JSON.parse(nodo.textContent) : null; } catch (e) { return null; }
  })();

  // Estado único de la página.
  const estado = {
    estados: new Set(datos.estados_por_defecto),
    busqueda: "",
    limite: POR_PAGINA,
    constructora: "epc",
    pestana: "capacidad", // capacidad | proyectos | proveedores | mapa
    capacidad: null, // categoría abierta en el gráfico de capacidad instalada (clave) o null = total
    estadosAlm: new Set(["En Operación"]), // estados propios del desglose de almacenamiento
    mapaFamilia: "todas", // tecnología mostrada en el Mapa: todas | solar | eolica | hidraulica | otras | bess
    mapaModo: "todos", // planta sola, planta + BESS o ambas
  };

  // --- utilidades DOM ---------------------------------------------------------------------
  function el(tag, attrs, ...hijos) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else e.setAttribute(k, v === true ? "" : String(v));
    }
    for (const h of hijos) if (h != null) e.append(typeof h === "string" ? document.createTextNode(h) : h);
    return e;
  }

  function svg(tag, attrs) {
    const e = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null) continue;
      if (k === "text") e.textContent = v;
      else if (k === "fill") e.style.fill = v; // var(--sN) funciona en style, no en el atributo
      else e.setAttribute(k, String(v));
    }
    return e;
  }

  function vaciar(nodo) {
    while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
    return nodo;
  }

  const $ = (id) => document.getElementById(id);
  const num = (x) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
  const positivo = (x) => typeof x === "number" && Number.isFinite(x) && x > 0;
  const conAlmacenamiento = (p) => positivo(p.mwh) || positivo(p.mw_alm);
  const fmt0 = (x) => M.fmtNum(x, 0);

  // --- colores por entidad (orden global fijo: un filtro no repinta) -------------------------
  function mapaColores(claves) {
    const m = new Map();
    claves.forEach((c, i) => m.set(c, i < SLOTS ? `var(--s${i + 1})` : "var(--otros)"));
    return m;
  }

  function sumarPor(lista, clave, valor) {
    const m = new Map();
    for (const p of lista) {
      const k = clave(p);
      m.set(k, (m.get(k) || 0) + valor(p));
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0]), "es"));
  }

  const colorTecnologia = mapaColores(sumarPor(proyectos, (p) => p.tecnologia, (p) => num(p.mw)).map((e) => e[0]));
  const colorProveedor = mapaColores(
    M.porProveedor(M.filtrar(proyectos, { estados: datos.estados }), "bateria").map((g) => g.valor.toLowerCase()));
  const colorDeProveedor = (valor) => colorProveedor.get(valor.toLowerCase()) || "var(--otros)";
  const tieneColorPropio = (mapa, k) => mapa.has(k) && mapa.get(k) !== "var(--otros)";

  // --- tooltip ----------------------------------------------------------------------------
  const tooltip = $("tooltip");
  function mostrarTooltip(x, y, valor, rotulo) {
    vaciar(tooltip).append(el("strong", { text: valor }), el("span", { text: rotulo }));
    tooltip.hidden = false;
    const ancho = tooltip.offsetWidth;
    const izq = Math.max(8, Math.min(x + 12, window.innerWidth - ancho - 8));
    tooltip.style.left = izq + "px";
    tooltip.style.top = Math.max(8, y - tooltip.offsetHeight - 10) + "px";
  }
  function conTooltip(nodo, valor, rotulo) {
    nodo.addEventListener("pointermove", (e) => mostrarTooltip(e.clientX, e.clientY, valor, rotulo));
    nodo.addEventListener("pointerleave", () => { tooltip.hidden = true; });
    nodo.addEventListener("focus", () => {
      const r = nodo.getBoundingClientRect();
      mostrarTooltip(r.left + r.width / 2, r.top, valor, rotulo);
    });
    nodo.addEventListener("blur", () => { tooltip.hidden = true; });
  }

  // --- piezas reutilizables -----------------------------------------------------------------
  function mensaje(texto, clase) {
    return el("p", { class: clase || "pendiente", text: texto });
  }

  // Alternativa textual de un gráfico: tabla dentro de <details>.
  function tablaDatos(titulo, columnas, filas) {
    const thead = el("tr", {}, ...columnas.map((c, i) => el("th", { scope: "col", class: i ? "num" : null, text: c })));
    const cuerpo = filas.map((f) => el("tr", {}, ...f.map((v, i) => el(i ? "td" : "th", {
      class: i ? "num" : null, scope: i ? null : "row", text: v,
    }))));
    return el("details", { class: "ver-datos" }, el("summary", { text: "Ver datos en tabla" }),
      el("table", {}, el("caption", { class: "sr-only", text: titulo }), el("thead", {}, thead), el("tbody", {}, ...cuerpo)));
  }

  function leyendaHorizontal(items) {
    return el("ul", { class: "leyenda-horizontal" }, ...items.map((it) => {
      const m = el("span", { class: "muestra", "aria-hidden": "true" });
      m.style.background = it.color;
      return el("li", {}, m, it.nombre);
    }));
  }

  function arco(cx, cy, r0, r1, a0, a1) {
    const p = (r, a) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
    const grande = a1 - a0 > Math.PI ? 1 : 0;
    const [x0, y0] = p(r1, a0), [x1, y1] = p(r1, a1), [x2, y2] = p(r0, a1), [x3, y3] = p(r0, a0);
    return `M${x0} ${y0}A${r1} ${r1} 0 ${grande} 1 ${x1} ${y1}L${x2} ${y2}A${r0} ${r0} 0 ${grande} 0 ${x3} ${y3}Z`;
  }

  // segmentos: [{nombre, valor, color, alPulsar?, atenuado?, rotuloValor}]
  // Con `torta: true` dibuja un gráfico de torta (sin hueco ni texto central) de lado `lado`.
  function dona(segmentos, { titulo, centroValor, centroRotulo, torta, lado }) {
    const T = lado || 184, c = T / 2, r1 = T / 2 - (torta ? 4 : 4), r0 = torta ? 0 : Math.round(r1 * 0.68);
    const s = svg("svg", { class: "dona", width: T, height: T, viewBox: `0 0 ${T} ${T}`, role: "group", "aria-label": titulo });
    const total = segmentos.reduce((a, g) => a + g.valor, 0);
    let a = 0;
    for (const g of segmentos) {
      if (!(g.valor > 0) || !(total > 0)) continue;
      const frac = g.valor / total;
      const partes = frac > 0.999 ? [[a, a + Math.PI], [a + Math.PI, a + 2 * Math.PI]] : [[a, a + frac * 2 * Math.PI]];
      const grupo = svg("g", { class: "marca" });
      for (const [i, f] of partes) grupo.append(svg("path", { d: arco(c, c, r0, r1, i, f), fill: g.color, class: g.atenuado ? "atenuado" : null }));
      const pctSeg = g.pct != null ? g.pct : frac; // pct explícito: porcentaje sobre otro total (p. ej. el del boletín)
      const rotulo = `${g.nombre}: ${g.rotuloValor} (${M.fmtPct(pctSeg)})`;
      if (g.alPulsar) {
        grupo.setAttribute("tabindex", "0");
        if (g.clave) grupo.setAttribute("data-clave", g.clave);
        grupo.setAttribute("role", "button");
        grupo.setAttribute("aria-label", rotulo);
        grupo.style.cursor = "pointer";
        grupo.addEventListener("click", g.alPulsar);
        grupo.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); g.alPulsar(); }
        });
      }
      conTooltip(grupo, `${g.rotuloValor} · ${M.fmtPct(pctSeg)}`, g.nombre);
      s.append(grupo);
      a += frac * 2 * Math.PI;
    }
    if (!torta) {
      s.append(svg("text", { x: c, y: c + 4, "text-anchor": "middle", class: "centro-valor", text: centroValor }));
      s.append(svg("text", { x: c, y: c + 22, "text-anchor": "middle", class: "centro-rotulo", text: centroRotulo }));
    }
    return s;
  }

  function leyendaDona(items) {
    return el("ul", { class: "leyenda" }, ...items.map((it) => {
      const m = el("span", { class: "muestra", "aria-hidden": "true" });
      m.style.background = it.color;
      const partes = [m, el("span", { class: "nombre", text: it.nombre }), el("span", { class: "cifra", text: it.cifra })];
      if (!it.alPulsar) return el("li", {}, ...partes);
      const b = el("button", { type: "button", "data-clave": it.clave, "aria-pressed": it.pulsado ? "true" : "false" }, ...partes);
      b.addEventListener("click", it.alPulsar);
      return el("li", {}, b);
    }));
  }

  // Barra con el extremo derecho redondeado (4 px) y el izquierdo recto (línea base).
  function barraRedondeada(x, y, w, h, r) {
    if (w <= r) return svg("rect", { x, y, width: Math.max(w, 0.5), height: h });
    return svg("path", { d: `M${x} ${y}H${x + w - r}A${r} ${r} 0 0 1 ${x + w} ${y + r}V${y + h - r}A${r} ${r} 0 0 1 ${x + w - r} ${y + h}H${x}Z` });
  }

  function recortar(nodoTexto, maximo) {
    let t = nodoTexto.textContent;
    if (nodoTexto.getComputedTextLength() <= maximo) return;
    const completo = t;
    while (t.length > 1 && nodoTexto.getComputedTextLength() > maximo) {
      t = t.slice(0, -1);
      nodoTexto.textContent = t.trimEnd() + "…";
    }
    nodoTexto.append(svg("title", { text: completo }));
  }

  // filas: [{nombre, total, textoValor, segmentos: [{nombre, valor, color, rotuloValor}]}]
  function barrasHorizontales(contenedor, filas, titulo) {
    const W = Math.max(240, contenedor.clientWidth || 480);
    const ALTO = 40, BARRA = 14;
    const s = svg("svg", { class: "barras", width: W, height: filas.length * ALTO, role: "group", "aria-label": titulo });
    contenedor.append(s);
    const max = Math.max(...filas.map((f) => f.total), 0);
    filas.forEach((f, i) => {
      const y = i * ALTO;
      const valor = svg("text", { x: W, y: y + 14, "text-anchor": "end", class: "cifra", text: f.textoValor });
      const nombre = svg("text", { x: 0, y: y + 14, text: f.nombre });
      s.append(valor, nombre);
      recortar(nombre, W - valor.getComputedTextLength() - 12);
      let x = 0;
      const segs = f.segmentos.filter((g) => g.valor > 0);
      segs.forEach((g, j) => {
        const ancho = max > 0 ? (g.valor / max) * W : 0;
        const ultimo = j === segs.length - 1;
        const dibujo = ultimo ? barraRedondeada(x, y + 20, ancho, BARRA, 4)
          : svg("rect", { x, y: y + 20, width: Math.max(ancho - 2, 0.5), height: BARRA });
        dibujo.style.fill = g.color;
        dibujo.setAttribute("class", "marca");
        conTooltip(dibujo, g.rotuloValor, segs.length > 1 ? `${f.nombre} · ${g.nombre}` : f.nombre);
        s.append(dibujo);
        x += ancho;
      });
    });
    return s;
  }

  function insignia(d) {
    const tipo = d.interno ? "interno" : d.tipo;
    const rotulo = tipo === "deducido" ? "≈ deducido" : tipo === "candidato" ? "≈ candidato" : tipo; // texto accesible: el ≈ visible lo pone el CSS
    const urls = d.interno ? [] : String(d.url || "").split(/\s+/).filter((u) => /^https?:\/\//i.test(u));
    const frag = document.createDocumentFragment();
    if (!urls.length) {
      frag.append(el("span", { class: `insignia ${tipo}`, title: `Fuente: ${rotulo}`, text: tipo }));
      return frag;
    }
    urls.forEach((u, i) => {
      frag.append(el("a", {
        class: `insignia ${tipo}`, href: u, target: "_blank", rel: "noopener noreferrer",
        title: u, "aria-label": `Fuente ${i + 1}: ${rotulo} (abre en una pestaña nueva)`,
        text: i === 0 ? tipo : String(i + 1),
      }));
    });
    return frag;
  }

  // --- selecciones --------------------------------------------------------------------------
  const sinEstados = () => estado.estados.size === 0;
  const seleccion = () => M.filtrar(proyectos, { estados: [...estado.estados] });

  // --- componentes --------------------------------------------------------------------------
  function dibujarEstados() {
    const cont = vaciar($("estados"));
    const conteo = new Map(sumarPor(proyectos, (p) => p.estado, () => 1));
    for (const e of datos.estados) {
      const b = el("button", { type: "button", class: "chip", "data-clave": "estado:" + e, "aria-pressed": estado.estados.has(e) ? "true" : "false" },
        `${e} (${fmt0(conteo.get(e) || 0)})`);
      b.addEventListener("click", () => {
        if (estado.estados.has(e)) estado.estados.delete(e); else estado.estados.add(e);
        estado.limite = POR_PAGINA;
        render();
      });
      cont.append(b);
    }
    $("vacio").hidden = !sinEstados();
  }

  function dibujarTarjetas(sel) {
    const vacio = sinEstados();
    const t = M.tarjetas(sel);
    const items = [
      ["Proyectos", t.proyectos, ""],
      ["Capacidad de generación", t.mwGeneracion, "MW"],
      ["Potencia de almacenamiento", t.mwAlm, "MW"],
      ["Energía de almacenamiento", t.mwhAlm, "MWh"],
    ];
    vaciar($("tarjetas")).append(...items.map(([rotulo, valor, unidad]) => el("div", { class: "tarjeta" },
      el("p", { class: "etiqueta", text: rotulo }),
      el("p", { class: "valor" }, vacio ? SIN : fmt0(valor), unidad && !vacio ? el("span", { class: "unidad", text: unidad }) : null))));
    const sinMwh = M.cobertura(sel, "bateria").sinMwh;
    $("nota-sin-mwh").textContent = vacio || !sinMwh ? ""
      : `${fmt0(sinMwh)} ${sinMwh === 1 ? "proyecto" : "proyectos"} con almacenamiento sin MWh informado: no suman MWh (no se estiman).`;
  }

  const CATEGORIAS = datos.categorias_boletin || {};
  const esAlmacenamiento = (t) => CATEGORIAS[t] === "almacenamiento";

  function dibujarConciliacion() {
    const cont = vaciar($("conciliacion"));
    const mz = datos.matriz;
    const pot = mz && mz.potencia;
    const c = potenciaValida(pot) ? M.conciliar(proyectos, pot, CATEGORIAS) : null;
    if (!c) return;
    const NOTAS = {
      termica: "no está en el Mapa", hidraulica: "no está en el Mapa (solo minihidro, que el boletín cuenta como ERNC)",
    };
    const veredicto = (f) => {
      if (f.mapa == null) return NOTAS[f.clave] || "no está en el Mapa";
      if (Math.abs(f.dif) <= 1.5 || (f.pct != null && Math.abs(f.pct) <= 0.01)) return "calza";
      return "no calza";
    };
    const filas = c.filas.map((f) => {
      const alm = f.clave === "almacenamiento";
      const mapa = f.mapa == null ? SIN : fmt0(f.mapa) + (alm && f.mwhMapa != null ? ` MW / ${fmt0(f.mwhMapa)} MWh` : " MW");
      const bol = fmt0(f.boletin) + (alm && f.mwhBoletin != null ? ` MW / ${fmt0(f.mwhBoletin)} MWh` : " MW");
      const dif = f.dif == null ? SIN : (f.dif > 0 ? "+" : "") + M.fmtNum(f.dif, Math.abs(f.dif) < 10 ? 1 : 0) + (f.pct != null ? ` (${M.fmtPct(f.pct)})` : "");
      return [f.nombre, mapa, bol, dif, veredicto(f)];
    });
    const nota = [`Mapa = proyectos En Operación; boletín ACERA de ${periodoLegible(c.periodo)}. No depende de los filtros.`];
    if (c.acoplado.n) nota.push(`Además, ${fmt0(c.acoplado.n)} proyectos En Operación de otras tecnologías traen almacenamiento acoplado (${fmt0(c.acoplado.mw)} MW / ${fmt0(c.acoplado.mwh)} MWh) que no está en la fila de almacenamiento.`);
    const almFila = c.filas.find((f) => f.clave === "almacenamiento");
    if (almFila && almFila.mapa != null && Math.abs(almFila.pct || 0) > 0.01 && Math.abs(almFila.dif) > 1.5) {
      nota.push("El almacenamiento del Mapa y el del boletín no concuerdan: son fuentes distintas (el Mapa lista proyectos por estado de avance y el boletín informa lo instalado). Se muestran las dos cifras tal cual.");
    }
    cont.append(el("details", { class: "ver-datos" }, el("summary", { text: "Conciliación del Mapa con el boletín (En Operación)" }),
      el("div", { class: "tabla-scroll" }, el("table", {}, el("caption", { class: "sr-only", text: "Mapa de proyectos frente al boletín de potencia instalada" }),
        el("thead", {}, el("tr", {}, ...["Categoría", "Mapa", "Boletín", "Diferencia", "Resultado"].map((h, i) => el("th", { scope: "col", class: i && i < 4 ? "num" : null, text: h })))),
        el("tbody", {}, ...filas.map((f) => el("tr", {}, ...f.map((v, i) => el(i ? "td" : "th", { class: i && i < 4 ? "num" : null, scope: i ? null : "row", text: v }))))))),
      ...nota.map((t) => el("p", { class: "nota", text: t }))));
  }

  // Almacenamiento (BESS) por tecnología asociada. Con el boletín (Tabla 3) la dona muestra lo
  // instalado: stand-alone + baterías dentro de solar, eólica e hidráulica. Sin esas cifras cae a
  // los proyectos del Mapa. Es una vista: no se suma de nuevo a la capacidad instalada.
  const COL_SA = () => colorTecnologia.get(Object.keys(CATEGORIAS).find(esAlmacenamiento) || "BESS") || "var(--acento)";
  const COLORES_ASOC = { solar: "var(--s4)", eolica: "var(--s1)", hidraulica: "var(--s7)" };

  function donaBess(cont, filas, total, titulo) {
    const segs = filas.map((f) => ({ nombre: f.nombre, valor: f.mw, color: f.color, rotuloValor: `${fmt0(f.mw)} MW` }));
    cont.append(el("div", { class: "dona-con-leyenda" },
      dona(segs, { titulo, centroValor: fmt0(total), centroRotulo: "MW de BESS" }),
      leyendaDona(filas.map((f) => ({ nombre: f.nombre, color: f.color,
        cifra: `${fmt0(f.mw)} MW · ${f.mwh != null ? fmt0(f.mwh) + " MWh · " : ""}${M.fmtPct(total ? f.mw / total : null)}` })))));
  }

  function filasBoletinBess(pot) {
    const aso = pot && pot.almacenamiento_asociado;
    const sa = pot && pot.por_tecnologia && pot.por_tecnologia.find((t) => t.clave === "almacenamiento");
    if (!aso || !sa || !positivo(sa.mw)) return null;
    const filas = [{ clave: "sa", nombre: "Stand-alone", mw: sa.mw, mwh: positivo(pot.almacenamiento_mwh) ? pot.almacenamiento_mwh : null, color: COL_SA() }];
    for (const [k, nombre] of [["solar", "Con solar"], ["eolica", "Con eólica"], ["hidraulica", "Con hidráulica"]]) {
      if (aso[k] && positivo(aso[k].mw)) filas.push({ clave: k, nombre, mw: aso[k].mw, mwh: aso[k].mwh, color: COLORES_ASOC[k] });
    }
    const suma = filas.reduce((a, f) => a + f.mw, 0);
    return { filas, total: aso.total && positivo(aso.total.mw) ? aso.total.mw : suma, totalMwh: aso.total && positivo(aso.total.mwh) ? aso.total.mwh : null, suma };
  }

  // MW del Mapa (En Operación) por grupo del boletín, para compararlo con la Tabla 3.
  function mapaPorGrupo() {
    const d = M.desgloseAlmacenamiento(M.filtrar(proyectos, { estados: ["En Operación"] }), CATEGORIAS);
    const g = { sa: 0, solar: 0, eolica: 0, hidraulica: 0, otras: 0 };
    for (const f of d.filas) {
      const k = f.standAlone ? "sa" : /solar|fotovolt/i.test(f.nombre) ? "solar" : /e[oó]lic/i.test(f.nombre) ? "eolica" : /hidr/i.test(f.nombre) ? "hidraulica" : "otras";
      g[k] += f.mw;
    }
    return { g, total: d.total.mw };
  }

  function dibujarDesgloseAlmacenamiento() {
    const cont = vaciar($("desglose-almacenamiento"));
    const pot = datos.matriz && datos.matriz.potencia;
    const bol = filasBoletinBess(pot);
    const ayuda = $("ayuda-desglose");
    if (bol) {
      ayuda.textContent = `Baterías instaladas según la Tabla 3 del boletín ACERA (${periodoLegible(pot.periodo)}).`;
      const asoc = bol.total - bol.filas[0].mw;
      cont.append(el("p", { class: "alm-titular" }, el("strong", { text: `${fmt0(bol.total)} MW` }),
        bol.totalMwh ? ` / ${fmt0(bol.totalMwh)} MWh de BESS instalado` : " de BESS instalado"));
      cont.append(el("p", { class: "alm-sub", text: `${M.fmtPct(bol.total ? asoc / bol.total : null)} va dentro de solar, eólica e hidráulica; solo ${M.fmtPct(bol.total ? bol.filas[0].mw / bol.total : null)} es stand-alone.` }));
      donaBess(cont, bol.filas, bol.total, "Almacenamiento (BESS) instalado por tecnología asociada, MW");
      const m = mapaPorGrupo();
      const dif = m.total - bol.total;
      if (Math.abs(dif) >= 1) {
        cont.append(el("p", { class: "nota", text: `Nota: el Mapa ACERA (En Operación) suma ${fmt0(m.total)} MW de BESS, ${dif < 0 ? "" : "+"}${fmt0(dif)} MW frente al boletín. Son fuentes distintas.` }));
      }
      const det = el("details", { class: "ver-datos" }, el("summary", { text: "Ver el Mapa por estado (incluye proyectos futuros)" }));
      const sub = el("div", { id: "desglose-mapa" });
      det.append(sub);
      cont.append(det);
      dibujarDesgloseMapa(sub);
      return;
    }
    ayuda.textContent = "Baterías del Mapa ACERA según estén solas o dentro de una planta solar, eólica, etc.";
    dibujarDesgloseMapa(cont);
  }

  // Vista del Mapa con estados propios (por defecto solo En Operación).
  function dibujarDesgloseMapa(cont) {
    const chips = el("div", { class: "chips", role: "group", "aria-label": "Estados incluidos en el desglose" });
    for (const e of datos.estados) {
      const b = el("button", { type: "button", class: "chip", "data-clave": "estado-alm:" + e,
        "aria-pressed": estado.estadosAlm.has(e) ? "true" : "false", text: e });
      b.addEventListener("click", () => {
        if (estado.estadosAlm.has(e)) estado.estadosAlm.delete(e); else estado.estadosAlm.add(e);
        render();
      });
      chips.append(b);
    }
    cont.append(chips);
    if (!estado.estadosAlm.size) { cont.append(mensaje("Elige al menos un estado.")); return; }
    const d = M.desgloseAlmacenamiento(M.filtrar(proyectos, { estados: [...estado.estadosAlm] }), CATEGORIAS);
    const lista = [...estado.estadosAlm].sort((x, y) => datos.estados.indexOf(x) - datos.estados.indexOf(y)).join(" + ");
    if (!d.filas.length) { cont.append(mensaje(`No hay almacenamiento en ${lista}.`)); return; }
    const sa = d.filas.find((f) => f.standAlone);
    const asocMw = d.total.mw - (sa ? sa.mw : 0);
    cont.append(el("p", { class: "alm-titular" }, el("strong", { text: `${fmt0(d.total.mw)} MW` }), " de BESS en el Mapa (los MWh vienen de la Tabla 3)"));
    cont.append(el("p", { class: "alm-sub", text: `${M.fmtPct(d.total.mw ? asocMw / d.total.mw : null)} va dentro de otras tecnologías (solar, eólica, etc.).` }));
    const colorDe = (f) => f.standAlone ? COL_SA() : (tieneColorPropio(colorTecnologia, f.nombre) ? colorTecnologia.get(f.nombre) : "var(--otros)");
    donaBess(cont, d.filas.map((f) => ({ nombre: f.standAlone ? "Stand-alone" : `Con ${f.nombre}`, mw: f.mw, mwh: null, color: colorDe(f) })),
      d.total.mw, "Almacenamiento (BESS) del Mapa por tecnología asociada, MW");
    cont.append(el("p", { class: "nota", text: `Mapa ACERA, estados: ${lista}.` }));
  }

  function dibujarGeneradoras(sel) {
    const cont = vaciar($("generadoras"));
    const porGrupo = new Map();
    for (const p of sel) {
      if (!positivo(p.mw) || esAlmacenamiento(p.tecnologia)) continue;
      const g0 = p.grupo || p.titular || "(sin titular)";
      if (!porGrupo.has(g0)) porGrupo.set(g0, { total: 0, tec: new Map(), sociedades: new Map() });
      const g = porGrupo.get(g0);
      g.total += p.mw;
      g.tec.set(p.tecnologia, (g.tec.get(p.tecnologia) || 0) + p.mw);
      const soc = p.titular || "(sin titular)";
      g.sociedades.set(soc, (g.sociedades.get(soc) || 0) + p.mw);
    }
    const top = [...porGrupo.entries()].sort((a, b) => b[1].total - a[1].total || a[0].localeCompare(b[0], "es")).slice(0, 10);
    if (sinEstados() || !top.length) {
      cont.append(mensaje(sinEstados() ? "Sin estados seleccionados." : "La selección no tiene MW de generación."));
      return;
    }
    const orden = [...colorTecnologia.keys()];
    const presentes = new Set();
    const filas = top.map(([grupo, g]) => ({
      nombre: grupo, total: g.total, textoValor: fmt0(g.total) + " MW", sociedades: g.sociedades,
      segmentos: [...g.tec.entries()].sort((a, b) => orden.indexOf(a[0]) - orden.indexOf(b[0])).map(([t, v]) => {
        presentes.add(t);
        return { nombre: t, valor: v, color: colorTecnologia.get(t), rotuloValor: fmt0(v) + " MW" };
      }),
    }));
    barrasHorizontales(cont, filas, "Generadoras por capacidad, MW por tecnología");
    cont.append(leyendaHorizontal(orden.filter((t) => presentes.has(t)).map((t) => ({ nombre: t, color: colorTecnologia.get(t) }))));
    const detalle = [];
    for (const f of filas) {
      detalle.push([f.nombre, fmt0(f.total), f.sociedades.size > 1 ? `${f.sociedades.size} sociedades` : ""]);
      if (f.sociedades.size > 1) {
        const ord = [...f.sociedades.entries()].sort((a, b) => b[1] - a[1]);
        for (const [soc, v] of ord.slice(0, 5)) detalle.push(["   " + soc, fmt0(v), ""]);
        if (ord.length > 5) detalle.push([`   y ${ord.length - 5} sociedades más`, fmt0(ord.slice(5).reduce((a, [, v]) => a + v, 0)), ""]);
      }
    }
    cont.append(tablaDatos("MW por generadora (grupo) y sociedad", ["Generadora / sociedad", "MW", "Sociedades"], detalle));
  }

  // Con datos internos la cifra mezcla fuentes públicas e internas: el rótulo lo dice.
  const FUENTE = datos.con_interno ? "con fuente pública o interna" : "con fuente pública";

  function textoCobertura(c, sustantivo) {
    return `${fmt0(c.proyectosConDato)} de ${fmt0(c.proyectosTotal)} proyectos con almacenamiento tienen ${sustantivo} identificado ${FUENTE}.`;
  }

  function dibujarProveedores(sel) {
    $("ayuda-proveedores").textContent = `MWh de almacenamiento por proveedor identificado ${FUENTE}.`;
    const cont = vaciar($("proveedores"));
    if (sinEstados()) { cont.append(mensaje("Sin estados seleccionados.")); return; }
    const c = M.cobertura(sel, "bateria");
    const lista = M.porProveedor(sel, "bateria");
    cont.append(el("div", { class: "cobertura" },
      el("span", { class: "pct", text: M.fmtPct(c.pctMwh) }),
      el("span", { class: "texto", text: "del MWh con proveedor identificado (cobertura)" })));
    cont.append(el("p", { class: "nota", text: textoCobertura(c, "proveedor") }));
    if (c.mwhDeducido > 0) {
      cont.append(el("p", { class: "nota", text: `de los cuales ${fmt0(c.mwhDeducido)} MWh con proveedor deducido o candidato (≈)` }));
    }
    if (datos.con_interno) {
      const mwhInterno = M.cobertura(sel.filter((p) => p.bateria && p.bateria.interno), "bateria").mwhConProveedor;
      if (mwhInterno > 0) {
        cont.append(el("p", { class: "nota", text: `La cobertura incluye ${fmt0(mwhInterno)} MWh de datos internos de BYD (marcados «interno» en la tabla), no públicos.` }));
      }
    }
    if (!(c.mwhTotal > 0)) {
      cont.append(mensaje("La selección no tiene proyectos con MWh de almacenamiento."));
      return;
    }
    if (!lista.length) {
      cont.append(mensaje(`Aún sin proveedores identificados: la investigación está pendiente. Los ${fmt0(c.mwhTotal)} MWh de la selección figuran como «sin identificar».`));
    }
    const segs = [];
    let otros = 0;
    for (const g of lista) {
      if (tieneColorPropio(colorProveedor, g.valor.toLowerCase())) {
        segs.push({ nombre: g.valor, valor: g.mwh, color: colorDeProveedor(g.valor), rotuloValor: fmt0(g.mwh) + " MWh" });
      } else otros += g.mwh;
    }
    if (otros > 0) segs.push({ nombre: "Otros proveedores", valor: otros, color: "var(--otros)", rotuloValor: fmt0(otros) + " MWh" });
    const sinId = Math.max(0, c.mwhTotal - c.mwhConProveedor);
    if (sinId > 0) segs.push({ nombre: "Sin identificar", valor: sinId, color: "var(--sin-id)", rotuloValor: fmt0(sinId) + " MWh" });
    const fila = el("div", { class: "dona-con-leyenda" });
    fila.append(dona(segs, { titulo: "Proveedores de baterías, MWh", centroValor: fmt0(c.mwhTotal), centroRotulo: "MWh en total" }));
    const items = lista.map((g) => ({ nombre: g.valor, color: colorDeProveedor(g.valor), cifra: `${fmt0(g.mwh)} MWh · ${M.fmtPct(g.mwh / c.mwhTotal)}` }));
    if (sinId > 0) items.push({ nombre: "Sin identificar", color: "var(--sin-id)", cifra: `${fmt0(sinId)} MWh · ${M.fmtPct(sinId / c.mwhTotal)}` });
    fila.append(leyendaDona(items));
    cont.append(fila);
    cont.append(el("p", { class: "nota-pie", text: "Cuentan los datos confirmados y los «deducidos» o «candidatos» (≈); no cuentan las inferencias (≈) ni los «sin dato público»." }));
    cont.append(tablaDatos("MWh por proveedor de baterías", ["Proveedor", "MWh", "Proyectos"],
      [...lista.map((g) => [g.valor, fmt0(g.mwh), fmt0(g.proyectos)]), ["Sin identificar", fmt0(sinId), SIN]]));
  }


  // --- Mayores proyectos de almacenamiento (por MWh), según los estados marcados -----------------
  const colorEstado = mapaColores(datos.estados || []);
  const TOP_BESS = 10;

  function dibujarTopBess(sel) {
    const cont = vaciar($("top-bess"));
    const lista = [...sel].filter((p) => positivo(p.mwh))
      .sort((a, b) => num(b.mwh) - num(a.mwh) || num(b.mw_alm) - num(a.mw_alm) || a.nombre.localeCompare(b.nombre, "es"));
    const top = lista.slice(0, TOP_BESS);
    $("ayuda-top-bess").textContent = `Los ${TOP_BESS} proyectos con más MWh de baterías entre los estados marcados. Cambia al marcar o quitar estados.`;
    if (sinEstados() || !top.length) {
      cont.append(mensaje(sinEstados() ? "Sin estados seleccionados." : "La selección no tiene proyectos con MWh de almacenamiento."));
      return;
    }
    const estadosVistos = new Set();
    const filas = top.map((p, i) => {
      estadosVistos.add(p.estado);
      return { nombre: `${i + 1}. ${p.nombre}`, total: p.mwh, textoValor: `${fmt0(p.mwh)} MWh`,
        segmentos: [{ nombre: p.estado, valor: p.mwh, color: colorEstado.get(p.estado) || "var(--otros)",
          rotuloValor: `${fmt0(p.mwh)} MWh${positivo(p.mw_alm) ? ` · ${fmt0(p.mw_alm)} MW` : ""} · ${p.estado}` }] };
    });
    barrasHorizontales(cont, filas, "Mayores proyectos de almacenamiento, MWh");
    cont.append(leyendaHorizontal([...datos.estados].filter((e) => estadosVistos.has(e))
      .map((e) => ({ nombre: e, color: colorEstado.get(e) || "var(--otros)" }))));
    const total = lista.reduce((a, p) => a + p.mwh, 0);
    const suma = top.reduce((a, p) => a + p.mwh, 0);
    cont.append(el("p", { class: "nota", text: `Los ${fmt0(top.length)} proyectos suman ${fmt0(suma)} MWh, ${M.fmtPct(total ? suma / total : null)} de los ${fmt0(total)} MWh de la selección. Los proyectos sin MWh informado no se ordenan (no se estiman).` }));
    cont.append(tablaDatos("Mayores proyectos de almacenamiento", ["Proyecto", "MWh", "MW almac.", "Estado"],
      top.map((p) => [p.nombre, fmt0(p.mwh), positivo(p.mw_alm) ? fmt0(p.mw_alm) : SIN, p.estado])));
  }

  function dibujarEpc(sel) {
    const selector = vaciar($("selector-constructora"));
    for (const [campo, rotulo] of [["epc", "EPC"], ["bop", "BoP"]]) {
      const b = el("button", { type: "button", class: "chip", "data-clave": "constructora:" + campo, "aria-pressed": estado.constructora === campo ? "true" : "false", text: rotulo });
      b.addEventListener("click", () => { estado.constructora = campo; render(); });
      selector.append(b);
    }
    const cont = vaciar($("epc"));
    if (sinEstados()) { cont.append(mensaje("Sin estados seleccionados.")); return; }
    const campo = estado.constructora;
    const c = M.cobertura(sel, campo);
    const lista = M.porProveedor(sel, campo);
    cont.append(el("div", { class: "cobertura" },
      el("span", { class: "pct", text: fmt0(c.proyectosConDato) }),
      el("span", { class: "texto", text: `${c.proyectosConDato === 1 ? "proyecto" : "proyectos"} con constructora identificada, de ${fmt0(c.proyectosTotal)} con almacenamiento` })));
    if (c.mwhDeducido > 0) {
      cont.append(el("p", { class: "nota", text: `de los cuales ${fmt0(c.mwhDeducido)} MWh con constructora deducida o candidata (≈)` }));
    }
    if (!lista.length) {
      cont.append(mensaje(c.proyectosTotal ? "Aún sin constructoras identificadas: la investigación está pendiente."
        : "La selección no tiene proyectos con almacenamiento."));
      return;
    }
    const filas = lista.slice(0, 10).map((g) => ({
      nombre: g.valor, total: g.mwh, textoValor: `${fmt0(g.mwh)} MWh · ${fmt0(g.proyectos)} proy.`,
      segmentos: [{ nombre: g.valor, valor: g.mwh, color: "var(--s1)", rotuloValor: fmt0(g.mwh) + " MWh" }],
    }));
    barrasHorizontales(cont, filas, `Constructoras ${campo === "epc" ? "EPC" : "BoP"} por MWh`);
    cont.append(el("p", { class: "nota-pie", text: "Las barras suman el MWh de los proyectos con MWh informado." }));
    cont.append(tablaDatos("Constructoras", ["Constructora", "MWh", "Proyectos"], lista.map((g) => [g.valor, fmt0(g.mwh), fmt0(g.proyectos)])));
  }

  function periodoLegible(periodo) {
    const m = /^(\d{4})-(\d{2})$/.exec(String(periodo || ""));
    return m && +m[2] >= 1 && +m[2] <= 12 ? `${MESES[+m[2] - 1]} ${m[1]}` : String(periodo || "");
  }

  // Línea pequeña con la generación BESS del boletín (GWh y % de la electricidad del mes), si existe.
  function lineaGeneracionBess(mz) {
    if (!mz || typeof mz.gwh !== "number" || typeof mz.pct !== "number") return null;
    const cuando = mz.periodo ? ` en ${periodoLegible(mz.periodo)}` : "";
    return el("p", { class: "nota matriz-bess", text: `Generación BESS${cuando}: ${M.fmt(mz.gwh)} GWh, ${M.fmtNum(mz.pct, 1)} % de la electricidad generada en el mes.` });
  }

  function potenciaValida(pot) {
    return !!pot && positivo(pot.total_mw) && Array.isArray(pot.por_tecnologia) && pot.por_tecnologia.length > 0
      && pot.por_tecnologia.every((t) => t && (positivo(t.mw) || t.mw === 0) && typeof t.pct === "number");
  }


  // --- Capacidad instalada por tecnología (Tabla 3 del boletín, solo operación) ---------------
  // Independiente de los estados: el boletín solo informa lo instalado. Un gráfico (total o detalle
  // de una categoría) y una tabla. El BESS no es categoría: va como nota en solar, eólica e
  // hidráulica (ya está dentro de sus MW) y el stand-alone aparte.
  const COLORES_CAP = { solar: "var(--s4)", termica: "var(--s7)", hidraulica: "var(--s1)", eolica: "var(--s3)", otras_ernc: "var(--s6)" };

  function notaBess(b) {
    return b ? `incluye ${fmt0(b.mw)} MW / ${fmt0(b.mwh)} MWh de BESS` : null;
  }

  // Fila de la leyenda: muestra de color, nombre, cifra y, si hay detalle, «Ver detalle ›».
  function filaLeyendaCap(nombre, mw, pct, color, nota, conDetalle) {
    const m = el("span", { class: "muestra", "aria-hidden": "true" });
    m.style.background = color;
    const cont = el("span", { class: "cap-contenido" }, m,
      el("span", { class: "cap-nombre", text: nombre }),
      el("span", { class: "cap-cifra", text: `${fmt0(mw)} MW · ${M.fmtPct(pct)}` }));
    if (nota) cont.append(el("span", { class: "cap-nota", text: nota }));
    if (conDetalle === null) return [cont, null]; // vista de detalle: sin «Ver detalle»
    return [cont, el("span", { class: "cap-mas" + (conDetalle ? "" : " cap-espacio"), "aria-hidden": "true", text: "Ver detalle ›" })];
  }

  function tortaCap(segs, titulo) {
    return el("div", { class: "cap-torta" }, dona(segs, { titulo, torta: true, lado: 220 }));
  }

  function dibujarCapacidadGrafico(cont, pot, cap) {
    const abierta = cap.categorias.find((c) => c.clave === estado.capacidad);
    if (!abierta) {
      estado.capacidad = null;
      cont.append(el("p", { class: "cap-total" }, el("strong", { text: `${M.fmtNum(pot.total_mw / 1000, 1)} GW` }),
        ` de capacidad instalada (${fmt0(pot.total_mw)} MW)`));
      const color = (c) => COLORES_CAP[c.clave] || "var(--otros)";
      const abrir = (c) => (c.detalle.length ? () => abrirCapacidad(c.clave) : null);
      const sa = cap.standalone;
      const colorSa = "var(--s2)";
      const notaSa = `${fmt0(sa.mw)} MW${positivo(sa.mwh) ? ` / ${fmt0(sa.mwh)} MWh` : ""} de baterías stand-alone`;
      cont.append(tortaCap([...cap.categorias.map((c) => ({
        clave: "cap-torta:" + c.clave, nombre: c.nombre, valor: c.mw, pct: c.pct, color: color(c),
        rotuloValor: fmt0(c.mw) + " MW", alPulsar: abrir(c) })),
        { nombre: "Almacenamiento stand-alone", valor: sa.mw, pct: sa.pct, color: colorSa, rotuloValor: fmt0(sa.mw) + " MW" }],
        "Capacidad instalada por tecnología, MW"));
      const lista = el("ul", { class: "cap-lista" });
      for (const c of cap.categorias) {
        const [cuerpo, mas] = filaLeyendaCap(c.nombre, c.mw, c.pct, color(c), notaBess(c.bess), c.detalle.length > 0);
        if (c.detalle.length) {
          const b = el("button", { type: "button", class: "cap-fila cap-boton", "data-clave": "cap:" + c.clave,
            "aria-label": `${c.nombre}, ${fmt0(c.mw)} MW, ${M.fmtPct(c.pct)}. Ver detalle` }, cuerpo, mas);
          b.addEventListener("click", () => abrirCapacidad(c.clave));
          lista.append(el("li", {}, b));
        } else {
          lista.append(el("li", {}, el("div", { class: "cap-fila" }, cuerpo, mas)));
        }
      }
      const [cuerpoSa, masSa] = filaLeyendaCap("Almacenamiento stand-alone", sa.mw, sa.pct, colorSa, notaSa, false);
      lista.append(el("li", {}, el("div", { class: "cap-fila" }, cuerpoSa, masSa)));
      cont.append(lista);
      return;
    }
    const volver = el("button", { type: "button", class: "cap-volver", "data-clave": "cap:volver", text: "‹ Todas las tecnologías" });
    volver.addEventListener("click", cerrarCapacidad);
    cont.append(volver,
      el("p", { class: "cap-total" }, el("strong", { text: abierta.nombre }), ` ${fmt0(abierta.mw)} MW · ${M.fmtPct(abierta.pct)} del total`));
    // el detalle usa la paleta categórica: tonos de un solo color no se distinguen con 6 o 7 porciones
    const colores = abierta.detalle.map((_, i) => `var(--s${(i % SLOTS) + 1})`);
    cont.append(tortaCap(abierta.detalle.map((d, i) => ({ nombre: d.nombre, valor: d.mw, color: colores[i], rotuloValor: fmt0(d.mw) + " MW" })),
      `${abierta.nombre}: detalle por tipo, MW`));
    cont.append(el("ul", { class: "cap-lista" }, ...abierta.detalle.map((d, i) => {
      const [cuerpo, mas] = filaLeyendaCap(d.nombre, d.mw, abierta.mw ? d.mw / abierta.mw : null, colores[i], null, null);
      return el("li", {}, el("div", { class: "cap-fila" }, cuerpo, mas));
    })));
    cont.append(el("p", { class: "nota", text: "Los porcentajes de esta vista son sobre la categoría." }));
    const nb = notaBess(abierta.bess);
    if (nb) cont.append(el("p", { class: "cap-aparte", text: `Esta categoría ${nb}; ya está contado en sus MW.` }));
  }

  function dibujarCapacidadTabla(cont, pot, cap) {
    const filas = [];
    const fila = (cls, c, bess) => el("tr", { class: cls },
      el(cls.includes("sub") ? "td" : "th", { scope: cls.includes("sub") ? null : "row", class: "cap-t-nombre", text: c[0] }),
      el("td", { class: "num", text: c[1] }), el("td", { class: "num", text: c[2] }), el("td", { class: "cap-t-bess", text: bess || "" }));
    for (const c of cap.categorias) {
      const sel = estado.capacidad === c.clave ? " cap-sel" : "";
      filas.push(fila("cap-cat" + sel, [c.nombre, fmt0(c.mw), M.fmtPct(c.pct)], c.bess ? `${fmt0(c.bess.mw)} MW / ${fmt0(c.bess.mwh)} MWh` : ""));
      for (const d of c.detalle) filas.push(fila("cap-sub" + sel, [d.nombre, fmt0(d.mw), M.fmtPct(d.pct)], ""));
    }
    const sa = cap.standalone;
    filas.push(fila("cap-cat cap-aparte-fila", ["Almacenamiento stand-alone", fmt0(sa.mw), M.fmtPct(sa.pct)],
      positivo(sa.mwh) ? `${fmt0(sa.mw)} MW / ${fmt0(sa.mwh)} MWh` : `${fmt0(sa.mw)} MW`));
    filas.push(fila("cap-total-fila", ["Total general", fmt0(pot.total_mw), "100,0 %"], ""));
    const tabla = (el("table", { class: "tabla-capacidad" }, el("caption", { class: "sr-only", text: "Capacidad instalada por tecnología, Tabla 3 del boletín ACERA" }),
      el("thead", {}, el("tr", {}, ...["Tecnología", "MW", "% del total", "BESS incluido (MW / MWh)"].map((h, i) =>
        el("th", { scope: "col", class: i === 1 || i === 2 ? "num" : null, text: h })))),
      el("tbody", {}, ...filas)));
    cont.append(el("details", { class: "ver-datos cap-desglose" }, el("summary", { text: "Ver desglose completo (tabla)" }), el("div", { class: "tabla-scroll" }, tabla)));
  }

  function dibujarCapacidad() {
    const clave = document.activeElement && document.activeElement.getAttribute("data-clave");
    const graf = vaciar($("capacidad-grafico"));
    const tabla = vaciar($("capacidad-tabla"));
    const pot = datos.matriz && datos.matriz.potencia;
    const cap = potenciaValida(pot) ? pot.capacidad : null;
    if (!cap || !Array.isArray(cap.categorias) || !cap.categorias.length) {
      $("ayuda-capacidad").textContent = "";
      graf.append(mensaje("sin dato: falta el desglose de la Tabla 3 del boletín mensual de ACERA."));
      $("capacidad-nota").textContent = "";
      return;
    }
    $("ayuda-capacidad").textContent = `Centrales en operación según la Tabla 3 del boletín ACERA de ${periodoLegible(pot.periodo)}. `
      + "No depende de los filtros de estado de más abajo.";
    dibujarCapacidadGrafico(graf, pot, cap);
    dibujarCapacidadTabla(tabla, pot, cap);
    $("capacidad-nota").textContent = "Otras ERNC = ERNC menos solar y eólica, más eólica + H2. El BESS asociado ya está dentro de los MW de su tecnología; el stand-alone es la única batería que suma aparte. "
      + "Las filas pueden diferir en 1–2 MW del total por redondeo del boletín.";
    if (clave) {
      const nodo = [...document.querySelectorAll("[data-clave]")].find((n) => n.getAttribute("data-clave") === clave);
      if (nodo) nodo.focus({ preventScroll: true });
    }
  }

  // Al abrir una categoría el foco pasa a «Todas las tecnologías»; al volver, a la categoría que se cerró.
  function abrirCapacidad(clave) {
    estado.capacidad = clave;
    dibujarCapacidad();
    const v = document.querySelector('[data-clave="cap:volver"]');
    if (v) v.focus({ preventScroll: true });
  }
  function cerrarCapacidad() {
    const previa = estado.capacidad;
    estado.capacidad = null;
    dibujarCapacidad();
    const b = document.querySelector(`[data-clave="cap:${previa}"]`);
    if (b) b.focus({ preventScroll: true });
  }

  function celdaNumero(x, faltaComoSinDato) {
    if (positivo(x) || x === 0) return el("td", { class: "num", text: M.fmt(x) });
    return faltaComoSinDato ? el("td", { class: "num sin-dato", text: "sin dato" }) : el("td", { class: "num", text: SIN });
  }

  // MWh de la tabla; si el valor se corrigió respecto al mapa, "†" pegado (solo display) y la nota
  // como title. La nota entra por setAttribute/textContent, nunca como HTML.
  function celdaMwh(p) {
    const td = celdaNumero(p.mwh, positivo(p.mw_alm));
    const nota = M.notaCorreccion(p);
    if (nota && positivo(p.mwh)) {
      td.setAttribute("title", nota);
      td.append(el("span", { class: "marca-corregido", text: "†", "aria-label": "capacidad corregida respecto al mapa" }));
    }
    return td;
  }

  function proveedorEn(d, prefijo) {
    const span = el("span", { class: "celda-prov" });
    if (prefijo) span.append(prefijo + ": ");
    if (d.estado === "sin_dato") span.append(el("span", { class: "sin-dato", text: "sin dato público" }));
    else span.append(d.valor || SIN, insignia(d));
    return span;
  }

  function celdaProveedor(d) {
    return d ? el("td", {}, proveedorEn(d)) : el("td", { text: SIN });
  }

  function celdaConstructora(p) {
    const td = el("td");
    if (!p.epc && !p.bop) td.textContent = SIN;
    if (p.epc) td.append(proveedorEn(p.epc, "EPC"));
    if (p.bop) td.append(proveedorEn(p.bop, "BoP"));
    return td;
  }

  function dibujarTabla() {
    const filas = M.filtrar(proyectos, { estados: [...estado.estados], busqueda: estado.busqueda })
      .sort((a, b) => num(b.mwh) - num(a.mwh) || num(b.mw) - num(a.mw) || a.nombre.localeCompare(b.nombre, "es"));
    const tbody = vaciar($("tabla").tBodies[0]);
    const visibles = filas.slice(0, estado.limite);
    for (const p of visibles) {
      tbody.append(el("tr", {},
        el("td", { class: "proyecto", text: p.nombre }), el("td", { text: p.estado }), el("td", { text: p.tecnologia }),
        celdaNumero(p.mw), celdaNumero(p.mw_alm), celdaMwh(p),
        el("td", { text: p.titular || SIN }), celdaProveedor(p.bateria), celdaConstructora(p), el("td", { text: p.region || SIN })));
    }
    if (!visibles.length) {
      tbody.append(el("tr", {}, el("td", { colspan: 10, class: "sin-dato",
        text: sinEstados() ? "Sin estados seleccionados." : "Ningún proyecto coincide con la búsqueda." })));
    }
    $("conteo-tabla").textContent = `Mostrando ${fmt0(visibles.length)} de ${fmt0(filas.length)} proyectos`;
    $("mostrar-mas").hidden = filas.length <= estado.limite;
    $("pie-tabla").hidden = !visibles.some((p) => p.corregido && positivo(p.mwh));
  }

  function dibujarPie() {
    const fuentes = ["ACERA, mapa de proyectos"];
    if (datos.matriz) fuentes.push("boletín mensual de ACERA");
    $("pie-fuente").textContent = `Datos generados el ${String(datos.generado).split("-").reverse().join("-")} · Fuente: ${fuentes.join("; ")}.`;
    const clases = [["oficial", "documento oficial"], ["empresa", "sitio o comunicado de la empresa"], ["prensa", "prensa"],
      ["deducido", "deducido del titular de una nota; cuenta en la cobertura"],
      ["candidato", "candidato por orden de la dueña, pendiente de revisión; cuenta en la cobertura"],
      ["inferencia", "inferido de otras fuentes; no cuenta en la cobertura"]];
    if (datos.con_interno) clases.push(["interno", "dato interno de BYD, no público"]);
    const cont = vaciar($("leyenda-fuentes"));
    cont.append(el("span", { text: "Fuentes:" }));
    for (const [tipo, desc] of clases) {
      cont.append(el("span", {}, el("span", { class: `insignia ${tipo}`, text: tipo }), " " + desc));
    }
  }

  // Mapa: lo dibuja mapa.js; aquí se le pasan los colores de tecnología y el tooltip de la página.
  const TAMANOS_MW = [10, 100, 500];

  function listaRegiones(resumen) {
    const max = Math.max(0, ...[...resumen.values()].map((r) => r.mwh));
    return el("ul", { class: "regiones-lista" }, ...[...resumen.entries()].map(([nombre, r]) => {
      const barra = el("span", { class: "barra", "aria-hidden": "true" });
      if (r.mwh > 0 && max > 0) barra.append(el("i", { style: `width:${Math.max(1, (r.mwh / max) * 100).toFixed(1)}%` }));
      return el("li", {}, el("span", { class: "nombre", text: nombre }), barra,
        el("span", { class: "cifra", text: r.mwh > 0 ? `${fmt0(r.mwh)} MWh` : SIN }));
    }));
  }

  const MODOS_MAPA = [["todos", "Todos"], ["solo", "Solo generación"], ["con", "Generación + BESS"]];
  function chipsMapa(id, opciones, actual, conteo, alElegir) {
    const cont = vaciar($(id));
    for (const [k, nombre] of opciones) {
      const n = conteo ? ` (${fmt0(conteo(k))})` : "";
      const b = el("button", { type: "button", class: "chip", "data-clave": `${id}:${k}`, "aria-pressed": actual === k ? "true" : "false" }, nombre + n);
      b.addEventListener("click", () => { alElegir(k); render(); });
      cont.append(b);
    }
  }

  function dibujarMapa(base) {
    const seccion = $("mapa-seccion");
    $("pie-mapa").hidden = true;
    if (!datosRegiones) { seccion.hidden = true; return; }
    seccion.hidden = false;
    const bessFam = estado.mapaFamilia === "bess";
    chipsMapa("mapa-tec", [["todas", "Todas"], ...M.FAMILIAS], estado.mapaFamilia,
      (k) => M.filtrarMapa(base, k, "todos").filter((p) => !M.esBessDePlanta(p)).length, (k) => { estado.mapaFamilia = k; });
    chipsMapa("mapa-modo", MODOS_MAPA, bessFam ? "todos" : estado.mapaModo,
      bessFam ? null : (k) => M.filtrarMapa(base, estado.mapaFamilia, k).filter((p) => !M.esBessDePlanta(p)).length,
      (k) => { estado.mapaModo = k; });
    for (const b of $("mapa-modo").children) b.disabled = bessFam;
    const sel = M.filtrarMapa(base, estado.mapaFamilia, estado.mapaModo);
    const res = MAPA.dibujar($("mapa"), sel, datosRegiones, {
      color: (p) => colorTecnologia.get(M.esBessDePlanta(p) ? p.tec_asociada : p.tecnologia) || "var(--otros)",
      sinPunto: M.esBessDePlanta, // el BESS de una planta va con ella
      clase: (p) => (p.con_bess ? "con-bess" : ""),
      enlazar: conTooltip, fmt: M.fmt,
    });
    if (!res) { seccion.hidden = true; return; }
    $("pie-mapa").textContent = "Límites regionales: Natural Earth (dominio público), simplificados. " +
      "La posición de cada proyecto dentro de su región es referencial.";
    $("pie-mapa").hidden = false;
    res.svg.setAttribute("aria-label", `Mapa de Chile con ${fmt0(res.dibujados)} ${res.dibujados === 1 ? "proyecto ubicado" : "proyectos ubicados"} ` +
      "de forma referencial dentro de su región. Las cifras por región están en la lista y en la tabla de datos.");

    const resumen = MAPA.resumenPorRegion(sel, datosRegiones);
    const lista = vaciar($("mapa-regiones"));
    lista.append(listaRegiones(resumen));
    lista.append(tablaDatos("Proyectos y almacenamiento por región", ["Región", "Proyectos", "MW", "MW almac.", "MWh"],
      [...resumen.entries()].map(([n, r]) => [n, fmt0(r.proyectos), fmt0(r.mw), fmt0(r.mwAlm), fmt0(r.mwh)])));

    const presentes = new Set(sel.filter((p) => !M.esBessDePlanta(p)).map((p) => p.tecnologia));
    const items = [...colorTecnologia.keys()].filter((t) => presentes.has(t) && tieneColorPropio(colorTecnologia, t))
      .map((t) => ({ nombre: t === "BESS" ? "BESS stand-alone" : t, color: colorTecnologia.get(t) }));
    if ([...presentes].some((t) => !tieneColorPropio(colorTecnologia, t))) items.push({ nombre: "Otras tecnologías", color: "var(--otros)" });
    const leyenda = vaciar($("mapa-leyenda"));
    if (items.length) leyenda.append(leyendaHorizontal(items));

    const cajaTamanos = vaciar($("mapa-tamanos"));
    cajaTamanos.append(el("span", { class: "nota", text: "Tamaño del círculo:" }),
      MAPA.leyendaTamanos(TAMANOS_MW, MAPA.escala(res.svg, datosRegiones), M.fmt));

    $("mapa-aviso").textContent = res.sinRegion
      ? `${fmt0(res.sinRegion)} ${res.sinRegion === 1 ? "proyecto" : "proyectos"} sin región reconocida no se ${res.sinRegion === 1 ? "dibuja" : "dibujan"} en el mapa.` : "";
  }

  // --- pestañas -------------------------------------------------------------------------------
  const PESTANAS = ["capacidad", "proyectos", "proveedores", "mapa"];
  const botonesPestana = () => [...document.querySelectorAll("[data-pestana]")];

  function mostrarPestana() {
    for (const b of botonesPestana()) {
      const activa = b.getAttribute("data-pestana") === estado.pestana;
      b.setAttribute("aria-selected", activa ? "true" : "false");
      b.setAttribute("tabindex", activa ? "0" : "-1");
      b.classList.toggle("pestana-activa", activa);
      $("panel-" + b.getAttribute("data-pestana")).hidden = !activa;
    }
    $("barra-estado").hidden = estado.pestana === "capacidad";
  }

  function irAPestana(nombre, { foco, historia } = {}) {
    if (!PESTANAS.includes(nombre)) return;
    estado.pestana = nombre;
    if (historia !== false) { try { history.replaceState(null, "", "#" + nombre); } catch (e) { /* file:// u otro */ } }
    mostrarPestana(); // primero se muestra el panel: los gráficos miden su ancho al dibujarse
    render();
    if (foco) { const b = document.querySelector(`[data-pestana="${nombre}"]`); if (b) b.focus({ preventScroll: true }); }
  }

  for (const b of botonesPestana()) {
    b.addEventListener("click", () => irAPestana(b.getAttribute("data-pestana")));
    b.addEventListener("keydown", (e) => {
      const i = PESTANAS.indexOf(b.getAttribute("data-pestana"));
      const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (e.key === "Home" || e.key === "End") { e.preventDefault(); irAPestana(PESTANAS[e.key === "Home" ? 0 : PESTANAS.length - 1], { foco: true }); }
      else if (d) { e.preventDefault(); irAPestana(PESTANAS[(i + d + PESTANAS.length) % PESTANAS.length], { foco: true }); }
    });
  }
  window.addEventListener("hashchange", () => {
    const n = location.hash.slice(1);
    if (PESTANAS.includes(n) && n !== estado.pestana) irAPestana(n, { historia: false });
  });

  // --- entrada ------------------------------------------------------------------------------
  // render() reconstruye los controles: el foco se devuelve al nodo con la misma data-clave.
  // Solo se dibuja la pestaña visible (los gráficos miden su ancho, y oculto no tienen).
  function render() {
    const clave = document.activeElement && document.activeElement.getAttribute("data-clave");
    const sel = seleccion();
    const p = estado.pestana;
    if (p === "capacidad") {
      dibujarCapacidad();
      dibujarDesgloseAlmacenamiento();
      const genBess = lineaGeneracionBess(datos.matriz);
      if (genBess) $("desglose-almacenamiento").append(genBess);
      dibujarConciliacion();
    } else {
      dibujarEstados();
      dibujarTarjetas(sel);
    }
    if (p === "proyectos") { dibujarTopBess(sel); dibujarGeneradoras(sel); dibujarTabla(); }
    if (p === "proveedores") { dibujarProveedores(sel); dibujarEpc(sel); }
    if (p === "mapa") dibujarMapa(sel);
    if (clave) {
      const nodo = [...document.querySelectorAll("[data-clave]")].find((n) => n.getAttribute("data-clave") === clave);
      if (nodo) nodo.focus({ preventScroll: true });
    }
  }

  $("busqueda").addEventListener("input", (e) => {
    estado.busqueda = e.target.value;
    estado.limite = POR_PAGINA;
    dibujarTabla();
  });
  $("mostrar-mas").addEventListener("click", () => { estado.limite += POR_PAGINA; dibujarTabla(); });
  let espera = null;
  let anchoPrevio = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === anchoPrevio) return;
    anchoPrevio = window.innerWidth;
    clearTimeout(espera);
    espera = setTimeout(render, 150);
  });

  dibujarPie();
  const inicial = location.hash.slice(1);
  if (PESTANAS.includes(inicial)) estado.pestana = inicial;
  mostrarPestana();
  render();
})();
