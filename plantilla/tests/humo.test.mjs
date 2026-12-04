// Prueba de humo en navegador: genera el HTML del fixture con Python y lo abre con Chromium.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const RAIZ = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const XSS = "A</script><script>alert(1)</script>";

function generar(dir, ...flags) {
  const salida = join(dir, `dashboard${flags.join("")}.html`);
  execFileSync("python3", [join(RAIZ, "tests", "render_fixture.py"), salida, ...flags], { cwd: RAIZ });
  return pathToFileURL(salida).href;
}

async function abrir(navegador, url, opciones = {}) {
  const pagina = await navegador.newPage(opciones);
  const errores = [];
  const peticiones = [];
  const dialogos = [];
  pagina.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });
  pagina.on("pageerror", (e) => errores.push(String(e)));
  pagina.on("request", (r) => { if (r.url() !== url.split("#")[0]) peticiones.push(r.url()); });
  pagina.on("dialog", (d) => { dialogos.push(d.message()); d.dismiss(); });
  await pagina.goto(url);
  return { pagina, errores, peticiones, dialogos };
}

const texto = (pagina) => pagina.evaluate(() => document.body.innerText);
const valores = (pagina) => pagina.$$eval("#tarjetas .valor", (ns) => ns.map((n) => n.textContent));
const filas = (pagina) => pagina.$$eval("#tabla tbody tr", (ns) => ns.length);

