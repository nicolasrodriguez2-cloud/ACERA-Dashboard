// Vista Resumen: titular, oportunidades, cuota de proveedores, panorama y generadoras clave.
// Solo dibuja; las cuentas viven en ejecutivo.js. Se carga antes de app.js.
(function (raiz) {
  "use strict";
  const E = raiz.Ejecutivo;
  const M = raiz.Metricas;

  const fmt0 = (x) => M.fmtNum(x, 0);

  // Fila clicable con barra: {nombre, cifra, detalle, frac, color, destacada, atenuada, etiqueta, alPulsar}
  function fila(el, f) {
    const pista = el("div", { class: "pista" });
    const tramo = el("span", { class: "tramo" });
    tramo.style.width = Math.max(0, Math.min(1, f.frac || 0)) * 100 + "%";
    tramo.style.background = f.color || "var(--acento)";
    pista.append(tramo);
    const b = el("button", { type: "button", class: "fila-barra" + (f.destacada ? " destacada" : "") + (f.atenuada ? " atenuada" : ""),
      "aria-label": f.etiqueta },
      el("div", { class: "linea" }, el("span", { class: "nombre", text: f.nombre }), el("span", { class: "cifra", text: f.cifra })),
      pista, f.detalle ? el("div", { class: "detalle", text: f.detalle }) : null);
    b.addEventListener("click", f.alPulsar);
    return b;
  }

  function dibujar(ctx) {
    const { proyectos, estado, ayudantes: A, irADetalle } = ctx;
    const { el, vaciar, $, colorDeProveedor, esAlmacenamiento, conInterno } = A;
    const estadosSel = [...estado.estados];
    const sel = M.filtrar(proyectos, { estados: estadosSel });
    const sinEstados = estadosSel.length === 0;

    // aviso: Resumen mira solo los estados; los filtros del Detalle no se aplican aquí
    const aviso = $("res-aviso-filtros");
    const activos = [estado.tecnologia ? `tecnología ${estado.tecnologia}` : null, estado.busqueda ? `búsqueda «${estado.busqueda}»` : null].filter(Boolean);
    aviso.hidden = activos.length === 0;
    aviso.textContent = activos.length ? `El Resumen no aplica los filtros del Detalle (${activos.join(" y ")}); solo usa los estados elegidos.` : "";

    // estados
    const cont = vaciar($("res-estados"));
    const conteo = new Map();
    for (const p of proyectos) conteo.set(p.estado, (conteo.get(p.estado) || 0) + 1);
    for (const e of A.estados) {
      const b = el("button", { type: "button", class: "chip", "data-clave": "res-estado:" + e,
        "aria-pressed": estado.estados.has(e) ? "true" : "false" }, `${e} (${fmt0(conteo.get(e) || 0)})`);
      b.addEventListener("click", () => { if (estado.estados.has(e)) estado.estados.delete(e); else estado.estados.add(e); A.render(); });
      cont.append(b);
    }

    // titular
    const frases = E.titular(proyectos, estadosSel);
    const t = vaciar($("res-titular"));
    if (!frases.length) t.append(el("p", { class: "res-vacio", text: "Elige al menos un estado para ver el resumen." }));
    frases.forEach((f, i) => t.append(el("p", { class: i === 0 ? "frase-principal" : "frase", text: f })));

    // oportunidades
    const op = E.oportunidades(proyectos, estadosSel);
    const co = vaciar($("res-oportunidades"));
    if (op.vacio) {
      co.append(el("p", { class: "res-vacio", text: "sin cartera en los estados elegidos" }));
    } else if (!op.grupos.length) {
      co.append(el("p", { class: "res-vacio", text: "Todos los proyectos de la cartera elegida tienen proveedor identificado." }));
    } else {
      co.append(el("p", { class: "ayuda", text: `${fmt0(op.mwhTotal)} MWh en ${fmt0(op.proyectosTotal)} proyecto${op.proyectosTotal === 1 ? "" : "s"} «sin proveedor público identificado».` }));
      if (op.notaEtapas) co.append(el("p", { class: "ayuda", text: "En Aprobado y En Calificación todavía no hay proveedor identificado en ningún proyecto: es la cartera a investigar, no prueba de que esté abierta." }));
      const max = op.grupos[0].mwh;
      for (const g of op.grupos.slice(0, 8)) {
        co.append(fila(el, { nombre: g.grupo, cifra: `${fmt0(g.mwh)} MWh`, frac: g.mwh / max,
          detalle: `${fmt0(g.proyectos)} proyecto${g.proyectos === 1 ? "" : "s"} · ${g.estados.join(", ")}`,
          etiqueta: `${g.grupo}: ${fmt0(g.mwh)} MWh sin proveedor identificado. Ver en el Detalle`,
          alPulsar: () => irADetalle({ grupo: g.grupo, estados: estadosSel }) }));
      }
    }

    // cuota
    const cu = E.cuota(sel);
    const ayudaCuota = $("res-ayuda-cuota");
    const cc = vaciar($("res-cuota"));
    const fuente = conInterno ? "con datos internos" : "con fuente pública";
    if (sinEstados || !cu.filas.length) {
      ayudaCuota.textContent = "";
      cc.append(el("p", { class: "res-vacio", text: sinEstados ? "Elige al menos un estado." : "Ningún proveedor identificado en los estados elegidos." }));
    } else {
      const cob = cu.cobertura;
      const suficiente = cob.mwhTotal > 0 && cob.mwhConProveedor / cob.mwhTotal >= 0.5;
      ayudaCuota.textContent = `Participación sobre los MWh con proveedor identificado (${fuente}). ${suficiente ? "" : "Cobertura insuficiente: no se compara."} ≈ = dato deducido o candidato, sin confirmar.`.replace("  ", " ");
      const max = cu.filas[0].mwh || 1;
      for (const f of cu.filas.slice(0, 8)) {
        const pct = f.pct == null ? "sin dato" : M.fmtPct(f.pct);
        cc.append(fila(el, { nombre: (f.aproximado ? "≈ " : "") + f.valor + (f.esBYD && conInterno ? " (con datos internos)" : ""),
          cifra: `${fmt0(f.mwh)} MWh · ${pct}`, frac: f.mwh / max, color: colorDeProveedor(f.valor), destacada: f.esBYD,
          detalle: suficiente ? `n.º ${f.puesto}${f.empate ? " (empate)" : ""} · ${fmt0(f.proyectos)} proyecto${f.proyectos === 1 ? "" : "s"}` : `${fmt0(f.proyectos)} proyecto${f.proyectos === 1 ? "" : "s"}`,
          etiqueta: `${f.valor}: ${fmt0(f.mwh)} MWh, ${pct}. Ver en el Detalle`,
          alPulsar: () => irADetalle({ proveedor: f.valor, estados: estadosSel }) }));
      }
    }

    // panorama (siempre los cinco estados, no depende de la selección)
    const pano = E.panorama(proyectos);
    const cp = vaciar($("res-panorama"));
    const maxMw = Math.max(1, ...pano.map((f) => f.mw));
    const maxMwh = Math.max(1, ...pano.map((f) => f.mwh));
    for (const f of pano) {
      cp.append(el("div", { class: "pano-fila" },
        fila(el, { nombre: f.estado, cifra: `${fmt0(f.mw)} MW · ${fmt0(f.mwh)} MWh`, frac: f.mwh / maxMwh, color: "var(--s1)",
          detalle: `${fmt0(f.n)} proyecto${f.n === 1 ? "" : "s"} · generación ${fmt0(f.mw)} MW (${Math.round((f.mw / maxMw) * 100)} % del mayor estado)`,
          atenuada: !estado.estados.has(f.estado), etiqueta: `${f.estado}: ${fmt0(f.mw)} MW, ${fmt0(f.mwh)} MWh. Ver en el Detalle`,
          alPulsar: () => irADetalle({ estados: [f.estado] }) })));
    }

    // generadoras
    const gk = E.generadorasClave(sel, esAlmacenamiento, 5);
    const cg = vaciar($("res-generadoras"));
    if (!gk.length) cg.append(el("p", { class: "res-vacio", text: sinEstados ? "Elige al menos un estado." : "Sin generación en los estados elegidos." }));
    else {
      const max = gk[0].mw || 1;
      for (const g of gk) {
        const tec = g.tecnologias.slice(0, 3).map((x) => `${x.tecnologia} ${fmt0(x.mw)} MW`).join(" · ");
        cg.append(fila(el, { nombre: g.grupo, cifra: `${fmt0(g.mw)} MW`, frac: g.mw / max,
          detalle: tec + (g.mwhPropio > 0 ? ` · ${fmt0(g.mwhPropio)} MWh de almacenamiento propio` : ""),
          etiqueta: `${g.grupo}: ${fmt0(g.mw)} MW. Ver en el Detalle`, alPulsar: () => irADetalle({ grupo: g.grupo, estados: estadosSel }) }));
      }
    }
  }

  const API = { dibujar };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  else raiz.Resumen = API;
})(typeof window !== "undefined" ? window : globalThis);
