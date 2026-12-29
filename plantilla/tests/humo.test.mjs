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

async function abrir(navegador, url, opciones = {}, pestana = null) {
  const pagina = await navegador.newPage(opciones);
  const errores = [];
  const peticiones = [];
  const dialogos = [];
  pagina.on("console", (m) => { if (m.type() === "error") errores.push(m.text()); });
  pagina.on("pageerror", (e) => errores.push(String(e)));
  pagina.on("request", (r) => { if (r.url() !== url) peticiones.push(r.url()); });
  pagina.on("dialog", (d) => { dialogos.push(d.message()); d.dismiss(); });
  await pagina.goto(pestana ? `${url}#${pestana}` : url);
  return { pagina, errores, peticiones, dialogos };
}

const texto = (pagina) => pagina.evaluate(() => document.body.innerText);
const PESTANAS = ["capacidad", "proyectos", "proveedores", "mapa"];
const irA = (pagina, nombre) => pagina.locator(`[data-pestana="${nombre}"]`).click();
// Texto de todas las pestañas (solo la visible entra en innerText); termina en la última.
async function textoTodo(pagina) {
  let t = "";
  for (const n of PESTANAS) { await irA(pagina, n); t += "\n" + await texto(pagina); }
  return t;
}
const valores = (pagina) => pagina.$$eval("#tarjetas .valor", (ns) => ns.map((n) => n.textContent));
const filas = (pagina) => pagina.$$eval("#tabla tbody tr", (ns) => ns.length);

