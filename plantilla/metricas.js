// Métricas del dashboard: filtros, tarjetas, cobertura de proveedores y peso de BYD.
// Funciones puras, sin DOM ni librerías. UMD: `require` en node, `window.Metricas` en el navegador.
(function (raiz, fabrica) {
  if (typeof module === "object" && module.exports) module.exports = fabrica();
  else raiz.Metricas = fabrica();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const SIN_DATO = "—";

  // --- helpers numéricos --------------------------------------------------------------------
  const positivo = (x) => typeof x === "number" && Number.isFinite(x) && x > 0;
  const num = (x) => (typeof x === "number" && Number.isFinite(x) ? x : 0);
  const razon = (a, b) => (b > 0 ? a / b : null); // fracción 0..1 o null; nunca NaN/Infinity
  const tieneAlmacenamiento = (p) => positivo(p.mwh) || positivo(p.mw_alm);

  // Dato identificado: confirmado, no inferido y con valor (un dato interno cuenta; la UI lo
  // rotula). Una sola definición para cobertura, porProveedor y pesoBYD.
  const identificado = (d) => !!d && d.estado === "confirmado" && d.tipo !== "inferencia" &&
    String(d.valor ?? "").trim() !== "";

  const norm = (s) =>
    String(s == null ? "" : s).normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

  // --- filtros y tarjetas -------------------------------------------------------------------
  function filtrar(proyectos, f) {
    const { estados, tecnologia, busqueda, soloAlmacenamiento } = f || {};
    const aguja = norm(busqueda);
    return proyectos.filter((p) => {
      if (!Array.isArray(estados) || !estados.includes(p.estado)) return false;
      if (tecnologia && p.tecnologia !== tecnologia) return false;
      if (soloAlmacenamiento && !tieneAlmacenamiento(p)) return false;
      if (aguja) {
        const campos = [p.nombre, p.titular, p.region, p.bateria && p.bateria.valor,
          p.epc && p.epc.valor, p.bop && p.bop.valor];
        if (!campos.some((c) => norm(c).includes(aguja))) return false;
      }
      return true;
    });
  }

  function tarjetas(sel) {
    const t = { proyectos: sel.length, mwGeneracion: 0, mwAlm: 0, mwhAlm: 0 };
    for (const p of sel) {
      t.mwGeneracion += num(p.mw);
      t.mwAlm += num(p.mw_alm);
      t.mwhAlm += num(p.mwh);
    }
    return t;
  }

  // --- cobertura ----------------------------------------------------------------------------
  // Denominador: MWh de los proyectos de la selección con MWh. Los que tienen MW de almacenamiento
  // pero no MWh se cuentan en `sinMwh` y no suman MWh. Los sin almacenamiento no participan.
  function cobertura(sel, campo) {
    const c = { mwhConProveedor: 0, mwhTotal: 0, pctMwh: null, proyectosConDato: 0,
      proyectosTotal: 0, sinMwh: 0, mwhDeducido: 0 };
    for (const p of sel) {
      if (!tieneAlmacenamiento(p)) continue;
      c.proyectosTotal += 1;
      const ok = identificado(p[campo]);
      if (ok) c.proyectosConDato += 1;
      if (positivo(p.mwh)) {
        c.mwhTotal += p.mwh;
        if (ok) c.mwhConProveedor += p.mwh;
        if (ok && (p[campo].tipo === "deducido" || p[campo].tipo === "candidato")) c.mwhDeducido += p.mwh; // ya incluido en mwhConProveedor
      } else {
        c.sinMwh += 1;
      }
    }
    c.pctMwh = razon(c.mwhConProveedor, c.mwhTotal);
    return c;
  }

  // Solo filas identificadas y con MWh; agrupa sin distinguir mayúsculas ni espacios en los bordes.
  // `inferencia` y sin_dato no entran: la UI muestra el resto como "sin identificar".
  function porProveedor(sel, campo) {
    const grupos = new Map();
    for (const p of sel) {
      const d = p[campo];
      if (!identificado(d) || !positivo(p.mwh)) continue;
      const clave = norm(d.valor);
      if (!clave) continue;
      let g = grupos.get(clave);
      if (!g) grupos.set(clave, (g = { valor: d.valor.trim(), mwh: 0, mw: 0, proyectos: 0 }));
      g.mwh += p.mwh;
      g.mw += num(p.mw_alm);
      g.proyectos += 1;
    }
    return [...grupos.values()].sort((a, b) => b.mwh - a.mwh || a.valor.localeCompare(b.valor, "es"));
  }

  // --- BYD ----------------------------------------------------------------------------------
  const esBYD = (p) => identificado(p.bateria) && norm(p.bateria.valor) === "byd";

  // proyectosBYD: proyectos BYD con almacenamiento (incluye los sin MWh, que aportan 0 MWh).
  // mwhBYD: `mwh_byd ?? mwh` de los BYD con MWh. Dos denominadores, ambos null si valen 0.
  function pesoBYD(sel) {
    let mwhBYD = 0;
    let proyectosBYD = 0;
    for (const p of sel) {
      if (!tieneAlmacenamiento(p) || !esBYD(p)) continue;
      proyectosBYD += 1;
      if (positivo(p.mwh)) mwhBYD += num(p.bateria.mwh_byd ?? p.mwh);
    }
    const c = cobertura(sel, "bateria");
    return {
      mwhBYD,
      pctSobreTotal: razon(mwhBYD, c.mwhTotal),
      pctSobreIdentificado: razon(mwhBYD, c.mwhConProveedor),
      proyectosBYD,
    };
  }

  // --- conciliación del Mapa con el boletín ------------------------------------------------
  // Suma los proyectos En Operación del Mapa por categoría del boletín (`mapeo`: tecnología ->
  // clave) y la compara con la potencia instalada del boletín. Lo que el Mapa no lista (térmica,
  // hidráulica grande) sale con `mapa: null`: no se estima. El almacenamiento compara los MW de
  // almacenamiento (`mw_alm`) de los proyectos BESS; el acoplado a otras tecnologías va aparte.
  function conciliar(proyectos, pot, mapeo) {
    if (!Array.isArray(proyectos) || !pot || !Array.isArray(pot.por_tecnologia) || !mapeo) return null;
    const suma = {};
    const acoplado = { mw: 0, mwh: 0, n: 0 };
    for (const p of proyectos) {
      if (p.estado !== "En Operación") continue;
      const c = mapeo[p.tecnologia];
      if (c) {
        const s = suma[c] || (suma[c] = { mw: 0, mwAlm: 0, mwh: 0, n: 0 });
        s.n += 1; s.mw += num(p.mw); s.mwAlm += num(p.mw_alm); s.mwh += num(p.mwh);
      }
      if (c !== "almacenamiento" && tieneAlmacenamiento(p)) {
        acoplado.n += 1; acoplado.mw += num(p.mw_alm); acoplado.mwh += num(p.mwh);
      }
    }
    const filas = pot.por_tecnologia.map((t) => {
      const s = suma[t.clave];
      const alm = t.clave === "almacenamiento";
      const mapa = s ? (alm ? s.mwAlm : s.mw) : null;
      return {
        clave: t.clave, nombre: t.nombre, boletin: t.mw, mapa, n: s ? s.n : 0,
        dif: mapa == null ? null : mapa - t.mw, pct: mapa == null ? null : razon(mapa - t.mw, t.mw),
        mwhMapa: alm && s ? s.mwh : null, mwhBoletin: alm && positivo(pot.almacenamiento_mwh) ? pot.almacenamiento_mwh : null,
      };
    });
    return { periodo: pot.periodo, filas, acoplado };
  }

  // --- desglose del almacenamiento por tecnología asociada ------------------------------------
  // Agrupa los proyectos con almacenamiento (MW o MWh) según la tecnología a la que están
  // asociados: los de categoría "almacenamiento" (BESS) sin planta asociada son stand-alone y el resto va con su
  // planta (solar, eólica, ...). El total es exactamente `mwAlm`/`mwhAlm` de `tarjetas(sel)`:
  // es una vista del mismo almacenamiento, no una cifra nueva, y no se suma a la capacidad
  // instalada. Primero el stand-alone, luego el resto por MW descendente.
  function desgloseAlmacenamiento(sel, mapeo) {
    const grupos = new Map();
    const total = { n: 0, mw: 0, mwh: 0 };
    for (const p of sel) {
      if (!tieneAlmacenamiento(p)) continue;
      // Un BESS con `tec_asociada` va dentro de una planta (solar, eólica...): cuenta con ella.
      const standAlone = !!mapeo && mapeo[p.tecnologia] === "almacenamiento" && !p.tec_asociada;
      const tec = p.tec_asociada || p.tecnologia;
      const clave = standAlone ? "stand-alone" : tec;
      const g = grupos.get(clave) || { clave, nombre: standAlone ? "Stand-alone" : tec, standAlone, n: 0, mw: 0, mwh: 0 };
      g.n += 1; g.mw += num(p.mw_alm); g.mwh += num(p.mwh);
      grupos.set(clave, g);
      total.n += 1; total.mw += num(p.mw_alm); total.mwh += num(p.mwh);
    }
    const filas = [...grupos.values()].sort((a, b) => (b.standAlone - a.standAlone) || b.mw - a.mw || a.nombre.localeCompare(b.nombre, "es"))
      .map((g) => ({ ...g, pctMw: razon(g.mw, total.mw), pctMwh: razon(g.mwh, total.mwh) }));
    return { filas, total };
  }

  // --- formato (coma decimal, punto de miles) -----------------------------------------------
  function fmtNum(x, decimales = 0) {
    if (typeof x !== "number" || !Number.isFinite(x)) return SIN_DATO;
    const abs = Math.abs(x).toFixed(decimales);
    const [ent, dec] = abs.split(".");
    const miles = ent.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
    const signo = x < 0 && Number(abs) !== 0 ? "-" : "";
    return signo + miles + (dec ? "," + dec : "");
  }

  const fmt = (x) => (typeof x === "number" && Number.isInteger(x) ? fmtNum(x, 0) : fmtNum(x, 1));

  function fmtPct(x) {
    if (typeof x !== "number" || !Number.isFinite(x)) return SIN_DATO;
    return fmtNum(x * 100, 1) + " %";
  }

  // --- capacidad corregida ------------------------------------------------------------------
  // Solo una URL http(s) sin espacios, `<`, `>` ni comillas pasa a la nota; todo lo demás se descarta.
  function urlSegura(u) {
    if (typeof u !== "string") return "";
    const t = u.trim();
    if (!/^https?:\/\/[^\s<>"'`]+$/i.test(t)) return "";
    try { return new URL(t).host ? t : ""; } catch (e) { return ""; }
  }

  // Nota del valor corregido: lo que decía el mapa y la fuente. No supone el factor. Texto plano:
  // quien la pinte debe usar textContent o setAttribute, nunca innerHTML.
  function notaCorreccion(p) {
    if (!p || p.corregido !== true || typeof p.mwh_mapa !== "number" || !Number.isFinite(p.mwh_mapa)) return "";
    const decimales = Number.isInteger(p.mwh_mapa) ? 0 : 3;
    let valor = fmtNum(p.mwh_mapa, decimales);
    if (decimales) valor = valor.replace(/,?0+$/, ""); // 3,010 -> 3,01
    let nota = `Corregido: el mapa dice ${valor} MWh.`;
    const url = urlSegura(p.fuente_url);
    if (url) {
      const clase = String(p.tipo_fuente == null ? "" : p.tipo_fuente).replace(/[^\p{L}\p{N} _-]/gu, "").trim();
      nota += ` Fuente${clase ? ` (${clase})` : ""}: ${url}`;
    }
    return nota;
  }

  // --- Mapa: familia de tecnología y planta sola vs planta + BESS --------------------------
  // BESS sin planta asociada = stand-alone ("bess"); con `tec_asociada` cuenta con su planta.
  const FAMILIAS = [["solar", "Solar"], ["eolica", "Eólica"], ["hidraulica", "Hidráulica"], ["otras", "Otras"], ["bess", "BESS stand-alone"]];
  function familiaMapa(p) {
    const t = String(p.tec_asociada || p.tecnologia || "");
    if (!p.tec_asociada && /bess/i.test(t)) return "bess";
    if (/solar|fotovolt/i.test(t) && !/termosolar/i.test(t) && !/e[oó]lic/i.test(t)) return "solar";
    if (/e[oó]lic/i.test(t) && !/h2/i.test(t) && !/solar/i.test(t)) return "eolica";
    if (/hidr/i.test(t)) return "hidraulica";
    return "otras";
  }
  // Un BESS asociado a una planta es de la misma planta: no se dibuja aparte, suma a su familia.
  const esBessDePlanta = (p) => !!p.tec_asociada && /bess/i.test(String(p.tecnologia || ""));
  // `familia`: "todas" o una clave de FAMILIAS. `modo`: "todos" | "solo" (sin BESS) | "con" (+ BESS).
  function filtrarMapa(sel, familia, modo) {
    return sel.filter((p) => {
      const f = familiaMapa(p);
      if (familia && familia !== "todas" && f !== familia) return false;
      if (f === "bess" || !modo || modo === "todos") return true;
      const hibrida = esBessDePlanta(p) || !!p.con_bess;
      return modo === "con" ? hibrida : !hibrida;
    });
  }

  return { conciliar, desgloseAlmacenamiento, notaCorreccion, filtrar, tarjetas, cobertura, porProveedor, pesoBYD, esBYD, fmt, fmtPct, fmtNum,
    FAMILIAS, familiaMapa, esBessDePlanta, filtrarMapa };
});
