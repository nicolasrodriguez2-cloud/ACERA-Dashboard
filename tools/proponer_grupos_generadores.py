"""Propuesta titular -> grupo generador (genera datos/grupos_generadores.csv). Solo biblioteca estándar.

Evidencias: `nombre` (reglas de grupos_titular.csv o el nombre de la marca en la razón social),
`socio_acera` (columna "Socio ACERA" del mapa; es una relación, no prueba propiedad).
Uso: PYTHONPATH=src python3 tools/proponer_grupos_generadores.py
"""
import csv, collections
from acera.generadoras import cargar_reglas, grupo_de
from acera.normalizar import normalizar

CANON = {"AES Chile": "AES Andes", "Atlas Renewable Energy": "Atlas", "Sphera Energy": "SPH",
         "OpdEnergy": "OPDE", "GPG Chile": "GPG", "Zelestra": "Zelestra", "JINKO POWER": "Jinko Power",
         "Austria Energy": "Austria Energy", "EDPR CHILE": "EDPR", "REPSOL": "Repsol", "CIP": "CIP",
         "Mytilineos": "Metlen (ex Mytilineos)", "DPP Holding Chile": "DPP Holding"}
# socios del mapa que son proveedor/constructor/ingeniería: no se asignan como dueños
NO_DUENO = {"Sungrow", "Trina Solar", "Canadian Solar", "Enertis Chile", "Icafal Lancuyen Spa", "Grupotec",
            "DISA Chile", "Cielpanel", "Curie", "Sied", "Enfragen", "ENLIGHT", "Esolar Chile", "Energy Kitchen",
            "Nala Renewables Chile", "Carbon Free"}
# Verificados con fuente pública (búsqueda 2026-12-29). La cita es el TÍTULO literal de la fuente.
VERIF = {
 "Solar Oriente SpA": ("AES Andes", "prensa", "https://www.reporteminero.cl/noticia/noticias/2026/07/tribunal-ambiental-acoge-reclamacion-parque-solar-oriente-aes-andes-tarapaca", "Tribunal Ambiental acoge reclamación contra aprobación de Parque Solar Oriente de AES Andes"),
 "San Carlos SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q3/AES-Andes-3Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (San Carlos SpA, ex Apatama Solar SpA, subsidiaria desde 25-08-2023)"),
 "Energía Eólica Paposo SpA": ("AES Andes", "prensa", "https://eldesconcierto.cl/reportajes/el-vinculo-las-empresas-del-embajador-andres-ergas-la-generadora-electrica-estadounidense-aes-andes-n5461164", "El vínculo de las empresas del embajador Andrés Ergas con la generadora eléctrica estadounidense AES Andes"),
 "CI GMF II Llanura Solar ProjectCo SpA": ("CIP", "prensa", "https://www.bnamericas.com/en/news/they-unanimously-approve-the-hybrid-llanura-solar-project-which-will-deliver-renewable-energy-day-and-night-from-antofagasta", "Hybrid Llanura Solar project wins unanimous approval, will deliver renewable energy day and night from Antofagasta"),
 "Parque Eólico Antofagasta SPA": ("Repsol", "empresa", "https://www.repsol.com/en/press-room/press-releases/2025/repsol-starts-producing-electricity-antofagasta/index.cshtml", "Repsol starts producing electricity at the company's largest wind farm, located in Chile"),
 "Parque Solar Llanos de Marañón SpA": ("FRV", "prensa", "https://www.energias-renovables.com/fotovoltaica/frv-da-un-paso-mas-en-el-20220331", "FRV da un paso más en el proyecto solar fotovoltaico Llanos de Marañón en Chile"),
 "Vientos de Taltal SpA": ("EDPR", "prensa", "https://www.pv-magazine-latam.com/2025/03/13/edp-presenta-a-evaluacion-ambiental-en-chile-el-parque-hibrido-eolico-solar-vientos-de-taltal-de-539-mw/", "EDP presenta a evaluación ambiental en Chile el parque híbrido eólico-solar Vientos de Taltal, de 539 MW"),
 "BESS del Desierto SpA": ("Atlas", "prensa", "https://www.energy-storage.news/ipp-atlas-inaugurates-800mwh-first-large-scale-standalone-bess-in-chile/", "IPP Atlas inaugurates 800MWh 'first large-scale standalone BESS' in Chile"),
 "EMPRESA ELÉCTRICA ANGAMOS S.A.": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Andes Solar SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Andes Solar II SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Energía Eólica Pampas SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias) (participación 75,5% en 2022)"),
 "Energía Eólica San Matías SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Energía Eólica Mesamávida SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Bolero SpA": ("AES Andes", "empresa", "https://s27.q4cdn.com/957035463/files/doc_financials/2025/q4/AES-Andes-4Q-2025-Estados-Financieros.pdf", "AES Andes S.A. y Subsidiarias Estados Financieros Consolidados (lista de subsidiarias)"),
 "Parque Solar Las Cunas SpA": ("FRV", "prensa", "https://newenergyevents.com/frvs-us716-million-las-cunas-solar-project-approved-in-chiles-atacama-region/", "FRV's US$716 million Las Cunas solar project approved in Chile's Atacama region"),
 "Parque Eólico Loncualhue SpA": ("FRV", "empresa", "https://frv.com/en/projects/loncualhue/", "Loncualhue - FRV"),
 "Parque Solar Fotovoltaico Sol del Desierto SpA": ("Atlas", "empresa", "https://atlasrenewableenergy.com/news-and-insights/atlas-renewable-energys-sol-del-desierto-solar-plant-244-mwp-in-chile-will-avoid-co2-emissions-equivalent-to-47-thousand-vehicles-per-year/", "Atlas Renewable Energy's Sol del Desierto Solar Plant (244 MWp) in Chile will avoid CO2 Emissions Equivalent to 47 Thousand Vehicles per Year"),
 "Javiera SpA": ("Atlas", "empresa", "https://atlasrenewableenergy.com/projects/", "Our Footprint (Atlas: planta Javiera, Atacama)"),
}
CG = ("ContourGlobal", "empresa", "https://grenergy.eu/wp-content/uploads/2024/12/pr-grenergy-sells-a-portfolio-of-projects-representing-23-of-oasis-de-atacama-for-up-to-us962-million.pdf", "Grenergy sells a portfolio of projects representing 23% of Oasis de Atacama for up to US$962 million")
VERIF.update({"GR Chañar SpA": CG, "Parque Eólico Quillagua SpA": CG, "Parque Fotovoltaico Nuevo Quillagua SpA": CG})
# Operador distinto de la dueña. Dato aportado por Nicolas (comercial); sin fuente pública hallada -> no_verificado.
OPER = {normalizar(k): ("Grenergy", "no_verificado", "", "Opera según Nicolas (30-12-2026); sin fuente pública hallada")
        for k in ("GR Chañar SpA", "Parque Eólico Quillagua SpA", "Parque Fotovoltaico Nuevo Quillagua SpA")}
