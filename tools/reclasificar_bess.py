"""Analisis de solo lectura: clasifica los BESS 'En Operación' del Mapa por la tecnología del proyecto
relacionado y compara con la Tabla 3 del boletín. Uso: python3 tools/reclasificar_bess.py [CSV] [SALIDA.csv]"""
import csv, sys, collections
ruta = sys.argv[1] if len(sys.argv) > 1 else "entrada/Mapa de Proyectos ACERA.csv"
salida = sys.argv[2] if len(sys.argv) > 2 else None
num = lambda x: float(x.replace(",", ".")) if x and x.replace(",", ".").replace(".", "", 1).isdigit() else 0.0
nm = lambda s: s.replace("\ufeff", "").strip().lower()
rows = list(csv.DictReader(open(ruta, encoding="utf-8-sig")))
by = {nm(r["Nombre"]): r for r in rows}
TEC = {"Solar fotovoltaica": "solar", "Eólica": "eolica"}
out, tot = [], collections.defaultdict(lambda: [0, 0.0, 0.0])
for r in rows:
    if r["Estado"] != "En Operación":
        continue
    mw, mwh = num(r["Potencia Almacenamiento [MW]"]), num(r["Capacidad Almacenamiento [MWh]"])
    if r["Tecnología"] == "BESS":
        txt = r["Proyecto Relacionado"].replace("\ufeff", "").strip()
        # el nombre completo puede traer comas ("..., Fase I"): primero entero, luego separado por comas
        rel = [txt] if nm(txt) in by else [x.strip() for x in txt.split(",") if x.strip()]
        ts = sorted({TEC.get(by[nm(x)]["Tecnología"], by[nm(x)]["Tecnología"]) for x in rel if nm(x) in by and by[nm(x)]["Tecnología"] != "BESS"})
        k = ts[0] if len(ts) == 1 else ("stand-alone" if not ts else "ambigua")
        if k == "stand-alone" and "alfalfal" in nm(r["Nombre"]):
            k = "hidraulica"  # sin relación declarada en el Mapa; Alfalfal es central hidráulica (AES Andes). Revisar.
        out.append([r["Nombre"].replace("\ufeff", ""), r["Titular"], mw, mwh, r["Proyecto Relacionado"].replace("\ufeff", ""), "|".join(ts), k])
    elif mw or mwh:
        k = TEC.get(r["Tecnología"], r["Tecnología"])
    else:
        continue
    t = tot[k]; t[0] += 1; t[1] += mw; t[2] += mwh
T3 = {"stand-alone": 758, "solar": 2782, "eolica": 73, "hidraulica": 60}  # boletín oct-26
if len(sys.argv) > 3 and sys.argv[3] == "nov":
    T3 = {"stand-alone": 758, "solar": 2989, "eolica": 73, "hidraulica": 60}  # boletín nov-26
print(f"{'clase':12}{'n':>4}{'MW Mapa':>10}{'MWh':>9}{'Tabla3':>8}{'dif':>8}")
for k in ["stand-alone", "solar", "eolica", "hidraulica"]:
    n, mw, mwh = tot.get(k, [0, 0, 0]); print(f"{k:12}{n:>4}{mw:>10.1f}{mwh:>9.0f}{T3[k]:>8}{mw - T3[k]:>8.1f}")
print("total", round(sum(v[1] for v in tot.values()), 1), "vs", sum(T3.values()))
if salida:
    with open(salida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(["nombre", "titular", "mw", "mwh", "proyecto_relacionado", "tecnologia_relacionada", "clase_propuesta"]); w.writerows(out)
