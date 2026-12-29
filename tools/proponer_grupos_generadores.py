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
out = []
for k, d in por.items():
    so = d["so"]
    if d["g"]:
        ev, est, g, cita, url, nota = "nombre", "verificado", d["g"], f"Titular: {d['t']}", "", "regla grupos_titular.csv"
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
out.sort(key=lambda r: (-r["mw"]))
with open("datos/grupos_generadores.csv", "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
tot_n, tot_mw = len(filas), sum(num(x["Potencia Neta [MW]"]) or num(x["Potencia Almacenamiento [MW]"]) for x in filas)
print(f"total {tot_n} proy, {tot_mw:.0f} MW")
for est in ("verificado", "no_verificado"):
    for conG in (True, False):
        s = [r for r in out if r["estado"] == est and bool(r["grupo"]) == conG]
        print(est, "con grupo" if conG else "sin grupo", len(s), "titulares", sum(r["proyectos"] for r in s), "proy", round(sum(r["mw"] for r in s)), "MW")