test("humo navegador", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "humo-"));
  const navegador = await chromium.launch();
  t.after(async () => { await navegador.close(); rmSync(dir, { recursive: true, force: true }); });
  const urlR = generar(dir);
  const url = urlR + "#detalle";

  await t.test("carga sin errores ni red y con las cifras del fixture", async () => {
    const { pagina, errores, peticiones, dialogos } = await abrir(navegador, url);
    assert.deepEqual(errores, []);
    assert.deepEqual(peticiones, []);
    assert.deepEqual(await valores(pagina), ["7", "610MW", "255MW", "900MWh"]);
    const cuerpo = await texto(pagina);
    assert.match(cuerpo, /75,6 %/); // cobertura 680 / 900
    assert.match(cuerpo, /51,1 %/); // BYD sobre el total: 460 / 900
    assert.match(cuerpo, /67,6 %/); // BYD sobre lo identificado: 460 / 680
    assert.match(cuerpo, /562 GWh/);
    // la versión con interno no llama «pública» a una cifra que incluye datos internos
    const prov = await pagina.locator("#t-proveedores").locator("..").innerText();
    assert.doesNotMatch(prov, /fuente pública\./);
    assert.match(prov, /fuente pública o interna/);
    assert.match(prov, /incluye 80 MWh de datos internos/);
    assert.match(cuerpo, /Versión con datos internos de BYD/);
    assert.match(cuerpo, /1 proyecto con almacenamiento sin MWh/);
    // el nombre con </script> aparece como texto literal y no ejecuta nada
    assert.ok(cuerpo.includes(XSS));
    assert.deepEqual(dialogos, []);
    assert.ok(!cuerpo.includes("NaN"));
    await pagina.close();
  });

  await t.test("la matriz instalada muestra el total, una fila por tecnología y el almacenamiento con su MWh", async () => {
    for (const flags of [[], ["--sin-interno"]]) {
      const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, ...flags));
      assert.equal(await pagina.locator("#t-matriz").innerText(), "Matriz eléctrica instalada");
      const tarjeta = pagina.locator("#matriz");
      assert.equal(await tarjeta.locator(".matriz-valor").first().innerText(), "40,6 GW");
      assert.match(await tarjeta.locator(".matriz-detalle").first().innerText(), /\(40\.552 MW\)/);
      const filasMatriz = await tarjeta.locator(".matriz-fila").evaluateAll((ns) => ns.map((n) => n.innerText.replace(/\s+/g, " ").trim()));
      assert.equal(filasMatriz.length, 5);
      const esperadas = [["Térmica", "11.993 MW", "29,6 %"], ["ERNC", "20.941 MW", "51,6 %"], ["Hidráulica", "6.857 MW", "16,9 %"],
        ["ERNC + H2", "3 MW", "0,0 %"], ["Almacenamiento", "758 MW", "1,9 %"]];
      esperadas.forEach((partes, i) => partes.forEach((p) => assert.ok(filasMatriz[i].includes(p), `${filasMatriz[i]} sin ${p}`)));
      const alm = tarjeta.locator(".matriz-fila.destacada");
      assert.equal(await alm.count(), 1);
      assert.match(await alm.innerText(), /Almacenamiento/);
      assert.match(await alm.innerText(), /758 MW \/ 3\.438 MWh/);
      const cuerpo = await tarjeta.innerText();
      assert.match(cuerpo, /Boletín ACERA de octubre 2026\. No depende de los filtros\./);
      assert.match(cuerpo, /562 GWh/); // la línea previa de generación BESS se conserva
      assert.deepEqual(errores, []);
      assert.deepEqual(dialogos, []);
      await pagina.close();
    }
  });

  await t.test("la leyenda distingue deducido de inferencia", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const ley = await pagina.locator("#leyenda-fuentes").innerText();
    assert.match(ley, /deducido del titular de una nota; cuenta en la cobertura/);
    assert.match(ley, /candidato por orden de la dueña, pendiente de revisión; cuenta en la cobertura/);
    assert.match(ley, /inferido de otras fuentes; no cuenta en la cobertura/);
    const cuerpo = await texto(pagina);
    assert.match(cuerpo, /Cuentan los datos confirmados y los «deducidos» o «candidatos» \(≈\); no cuentan las inferencias \(≈\) ni los «sin dato público»/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("sin potencia la matriz dice sin dato", async () => {
    const { pagina, errores } = await abrir(navegador, generar(dir, "--sin-potencia"));
    const cuerpo = await pagina.locator("#matriz").innerText();
    assert.match(cuerpo, /sin dato/);
    assert.match(cuerpo, /Falta el boletín mensual de ACERA\./);
    assert.equal(await pagina.locator("#matriz .matriz-fila").count(), 0);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("un nombre de tecnología hostil no inyecta HTML en la matriz", async () => {
    const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, "--potencia-hostil"));
    assert.equal(await pagina.locator("#matriz img").count(), 0);
    assert.ok((await pagina.locator("#matriz").innerText()).includes("<img src=x onerror=window.__hostil=1>"));
    assert.equal(await pagina.evaluate(() => window.__hostil), undefined);
    assert.deepEqual(errores, []);
    assert.deepEqual(dialogos, []);
    await pagina.close();
  });

  await t.test("la capacidad corregida lleva † con la nota como title y sin cambiar los totales", async () => {
    for (const flags of [[], ["--sin-interno"]]) {
      const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, ...flags) + "#detalle");
      const marcadas = await pagina.$$eval("#tabla tbody td[title]", (ns) => ns.map((n) => [n.textContent, n.getAttribute("title")]));
      assert.deepEqual(marcadas, [
        ["160†", "Corregido: el mapa dice 200 MWh."], // fuente "javascript:" descartada
        ["80†", "Corregido: el mapa dice 0,08 MWh. Fuente (oficial): https://ejemplo.cl/reporte.pdf"],
      ]);
      assert.equal(await pagina.locator("#tabla tbody .marca-corregido").count(), 2);
      assert.equal(await pagina.locator("#pie-tabla").isVisible(), true);
      assert.match(await pagina.locator("#pie-tabla").innerText(), /^† Capacidad corregida respecto al mapa de ACERA/);
      assert.deepEqual(await valores(pagina), ["7", "610MW", "255MW", "900MWh"]);
      await pagina.fill("#busqueda", "Solar Inferido");
      assert.equal(await filas(pagina), 1);
      await pagina.fill("#busqueda", "Eólico");
      assert.equal(await pagina.locator("#pie-tabla").isVisible(), false);
      assert.deepEqual(errores, []);
      assert.deepEqual(dialogos, []);
      await pagina.close();
    }
  });

  await t.test("búsqueda, paginación y estados vacíos", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    assert.equal(await filas(pagina), 7);
    await pagina.fill("#busqueda", "litoral");
    assert.equal(await filas(pagina), 1);
    await pagina.fill("#busqueda", "");
    // con "En Calificación" hay 112 proyectos: se muestran 100 y "Mostrar más" el resto
    await pagina.getByRole("button", { name: /En Calificación/ }).click();
    assert.equal(await filas(pagina), 100);
    await pagina.click("#mostrar-mas");
    assert.equal(await filas(pagina), 112);
    assert.ok(await pagina.isHidden("#mostrar-mas"));
    // desmarcar todos los estados: "—" en las cifras, mensaje vacío y nunca NaN
    const marcado = pagina.locator("#estados .chip[aria-pressed=true]");
    while (await marcado.count()) await marcado.first().click();
    assert.deepEqual(await valores(pagina), ["—", "—", "—", "—"]);
    assert.ok(await pagina.isVisible("#vacio"));
    assert.ok(!(await texto(pagina)).includes("NaN"));
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("la dona de tecnología filtra con clic y teclado", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const solar = pagina.locator('#dona-tecnologia [role=button][aria-label^="Solar fotovoltaica"]');
    await solar.dispatchEvent("click");
    assert.deepEqual(await valores(pagina), ["2", "380MW", "140MW", "560MWh"]);
    await pagina.locator('#dona-tecnologia [role=button][aria-label^="Solar fotovoltaica"]').focus();
    await pagina.keyboard.press("Enter");
    assert.equal((await valores(pagina))[0], "7");
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el foco del teclado se conserva al filtrar", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const activo = () => pagina.evaluate(() => document.activeElement.getAttribute("data-clave"));
    for (const selector of [
      '#estados .chip >> nth=0',
      '#dona-tecnologia [role=button][aria-label^="Solar fotovoltaica"]',
      '#dona-tecnologia .leyenda button >> nth=1',
      '#selector-constructora .chip >> nth=1',
    ]) {
      const nodo = pagina.locator(selector);
      const clave = await nodo.getAttribute("data-clave");
      assert.ok(clave, `sin data-clave: ${selector}`);
      await nodo.focus();
      await pagina.keyboard.press("Enter");
      assert.equal(await activo(), clave, `foco perdido tras el primer Enter en ${selector}`);
      await pagina.keyboard.press("Enter");
      assert.equal(await activo(), clave, `foco perdido tras el segundo Enter en ${selector}`);
    }
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("sin interno no menciona datos internos", async () => {
    const urlSI = generar(dir, "--sin-interno");
    const { pagina, errores } = await abrir(navegador, urlSI);
    assert.doesNotMatch(await texto(pagina), /intern/i); // Resumen
    assert.doesNotMatch(await pagina.locator("#vista-resumen").innerHTML(), /intern/i);
    await pagina.click("#ver-detalle");
    assert.doesNotMatch(await texto(pagina), /intern/i);
    const prov = await pagina.locator("#t-proveedores").locator("..").innerText();
    assert.match(prov, /66,7 %/); // 600 / 900: sin el BYD interno
    assert.match(prov, /fuente pública/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el mapa sigue los filtros: un marcador por proyecto con región conocida", async () => {
    const { pagina, errores, peticiones } = await abrir(navegador, url);
    assert.ok(await pagina.isVisible("#mapa-seccion"));
    const marcadores = () => pagina.locator("#mapa circle.proyecto").count();
    // selección por defecto = 7 proyectos, todos con región conocida
    assert.equal(await marcadores(), 7);
    assert.equal(await pagina.locator("#mapa-regiones .regiones-lista li").count(), 16);
    // sumar "En Construcción" agrega el proyecto de Los Ríos; "Aprobado" agrega el de Tarapacá
    await pagina.getByRole("button", { name: /En Construcción/ }).click();
    assert.equal(await marcadores(), 8);
    await pagina.getByRole("button", { name: /Aprobado/ }).click();
    assert.equal(await marcadores(), 9);
    // un filtro de tecnología reduce los marcadores: BESS = ids 2, 3, 5, 8 y 9
    await pagina.locator("#dona-tecnologia .chip-almacenamiento").click();
    assert.equal(await marcadores(), 5);
    await pagina.locator("#quitar-tecnologia").click();
    // sin estados no queda ningún marcador
    const marcado = pagina.locator("#estados .chip[aria-pressed=true]");
    while (await marcado.count()) await marcado.first().click();
    assert.equal(await marcadores(), 0);
    assert.deepEqual(errores, []);
    assert.deepEqual(peticiones, []);
    await pagina.close();
  });

  await t.test("el mapa declara que es referencial, atribuye la fuente y tiene alternativa textual", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const seccion = await pagina.locator("#mapa-seccion").innerText();
    assert.match(seccion, /referencial/i);
    assert.match(seccion, /No se dibujan las islas oceánicas ni el territorio antártico/);
    assert.match(await pagina.locator(".pie").innerText(), /Natural Earth/);
    assert.equal(await pagina.getAttribute("#mapa svg", "role"), "img");
    assert.match(await pagina.getAttribute("#mapa svg", "aria-label"), /7 proyectos/);
    // MWh por región de la selección por defecto: 400 + 200 + 60 en Antofagasta, Atacama, etc.
    const texto = await pagina.locator("#mapa-regiones .regiones-lista").innerText();
    assert.match(texto, /Antofagasta\s+400 MWh/);
    assert.match(texto, /Atacama\s+200 MWh/);
    assert.match(texto, /Biobío\s+—/);
    await pagina.locator("#mapa-regiones details.ver-datos summary").click();
    assert.ok(await pagina.isVisible("#mapa-regiones details.ver-datos table"));
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el tooltip de un marcador muestra el proyecto como texto", async () => {
    const { pagina, errores, dialogos } = await abrir(navegador, url);
    // el proyecto del nombre con </script> es de Atacama y mide 50 MW
    await pagina.evaluate(() => {
      const c = [...document.querySelectorAll("#mapa circle.proyecto")].find((n) => Math.abs(+n.getAttribute("r") - 3.54) < 0.02);
      const r = c.getBoundingClientRect();
      c.dispatchEvent(new PointerEvent("pointermove", { clientX: r.x + r.width / 2, clientY: r.y + r.height / 2, bubbles: true }));
    });
    assert.ok(await pagina.isVisible("#tooltip"));
    const tip = await pagina.locator("#tooltip").innerText();
    assert.ok(tip.includes(XSS), tip);
    assert.match(tip, /En Pruebas · BESS · 50 MW · 50 MW almac\. · 200 MWh · Atacama/);
    assert.deepEqual(dialogos, []);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("a 390 px el mapa no desborda y no es interminable", async () => {
    const { pagina, errores } = await abrir(navegador, url, { viewport: { width: 390, height: 844 } });
    const m = await pagina.evaluate(() => {
      const s = document.querySelector("#mapa svg").getBoundingClientRect();
      return { ancho: s.width, alto: s.height, izq: s.left, der: s.right, vista: window.innerWidth,
        scroll: document.documentElement.scrollWidth };
    });
    assert.ok(m.scroll <= m.vista, `scrollWidth ${m.scroll} > ${m.vista}`);
    assert.ok(m.izq >= 0 && m.der <= m.vista, JSON.stringify(m));
    assert.ok(m.alto <= 0.75 * 844, `mapa de ${m.alto} px de alto`);
    assert.ok(m.alto > m.ancho * 2, "el mapa debería ser alto y angosto");
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("a 390 px no hay desplazamiento horizontal", async () => {
    const { pagina, errores } = await abrir(navegador, url, { viewport: { width: 390, height: 844 } });
    const { ancho, vista } = await pagina.evaluate(() => ({
      ancho: document.documentElement.scrollWidth, vista: window.innerWidth }));
    assert.ok(ancho <= vista, `scrollWidth ${ancho} > ${vista}`);
    assert.deepEqual(errores, []);
    await pagina.close();
  });
  await t.test("abre en Resumen por defecto, con titular y sin errores", async () => {
    const { pagina, errores, peticiones } = await abrir(navegador, urlR);
    assert.equal(await pagina.locator("#vista-resumen").isVisible(), true);
    assert.equal(await pagina.locator("#vista-detalle").isVisible(), false);
    assert.equal(await pagina.locator("#ver-resumen").getAttribute("aria-pressed"), "true");
    assert.match(await pagina.locator("#res-titular").innerText(), /MWh de almacenamiento/);
    assert.deepEqual(errores, []);
    assert.deepEqual(peticiones, []);
    await pagina.close();
  });

  await t.test("#detalle abre el Detalle con las tarjetas de siempre", async () => {
    const { pagina, errores } = await abrir(navegador, urlR + "#detalle");
    assert.equal(await pagina.locator("#vista-detalle").isVisible(), true);
    assert.equal(await pagina.locator("#vista-resumen").isVisible(), false);
    assert.deepEqual(await valores(pagina), ["7", "610MW", "255MW", "900MWh"]);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("un hash desconocido abre Resumen sin errores y el botón atrás vuelve", async () => {
    const { pagina, errores } = await abrir(navegador, urlR + "#cualquier-cosa");
    assert.equal(await pagina.locator("#vista-resumen").isVisible(), true);
    await pagina.click("#ver-detalle");
    assert.equal(await pagina.locator("#vista-detalle").isVisible(), true);
    assert.match(pagina.url(), /#detalle$/);
    await pagina.goBack();
    await pagina.locator("#vista-resumen").waitFor({ state: "visible" });
    assert.equal(await pagina.evaluate(() => document.activeElement.id), "h-resumen");
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("clic en un proveedor de la cuota abre el Detalle con la búsqueda aplicada", async () => {
    const { pagina, errores } = await abrir(navegador, urlR);
    await pagina.locator("#res-cuota button.fila-barra", { hasText: "BYD" }).first().click();
    assert.equal(await pagina.locator("#vista-detalle").isVisible(), true);
    assert.equal(await pagina.inputValue("#busqueda"), "BYD");
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("solo En Operación: oportunidades dice sin cartera; sin estados no hay NaN", async () => {
    const { pagina, errores } = await abrir(navegador, urlR);
    const chips = pagina.locator("#res-estados button");
    const n = await chips.count();
    for (let i = 0; i < n; i++) {
      const c = chips.nth(i);
      const quiere = (await c.innerText()).startsWith("En Operación");
      if ((await c.getAttribute("aria-pressed") === "true") !== quiere) await c.click();
    }
    assert.match(await pagina.locator("#res-oportunidades").innerText(), /sin cartera en los estados elegidos/);
    for (let i = 0; i < n; i++) {
      const c = pagina.locator("#res-estados button").nth(i);
      if (await c.getAttribute("aria-pressed") === "true") await c.click();
    }
    const cuerpo = await pagina.locator("#vista-resumen").innerText();
    assert.doesNotMatch(cuerpo, /NaN|undefined|Infinity/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });
  await t.test("la cuota de BYD del Resumen coincide con la del Panel BYD bajo los mismos estados", async () => {
    const { pagina, errores } = await abrir(navegador, urlR);
    const fila = await pagina.locator("#res-cuota button.fila-barra.destacada").first().innerText();
    const pctResumen = fila.match(/(\d+,\d) %/)[1];
    await pagina.click("#ver-detalle");
    const panel = await pagina.locator("#panel-byd").innerText();
    assert.ok(panel.includes(pctResumen + " %"), `Panel BYD no trae ${pctResumen} %: ${panel}`);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el Resumen de la versión sin interno no menciona datos internos", async () => {
    const { pagina, errores } = await abrir(navegador, generar(dir, "--sin-interno"));
    assert.doesNotMatch(await pagina.locator("#vista-resumen").innerText(), /intern/i);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("a 390 px el Resumen no desborda en horizontal", async () => {
    const { pagina, errores } = await abrir(navegador, urlR, { viewport: { width: 390, height: 844 } });
    const { ancho, vista } = await pagina.evaluate(() => ({ ancho: document.documentElement.scrollWidth, vista: window.innerWidth }));
    assert.ok(ancho <= vista, `scrollWidth ${ancho} > ${vista}`);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("Cómo leer estas cifras está en el Detalle y no en el Resumen", async () => {
    const { pagina, errores } = await abrir(navegador, urlR);
    assert.equal(await pagina.locator("#como-leer").isVisible(), false);
    assert.equal(await pagina.locator("#vista-resumen #como-leer").count(), 0);
    await pagina.click("#ver-detalle");
    const c = await pagina.locator("#como-leer").innerText();
    assert.match(c, /Cómo leer estas cifras/);
    assert.match(c, /proyectos con almacenamiento tienen proveedor identificado/);
    assert.match(c, /Fuentes:/);
    assert.equal(await pagina.locator("#como-leer #conciliacion").count(), 1);
    assert.deepEqual(errores, []);
    await pagina.close();
  });
});
