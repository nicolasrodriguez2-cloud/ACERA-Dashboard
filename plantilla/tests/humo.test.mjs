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
  pagina.on("request", (r) => { if (r.url() !== url) peticiones.push(r.url()); });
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
  const url = generar(dir);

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
    const { pagina, errores } = await abrir(navegador, generar(dir, "--sin-interno"));
    assert.doesNotMatch(await texto(pagina), /intern/i);
    const prov = await pagina.locator("#t-proveedores").locator("..").innerText();
    assert.match(prov, /66,7 %/); // 600 / 900: sin el BYD interno
    assert.match(prov, /fuente pública/);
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
});
