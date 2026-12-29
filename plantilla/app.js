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
    tecnologia: null,
    busqueda: "",
    limite: POR_PAGINA,
    constructora: "epc",
    estadosAlm: new Set(["En Operación"]), // estados propios del desglose de almacenamiento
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
  function dona(segmentos, { titulo, centroValor, centroRotulo }) {
    const T = 184, c = T / 2, r1 = 88, r0 = 60;
    const s = svg("svg", { class: "dona", width: T, height: T, viewBox: `0 0 ${T} ${T}`, role: "group", "aria-label": titulo });
    const total = segmentos.reduce((a, g) => a + g.valor, 0);
    let a = 0;
    for (const g of segmentos) {
      if (!(g.valor > 0) || !(total > 0)) continue;
      const frac = g.valor / total;
      const partes = frac > 0.999 ? [[a, a + Math.PI], [a + Math.PI, a + 2 * Math.PI]] : [[a, a + frac * 2 * Math.PI]];
      const grupo = svg("g", { class: "marca" });
      for (const [i, f] of partes) grupo.append(svg("path", { d: arco(c, c, r0, r1, i, f), fill: g.color, class: g.atenuado ? "atenuado" : null }));
      const rotulo = `${g.nombre}: ${g.rotuloValor} (${M.fmtPct(frac)})`;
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
      conTooltip(grupo, `${g.rotuloValor} · ${M.fmtPct(frac)}`, g.nombre);
      s.append(grupo);
      a += frac * 2 * Math.PI;
    }
    s.append(svg("text", { x: c, y: c + 4, "text-anchor": "middle", class: "centro-valor", text: centroValor }));
    s.append(svg("text", { x: c, y: c + 22, "text-anchor": "middle", class: "centro-rotulo", text: centroRotulo }));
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
  const seleccionBase = () => M.filtrar(proyectos, { estados: [...estado.estados] });
  const seleccion = () => M.filtrar(proyectos, { estados: [...estado.estados], tecnologia: estado.tecnologia });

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
    const fila = $("filtro-tecnologia");
    fila.hidden = !estado.tecnologia;
    $("quitar-tecnologia").textContent = estado.tecnologia || "";
    $("quitar-tecnologia").setAttribute("aria-label", `Quitar filtro de tecnología ${estado.tecnologia || ""}`);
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

  function alternarTecnologia(t) {
    estado.tecnologia = estado.tecnologia === t ? null : t;
    estado.limite = POR_PAGINA;
    render();
  }

  const CATEGORIAS = datos.categorias_boletin || {};
  const esAlmacenamiento = (t) => CATEGORIAS[t] === "almacenamiento";

  function dibujarDonaTecnologia(base) {
    const cont = vaciar($("dona-tecnologia"));
    cont.parentNode.querySelectorAll("details").forEach((d) => d.remove());
    // El almacenamiento (BESS) no es generación: sale del donut y se muestra aparte, en MW y MWh.
    const pares = sumarPor(base.filter((p) => !esAlmacenamiento(p.tecnologia)), (p) => p.tecnologia, (p) => num(p.mw)).filter(([, v]) => v > 0);
    const total = pares.reduce((a, [, v]) => a + v, 0);
    const alm = base.filter((p) => esAlmacenamiento(p.tecnologia));
    const nombreAlm = (alm[0] && alm[0].tecnologia) || Object.keys(CATEGORIAS).find(esAlmacenamiento) || "BESS";
    const lineaAlm = () => {
      const mw = alm.reduce((a, p) => a + num(p.mw_alm), 0);
      const mwh = alm.reduce((a, p) => a + num(p.mwh), 0);
      if (!alm.length) return null;
      const b = el("button", { type: "button", class: "chip-almacenamiento", "aria-pressed": String(estado.tecnologia === nombreAlm),
        "aria-label": `${nombreAlm}, almacenamiento aparte: ${fmt0(mw)} MW y ${fmt0(mwh)} MWh. Filtrar por esta tecnología`,
        text: `${nombreAlm} (almacenamiento, aparte): ${fmt0(mw)} MW · ${fmt0(mwh)} MWh` });
      b.addEventListener("click", () => alternarTecnologia(nombreAlm));
      return b;
    };
    if (sinEstados() || !(total > 0)) {
      cont.append(mensaje(sinEstados() ? "Sin estados seleccionados."
        : esAlmacenamiento(estado.tecnologia) ? "El almacenamiento no suma MW de generación." : "La selección no tiene MW de generación."));
      const l = lineaAlm(); if (l) cont.append(l);
      return;
    }
    const propios = pares.filter(([t]) => tieneColorPropio(colorTecnologia, t));
    const resto = pares.filter(([t]) => !tieneColorPropio(colorTecnologia, t));
    const segs = propios.map(([t, v]) => ({
      clave: "tec:" + t, nombre: t, valor: v, color: colorTecnologia.get(t), rotuloValor: fmt0(v) + " MW",
      atenuado: estado.tecnologia && estado.tecnologia !== t, alPulsar: () => alternarTecnologia(t),
    }));
    const vResto = resto.reduce((a, [, v]) => a + v, 0);
    if (vResto > 0) {
      segs.push({ nombre: "Otras tecnologías", valor: vResto, color: "var(--otros)", rotuloValor: fmt0(vResto) + " MW",
        atenuado: estado.tecnologia && !resto.some(([t]) => t === estado.tecnologia) });
    }
    const sel = estado.tecnologia ? pares.find(([t]) => t === estado.tecnologia) : null;
    cont.append(dona(segs, {
      titulo: "Participación por tecnología, MW de generación",
      centroValor: sel ? M.fmtPct(sel[1] / total) : fmt0(total),
      centroRotulo: sel ? "de los MW" : "MW en total",
    }));
    cont.append(leyendaDona(pares.map(([t, v]) => ({
      clave: "leyenda-tec:" + t, nombre: t, color: colorTecnologia.get(t), cifra: `${fmt0(v)} MW · ${M.fmtPct(v / total)}`,
      pulsado: estado.tecnologia === t, alPulsar: () => alternarTecnologia(t),
    }))));
    const l = lineaAlm(); if (l) cont.append(l);
    cont.after(tablaDatos("MW de generación por tecnología", ["Tecnología", "MW", "%"],
      pares.map(([t, v]) => [t, fmt0(v), M.fmtPct(v / total)])));
  }

  // Qué significa cada número del gráfico y de la tabla de conciliación (texto fijo, sin datos).
  function dibujarExplicacion() {
    const cont = vaciar($("explicacion-tecnologia"));
    const li = (t, d) => el("li", {}, el("strong", { text: t + ": " }), d);
    cont.append(el("details", { class: "ver-datos" }, el("summary", { text: "Qué significa cada número" }),
      el("ul", { class: "explicacion" },
        li("Centro del gráfico", "suma de la potencia (MW) de generación de los proyectos del Mapa ACERA que están en los estados marcados arriba. No incluye almacenamiento."),
        li("% de cada tecnología", "MW de esa tecnología dividido por el total del centro. Con el filtro por defecto suma En Operación y En Pruebas; el boletín solo mide lo instalado."),
        li("Línea de almacenamiento (BESS)", "potencia (MW) y energía (MWh) de los proyectos de baterías. Va aparte porque un BESS no genera: no entra en el total ni en los porcentajes. El almacenamiento acoplado a una planta solar se cuenta en su propia fila de la conciliación."),
        li("Tarjeta «Matriz de capacidad instalada»", "potencia instalada de todo el sistema según el boletín mensual de ACERA, incluyendo centrales térmicas e hidroeléctricas grandes que el Mapa no lista."),
        li("Tabla de conciliación", "compara, tecnología a tecnología, los proyectos En Operación del Mapa con el boletín. Una diferencia dentro de ±1 % (o de 1,5 MW) se muestra como «calza»; si el Mapa no lista esa categoría, dice «no está en el Mapa». Ninguna cifra se ajusta para forzar que calcen."))));
  }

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
    cont.append(el("details", { class: "ver-datos", open: "" }, el("summary", { text: "Conciliación con el boletín (En Operación)" }),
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
      cont.append(el("p", { class: "nota", text: `Mapa ACERA (En Operación): ${fmt0(m.total)} MW, ${dif < 0 ? "" : "+"}${fmt0(dif)} MW frente al boletín. Son fuentes distintas.` }));
      const fila = (nombre, b, mp) => [nombre, fmt0(b), mp == null ? SIN : fmt0(mp), mp == null ? SIN : (mp - b > 0 ? "+" : "") + fmt0(mp - b)];
      const filas = bol.filas.map((f) => fila(f.nombre, f.mw, m.g[f.clave]));
      filas.push(fila("Total", bol.total, m.total));
      cont.append(el("details", { class: "ver-datos" }, el("summary", { text: "Boletín vs Mapa, por tecnología (MW)" }),
        el("table", {}, el("caption", { class: "sr-only", text: "Almacenamiento: boletín frente al Mapa" }),
          el("thead", {}, el("tr", {}, ...["Asociado a", "Boletín", "Mapa", "Dif."].map((h, i) => el("th", { scope: "col", class: i ? "num" : null, text: h })))),
          el("tbody", {}, ...filas.map((f) => el("tr", {}, ...f.map((v, i) => el(i ? "td" : "th", { class: i ? "num" : null, scope: i ? null : "row", text: v }))))))));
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

  function cifraBYD(razon, texto) {
    if (typeof razon === "number" && razon > 1) {
      return el("div", { class: "byd-cifra" },
        el("p", { class: "advertencia", text: "Dato inconsistente: el MWh de BYD supera el denominador. Revisar los datos." }),
        el("span", { class: "texto", text: texto }));
    }
    return el("div", { class: "byd-cifra" }, el("span", { class: "pct", text: M.fmtPct(razon) }), el("span", { class: "texto", text: texto }));
  }

  function dibujarPanelBYD(sel) {
    const cont = vaciar($("panel-byd"));
    if (sinEstados()) { cont.append(mensaje("Sin estados seleccionados.")); return; }
    const pb = M.pesoBYD(sel);
    const c = M.cobertura(sel, "bateria");
    cont.append(el("p", { class: "nota", text: "Participación de BYD en el MWh de baterías de la selección." }));
    // Sin ningún proveedor identificado el 0 % sería un artefacto de la investigación pendiente,
    // no una cifra: se muestra "—".
    const sinInvestigar = !(c.mwhConProveedor > 0);
    cont.append(el("div", { class: "byd-cifras" },
      cifraBYD(sinInvestigar ? null : pb.pctSobreTotal, "sobre el MWh total del filtro (piso conservador)"),
      cifraBYD(pb.pctSobreIdentificado, "sobre el MWh con proveedor identificado")));
    const byd = sel.filter((p) => conAlmacenamiento(p) && M.esBYD(p))
      .sort((a, b) => num(b.mwh) - num(a.mwh) || a.nombre.localeCompare(b.nombre, "es"));
    if (!byd.length) {
      cont.append(mensaje(c.proyectosConDato ? "Sin proyectos BYD identificados en la selección."
        : "Aún sin proyectos BYD identificados: la investigación de proveedores está pendiente."));
      return;
    }
    const mwhBydDeducido = byd.reduce((a, p) => a + (["deducido", "candidato"].includes(p.bateria.tipo) && positivo(p.mwh) ? num(p.bateria.mwh_byd ?? p.mwh) : 0), 0);
    if (mwhBydDeducido > 0) {
      cont.append(el("p", { class: "nota", text: `incluye ${fmt0(mwhBydDeducido)} MWh deducidos o candidatos (≈)` }));
    }
    cont.append(el("p", { class: "nota", text: `${fmt0(pb.mwhBYD)} MWh de BYD en ${fmt0(pb.proyectosBYD)} ${pb.proyectosBYD === 1 ? "proyecto" : "proyectos"}:` }));
    const ul = el("ul", { class: "byd-lista" });
    let difiere = false;
    for (const p of byd) {
      const mwhByd = p.bateria.mwh_byd;
      if (mwhByd != null && mwhByd !== p.mwh) difiere = true;
      const detalle = [p.estado, positivo(p.mwh) ? `${fmt0(p.mwh)} MWh` : "MWh sin dato"];
      if (mwhByd != null && positivo(p.mwh)) detalle.push(`BYD: ${fmt0(mwhByd)} MWh`);
      ul.append(el("li", {}, el("span", { text: p.nombre }), insignia(p.bateria), el("span", { class: "detalle", text: detalle.join(" · ") })));
    }
    cont.append(ul);
    if (difiere) {
      cont.append(el("p", { class: "nota-pie", text: "La dona de proveedores asigna a BYD todo el MWh de cada proyecto; este panel usa el MWh atribuido a BYD cuando se conoce, por eso las cifras pueden diferir." }));
    }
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

  function filaMatriz(t, pot) {
    const esAlm = t.clave === "almacenamiento";
    const ancho = Math.max(0, Math.min(1, num(t.pct))) * 100;
    const pista = el("div", { class: "matriz-pista", "aria-hidden": "true" }, el("div", { class: "matriz-barra" }));
    pista.firstChild.style.width = ancho.toFixed(2) + "%";
    const fila = el("div", { class: "matriz-fila" + (esAlm ? " destacada" : ""), "data-clave": String(t.clave == null ? "" : t.clave) },
      el("span", { class: "matriz-nombre", text: String(t.nombre == null ? "" : t.nombre) }),
      el("span", { class: "matriz-cifra", text: `${fmt0(t.mw)} MW · ${M.fmtPct(t.pct)}` }),
      pista);
    if (esAlm && positivo(pot.almacenamiento_mwh)) {
      fila.append(el("span", { class: "matriz-extra", text: `${fmt0(t.mw)} MW / ${fmt0(pot.almacenamiento_mwh)} MWh · solo stand-alone` }));
    }
    return fila;
  }

  // Aviso: la fila de almacenamiento del boletín es solo stand-alone; las baterías dentro de solar,
  // eólica e hidráulica ya están contadas en esas filas (Tabla 3) y no se suman de nuevo.
  function avisoBessIncluido(pot) {
    const bol = filasBoletinBess(pot);
    if (!bol || bol.filas.length < 2) return null;
    const partes = bol.filas.slice(1).map((f) => `${f.nombre.replace("Con ", "")} ${fmt0(f.mw)}`).join(", ");
    return el("div", { class: "aviso-bess", role: "note" },
      el("strong", { text: `${M.fmtPct((bol.total - bol.filas[0].mw) / bol.total)} del BESS está dentro de otras tecnologías` }),
      el("span", { text: `Esta fila es solo stand-alone (${fmt0(bol.filas[0].mw)} MW). Otros ${fmt0(bol.total - bol.filas[0].mw)} MW están dentro de las filas de ${partes} (MW) y no se suman de nuevo.` }));
  }

  function dibujarMatriz() {
    const cont = vaciar($("matriz"));
    const mz = datos.matriz;
    const pot = mz && mz.potencia;
    const bess = lineaGeneracionBess(mz);
    if (!potenciaValida(pot)) {
      cont.append(el("p", { class: "matriz-valor", text: "sin dato" }), el("p", { class: "matriz-detalle", text: "Falta el boletín mensual de ACERA." }));
      if (bess) cont.append(bess);
      return;
    }
    cont.append(el("p", { class: "matriz-valor", text: `${M.fmtNum(pot.total_mw / 1000, 1)} GW` }),
      el("p", { class: "matriz-detalle", text: `Capacidad instalada total (${fmt0(pot.total_mw)} MW)` }),
      el("div", { class: "matriz-filas" }, ...pot.por_tecnologia.map((t) => filaMatriz(t, pot))));
    if (bess) cont.append(bess);
    const aviso = avisoBessIncluido(pot);
    if (aviso) cont.append(aviso);
    cont.append(el("p", { class: "nota", text: `Boletín ACERA de ${periodoLegible(pot.periodo)}. No depende de los filtros.` }));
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
    const filas = M.filtrar(proyectos, { estados: [...estado.estados], tecnologia: estado.tecnologia, busqueda: estado.busqueda })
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

  function dibujarMapa(sel) {
    const seccion = $("mapa-seccion");
    $("pie-mapa").hidden = true;
    if (!datosRegiones) { seccion.hidden = true; return; }
    seccion.hidden = false;
    const res = MAPA.dibujar($("mapa"), sel, datosRegiones, {
      color: (p) => colorTecnologia.get(p.tecnologia) || "var(--otros)",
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

    const presentes = new Set(sel.map((p) => p.tecnologia));
    const items = [...colorTecnologia.keys()].filter((t) => presentes.has(t) && tieneColorPropio(colorTecnologia, t))
      .map((t) => ({ nombre: t, color: colorTecnologia.get(t) }));
    if ([...presentes].some((t) => !tieneColorPropio(colorTecnologia, t))) items.push({ nombre: "Otras tecnologías", color: "var(--otros)" });
    const leyenda = vaciar($("mapa-leyenda"));
    if (items.length) leyenda.append(leyendaHorizontal(items));

    const cajaTamanos = vaciar($("mapa-tamanos"));
    cajaTamanos.append(el("span", { class: "nota", text: "Tamaño del círculo:" }),
      MAPA.leyendaTamanos(TAMANOS_MW, MAPA.escala(res.svg, datosRegiones), M.fmt));

    $("mapa-aviso").textContent = res.sinRegion
      ? `${fmt0(res.sinRegion)} ${res.sinRegion === 1 ? "proyecto" : "proyectos"} sin región reconocida no se ${res.sinRegion === 1 ? "dibuja" : "dibujan"} en el mapa.` : "";
  }

  // --- entrada ------------------------------------------------------------------------------
  // render() reconstruye los controles: el foco se devuelve al nodo con la misma data-clave.
  function render() {
    const clave = document.activeElement && document.activeElement.getAttribute("data-clave");
    const sel = seleccion();
    dibujarEstados();
    dibujarTarjetas(sel);
    dibujarDonaTecnologia(seleccionBase());
    dibujarDesgloseAlmacenamiento();
    dibujarGeneradoras(sel);
    dibujarProveedores(sel);
    dibujarEpc(sel);
    dibujarPanelBYD(sel);
    dibujarMatriz();
    dibujarConciliacion();
    dibujarExplicacion();
    dibujarMapa(sel);
    dibujarTabla();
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
  $("quitar-tecnologia").addEventListener("click", () => alternarTecnologia(estado.tecnologia));
  let espera = null;
  let anchoPrevio = window.innerWidth;
  window.addEventListener("resize", () => {
    if (window.innerWidth === anchoPrevio) return;
    anchoPrevio = window.innerWidth;
    clearTimeout(espera);
    espera = setTimeout(render, 150);
  });

  dibujarPie();
  render();
})();