VERIF = {normalizar(k): v for k, v in VERIF.items()}
num = lambda x: float((x or "0").replace(",", ".") or 0)
R = cargar_reglas("datos/grupos_titular.csv")
filas = list(csv.DictReader(open("entrada/Mapa de Proyectos ACERA.csv", encoding="utf-8-sig")))
por = collections.OrderedDict()
for x in filas:
    t = x["Titular"].strip()
    d = por.setdefault(normalizar(t), {"t": t, "n": 0, "mw": 0.0, "so": collections.Counter(), "url": {}, "g": None})
    d["n"] += 1; d["mw"] += num(x["Potencia Neta [MW]"]) or num(x["Potencia Almacenamiento [MW]"])
    s = x["Socio ACERA"].strip()
    if s: d["so"][s] += 1; d["url"].setdefault(s, x["Url Socio ACERA"].strip())
    d["g"] = grupo_de(x["Titular"], R)
NEW = {
 "Sol del Loa SpA": ("Generadora Metropolitana", "prensa", "https://www.df.cl/empresas/energia/generadora-metropolitana-recibe-aprobacion-para-planta-solar-de-casi-us", "Generadora Metropolitana recibe aprobación para planta solar de casi US$ 500 millones"),
 "AR Changos Solar SpA": ("AR Energía", "prensa", "https://www.pv-magazine-latam.com/2021/07/29/ar-energia-chile-recibe-aprobacion-para-una-planta-de-47129-mwp-en-chile/", "AR Energía Chile recibe aprobación para una planta de 471,29 MWp en Chile"),
 "BESS El Salado SpA": ("Flexen", "empresa", "https://www.bnamericas.com/es/perfil-empresa/bess-el-salado-spa", "BNamericas - BESS El Salado SpA (BESS El Salado)"),
 "BESS HALCÓN 20 SpA": ("Oenergy", "empresa", "https://www.bnamericas.com/en/company-profile/bess-halcon-20-spa", "BNamericas - BESS Halcón 20 SpA (BESS Halcón 20)"),
 "Mirador del Sur SPA": ("Factor Energía", "prensa", "https://www.nuevopoder.cl/factor-energia-ingresa-inversion-eolica-por-us-650-mills-en-los-muermos/", "Factor Energía ingresa inversión eólica por US$ 650 mills. en Los Muermos"),
 "Parque Eólico Las Fresias SpA": ("RWE", "prensa", "https://ladiscusion.cl/parque-eolico-de-43-aerogeneradores-se-emplazara-en-predios-forestales-de-yungay/", "Parque eólico de 43 aerogeneradores se emplazará en predios forestales de Yungay"),
}
VERIF.update({normalizar(k): v for k, v in NEW.items()})
# Probables con fuente parcial o contradictoria (no verificados)
PROB = {"PAUNA SOLAR SPA": ("Engie", "Carta Coordinador 2025 la ve de Engie; Statkraft la desarrolló"),
        "AR Coihue SpA": ("AR Energía", "solo prefijo AR; sin fuente"), "AR Cerro Tigre SpA": ("AR Energía", "solo prefijo AR; sin fuente"),
        "BESS Pueblo Hundido SpA": ("Flexen", "dos medios la vinculan a Flexen; otro a Eolia Sur"),
        "BESS HALCÓN 18 SPA": ("Oenergy", "misma familia BESS Halcón (Oenergy)"),
        "Aguila Mora SPA": ("Antuko", "BNamericas: pertenece a Antuko Comercialización; sin URL guardada"),
        "Alto Los Muermos": ("Factor Energía", "Nueva Minería lo atribuye a Factor Energía; Ex-Ante habla de capital chino")}