test("humo navegador", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "humo-"));
  const navegador = await chromium.launch();
  t.after(async () => { await navegador.close(); rmSync(dir, { recursive: true, force: true }); });
  const url = generar(dir);

  await t.test("carga sin errores ni red y con las cifras del fixture", async () => {
    const { pagina, errores, peticiones, dialogos } = await abrir(navegador, url, {}, "proyectos");
    assert.deepEqual(errores, []);
    assert.deepEqual(peticiones, []);
    assert.deepEqual(await valores(pagina), ["7", "610MW", "255MW", "900MWh"]);
    const cuerpo = await textoTodo(pagina);
    await irA(pagina, "proveedores");
    assert.match(cuerpo, /75,6 %/); // cobertura 680 / 900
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

  await t.test("la capacidad instalada va sobre los filtros, con gráfico, tabla y BESS como nota", async () => {
    for (const flags of [[], ["--sin-interno"]]) {
      const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, ...flags));
      assert.equal(await pagina.locator("#t-capacidad").innerText(), "Capacidad instalada por tecnología");
      assert.equal(await pagina.locator("#barra-estado").isVisible(), false); // sin filtros de estado en esta pestaña
      const graf = await pagina.locator("#capacidad-grafico").innerText();
      assert.match(graf, /40,6 GW/);
      assert.match(graf, /incluye 2\.782 MW \/ 13\.370 MWh de BESS/);
      assert.match(graf, /758 MW \/ 3\.438 MWh de baterías stand-alone/);
      const filas = await pagina.locator("#capacidad-grafico .cap-nombre").allInnerTexts();
      assert.deepEqual(filas, ["Solar fotovoltaica", "Térmica", "Hidráulica", "Eólica", "Otras ERNC", "Almacenamiento stand-alone"]);
      // el desglose en tabla está plegado y se abre a pedido
      assert.equal(await pagina.locator("#capacidad-tabla details").evaluate((d) => d.open), false);
      assert.equal(await pagina.locator("#capacidad-grafico svg.dona path").count(), 6);
      await pagina.locator("#capacidad-tabla summary").click();
      const tabla = await pagina.locator("#capacidad-tabla").innerText();
      assert.match(tabla, /Total general\s+40\.552/);
      // clic en Hidráulica: detalle embalse/pasada; volver restaura el total
      await pagina.locator('[data-clave="cap:hidraulica"]').click();
      const det = await pagina.locator("#capacidad-grafico").innerText();
      assert.match(det, /Embalse/); assert.match(det, /Pasada/); assert.equal(await pagina.locator("#capacidad-grafico svg.dona path").count(), 2); assert.match(det, /60 MW \/ 249 MWh de BESS/);
      assert.equal(await pagina.evaluate(() => document.activeElement.getAttribute("data-clave")), "cap:volver");
      await pagina.locator('[data-clave="cap:volver"]').click();
      assert.equal(await pagina.evaluate(() => document.activeElement.getAttribute("data-clave")), "cap:hidraulica");
      assert.match(await pagina.locator("#capacidad-grafico").innerText(), /40,6 GW/);
      // no depende del selector de estados
      await irA(pagina, "proyectos");
      await pagina.locator("#estados .chip >> nth=0").click();
      await irA(pagina, "capacidad");
      assert.match(await pagina.locator("#capacidad-grafico").innerText(), /40,6 GW/);
      assert.deepEqual(errores, []);
      assert.deepEqual(dialogos, []);
      await pagina.close();
    }
  });

  await t.test("la leyenda distingue deducido de inferencia", async () => {
    const { pagina, errores } = await abrir(navegador, url, {}, "proveedores");
    const ley = await pagina.locator("#leyenda-fuentes").innerText();
    assert.match(ley, /deducido del titular de una nota; cuenta en la cobertura/);
    assert.match(ley, /candidato por orden de la dueña, pendiente de revisión; cuenta en la cobertura/);
    assert.match(ley, /inferido de otras fuentes; no cuenta en la cobertura/);
    const cuerpo = await texto(pagina);
    assert.match(cuerpo, /Cuentan los datos confirmados y los «deducidos» o «candidatos» \(≈\); no cuentan las inferencias \(≈\) ni los «sin dato público»/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("sin potencia la capacidad dice sin dato", async () => {
    const { pagina, errores } = await abrir(navegador, generar(dir, "--sin-potencia"));
    assert.match(await pagina.locator("#capacidad-grafico").innerText(), /sin dato/);
    assert.equal(await pagina.locator("#capacidad-grafico .cap-fila").count(), 0);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("un nombre de tecnología hostil no inyecta HTML en la capacidad", async () => {
    const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, "--potencia-hostil"));
    assert.equal(await pagina.locator("#t-capacidad").locator("..").locator("img").count(), 0);
    await pagina.locator("#capacidad-tabla summary").click();
    assert.ok((await pagina.locator("#capacidad-tabla").innerText()).includes("<img src=x onerror=window.__hostil=1>"));
    assert.equal(await pagina.evaluate(() => window.__hostil), undefined);
    assert.deepEqual(errores, []);
    assert.deepEqual(dialogos, []);
    await pagina.close();
  });

  await t.test("la capacidad corregida lleva † con la nota como title y sin cambiar los totales", async () => {
    for (const flags of [[], ["--sin-interno"]]) {
      const { pagina, errores, dialogos } = await abrir(navegador, generar(dir, ...flags), {}, "proyectos");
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
    const { pagina, errores } = await abrir(navegador, url, {}, "proyectos");
    assert.equal(await filas(pagina), 7);
    await pagina.fill("#busqueda", "litoral");
    assert.equal(await filas(pagina), 1);
    await pagina.fill("#busqueda", "");
    // con "En Calificación" hay 112 proyectos: se muestran 100 y "Mostrar más" el resto
    await pagina.locator("#estados").getByRole("button", { name: /En Calificación/ }).click();
    assert.equal(await filas(pagina), 100);
    await pagina.click("#mostrar-mas");
    assert.equal(await filas(pagina), 112);
    assert.ok(await pagina.isHidden("#mostrar-mas"));
    // desmarcar todos los estados: "—" en las cifras, mensaje vacío y nunca NaN
    const marcado = pagina.locator("#estados .chip[aria-pressed=true]");
    while (await marcado.count()) await marcado.first().click();
    assert.deepEqual(await valores(pagina), ["—", "—", "—", "—"]);
    assert.ok(await pagina.isVisible("#vacio"));
    assert.ok(!(await textoTodo(pagina)).includes("NaN"));
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el foco del teclado se conserva al filtrar", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const activo = () => pagina.evaluate(() => document.activeElement.getAttribute("data-clave"));
    for (const [pestana, selector] of [
      ["proyectos", '#estados .chip >> nth=0'],
      ["proveedores", '#selector-constructora .chip >> nth=1'],
    ]) {
      await irA(pagina, pestana);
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
    const { pagina, errores } = await abrir(navegador, generar(dir, "--sin-interno"));
    assert.doesNotMatch(await textoTodo(pagina), /intern/i);
    await irA(pagina, "proveedores");
    const prov = await pagina.locator("#t-proveedores").locator("..").innerText();
    assert.match(prov, /66,7 %/); // 600 / 900: sin el BYD interno
    assert.match(prov, /fuente pública/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el mapa sigue los filtros: un marcador por proyecto con región conocida", async () => {
    const { pagina, errores, peticiones } = await abrir(navegador, url, {}, "mapa");
    assert.ok(await pagina.isVisible("#mapa-seccion"));
    const marcadores = () => pagina.locator("#mapa circle.proyecto").count();
    // selección por defecto = 7 proyectos, todos con región conocida
    assert.equal(await marcadores(), 7);
    assert.equal(await pagina.locator("#mapa-regiones .regiones-lista li").count(), 16);
    // sumar "En Construcción" agrega el proyecto de Los Ríos; "Aprobado" agrega el de Tarapacá
    await pagina.locator("#estados").getByRole("button", { name: /En Construcción/ }).click();
    assert.equal(await marcadores(), 8);
    await pagina.locator("#estados").getByRole("button", { name: /Aprobado/ }).click();
    assert.equal(await marcadores(), 9);
    // sin estados no queda ningún marcador
    const marcado = pagina.locator("#estados .chip[aria-pressed=true]");
    while (await marcado.count()) await marcado.first().click();
    assert.equal(await marcadores(), 0);
    assert.deepEqual(errores, []);
    assert.deepEqual(peticiones, []);
    await pagina.close();
  });

  await t.test("el mapa declara que es referencial, atribuye la fuente y tiene alternativa textual", async () => {
    const { pagina, errores } = await abrir(navegador, url, {}, "mapa");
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

  await t.test("el selector de tecnología del Mapa filtra los marcadores y aclara el BESS stand-alone", async () => {
    const { pagina, errores } = await abrir(navegador, url, {}, "mapa");
    const marcas = () => pagina.locator("#mapa circle.proyecto").count();
    const todas = await marcas();
    assert.ok(todas > 0);
    assert.match(await pagina.locator("#mapa-nota-bess").innerText(), /stand-alone/);
    await pagina.locator('[data-clave="mapa-tec:bess"]').click();
    const bess = await marcas();
    assert.ok(bess > 0 && bess < todas);
    assert.equal(await pagina.locator("#mapa-modo button:disabled").count(), 3);
    await pagina.locator('[data-clave="mapa-tec:todas"]').click();
    assert.equal(await marcas(), todas);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el tooltip de un marcador muestra el proyecto como texto", async () => {
    const { pagina, errores, dialogos } = await abrir(navegador, url, {}, "mapa");
    // el proyecto del nombre con </script> es de Atacama y mide 50 MW
    await pagina.evaluate(() => {
      const c = [...document.querySelectorAll("#mapa circle.proyecto")].find((n) => Math.abs(+n.getAttribute("r") - 3.54) < 0.02);
      const r = c.getBoundingClientRect();
      c.dispatchEvent(new PointerEvent("pointermove", { clientX: r.x + r.width / 2, clientY: r.y + r.height / 2, bubbles: true }));
    });
    assert.ok(await pagina.isVisible("#tooltip"));
    const tip = await pagina.locator("#tooltip").innerText();
    assert.ok(tip.includes(XSS), tip);
    assert.match(tip, /En Pruebas · BESS stand-alone · 50 MW · 50 MW almac\. · 200 MWh · Atacama/);
    assert.deepEqual(dialogos, []);
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("a 390 px el mapa no desborda y no es interminable", async () => {
    const { pagina, errores } = await abrir(navegador, url, { viewport: { width: 390, height: 844 } }, "mapa");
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
    for (const n of PESTANAS) {
      await irA(pagina, n);
      const { ancho, vista } = await pagina.evaluate(() => ({
        ancho: document.documentElement.scrollWidth, vista: window.innerWidth }));
      assert.ok(ancho <= vista, `pestaña ${n}: scrollWidth ${ancho} > ${vista}`);
    }
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("las pestañas muestran un panel a la vez, con teclado y hash", async () => {
    const { pagina, errores } = await abrir(navegador, url);
    const visibles = () => pagina.$$eval('[role=tabpanel]', (ns) => ns.filter((n) => !n.hidden).map((n) => n.id));
    assert.deepEqual(await visibles(), ["panel-capacidad"]);
    assert.equal(await pagina.getAttribute('[data-pestana="capacidad"]', "aria-selected"), "true");
    await pagina.locator('[data-pestana="capacidad"]').focus();
    await pagina.keyboard.press("ArrowRight");
    assert.deepEqual(await visibles(), ["panel-proyectos"]);
    assert.equal(await pagina.evaluate(() => document.activeElement.getAttribute("data-pestana")), "proyectos");
    assert.equal(await pagina.locator("#barra-estado").isVisible(), true);
    await pagina.keyboard.press("End");
    assert.deepEqual(await visibles(), ["panel-mapa"]);
    assert.equal(await pagina.evaluate(() => location.hash), "#mapa");
    assert.deepEqual(errores, []);
    await pagina.close();
  });

  await t.test("el top 10 de almacenamiento cambia con los estados", async () => {
    const { pagina, errores } = await abrir(navegador, url, {}, "proyectos");
    const nombres = () => pagina.$$eval("#top-bess svg.barras text:not(.cifra)", (ns) => ns.map((n) => n.textContent));
    const antes = await nombres();
    assert.ok(antes.length > 0 && antes.length <= 10);
    assert.match(antes[0], /^1\. /);
    // 400 MWh es el mayor de la selección por defecto
    assert.equal(await pagina.locator("#top-bess svg.barras text.cifra >> nth=0").textContent(), "400 MWh");
    await pagina.locator("#estados").getByRole("button", { name: /En Construcción/ }).click();
    await pagina.locator("#estados").getByRole("button", { name: /Aprobado/ }).click();
    assert.ok((await nombres()).length >= antes.length);
    const marcado = pagina.locator("#estados .chip[aria-pressed=true]");
    while (await marcado.count()) await marcado.first().click();
    assert.match(await pagina.locator("#top-bess").innerText(), /Sin estados seleccionados/);
    assert.deepEqual(errores, []);
    await pagina.close();
  });
});