PROB = {normalizar(k): v for k, v in PROB.items()}
# Registro del Ministerio de Energía (oficial): proyecto -> grupo; vale si el grupo difiere del titular
REG = {}
for r in csv.DictReader(open("datos/registro_ministerio.csv", encoding="utf-8-sig")):
    if r["grupo"].strip():
        REG[normalizar(r["nombre"].lstrip("\ufeff"))] = (r["grupo"].strip(), r["mes"], r["nombre"].lstrip("\ufeff"))
for x in filas:
    h = REG.get(normalizar(x["Nombre"].lstrip("\ufeff")))
    k = normalizar(x["Titular"].strip())
    if h and normalizar(h[0]) != k and k not in VERIF and not grupo_de(x["Titular"], R):
        VERIF[k] = (h[0], "oficial", "datos/registro_ministerio.csv",
                    f"Registro Ministerio de Energía {h[1]}: {h[2]} -> {h[0]}")
out = []
for k, d in por.items():
    so = d["so"]
    if normalizar(d["t"]) in VERIF:
        g, clase, url, cita = VERIF[normalizar(d["t"])]
        o = OPER.get(normalizar(d["t"]), ("", "", "", ""))
        out.append(dict(titular=d["t"], grupo=g, evidencia="fuente_publica", estado="verificado", fuente_clase=clase,
                        fuente_url=url, cita=cita, proyectos=d["n"], mw=round(d["mw"], 1),
                        nota="titular confirmado como filial del grupo", operador=o[0], operador_estado=o[1], operador_nota=o[3]))
        continue
    if d["g"]:
        ev, est, g, cita, url, nota = "nombre", "verificado", d["g"], f"Titular: {d['t']}", "", "regla grupos_titular.csv"
    elif normalizar(d["t"]) in PROB:
        g, nota = PROB[normalizar(d["t"])]
        ev, est, cita, url = "busqueda", "no_verificado", "Fuente parcial", ""
    elif len(so) == 1:
        s = next(iter(so)); url = d["url"][s]
        if s in NO_DUENO:
            ev, est, g, nota = "socio_acera", "no_verificado", "", f"socio '{s}' es proveedor/constructor; dueño sin dato público"
        else:
            g = CANON.get(s, s); ev = "socio_acera"
            est = "no_verificado"; nota = "socio ACERA vinculado al proyecto; falta fuente de propiedad"
        cita = f"Socio ACERA: {s}"
    elif len(so) > 1:
        ev, est, g, cita, url, nota = "socio_acera", "no_verificado", "", "Socios: " + "; ".join(so), "", "socios en conflicto"
    else:
        continue
    out.append(dict(titular=d["t"], grupo=g, evidencia=ev, estado=est, fuente_clase="oficial" if ev == "nombre" else "inferencia",
                    fuente_url=url, cita=cita, proyectos=d["n"], mw=round(d["mw"], 1), nota=nota))
    out[-1].update(operador="", operador_estado="", operador_nota="")
out.sort(key=lambda r: (-r["mw"]))
with open("datos/grupos_generadores.csv", "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
tot_n, tot_mw = len(filas), sum(num(x["Potencia Neta [MW]"]) or num(x["Potencia Almacenamiento [MW]"]) for x in filas)
print(f"total {tot_n} proy, {tot_mw:.0f} MW")
for est in ("verificado", "no_verificado"):
    for conG in (True, False):
        s = [r for r in out if r["estado"] == est and bool(r["grupo"]) == conG]
        print(est, "con grupo" if conG else "sin grupo", len(s), "titulares", sum(r["proyectos"] for r in s), "proy", round(sum(r["mw"] for r in s)), "MW")
