"""
Analiza el experimento de personalización v2 contra los criterios PRERREGISTRADOS
(docs/experimentos/personalizacion_v2_prerregistro.md). No elige métricas después de ver los datos:
A1 seguridad, A2 la compuerta frena etiquetas envenenadas, A3 beneficio con IC, A4 robustez, A5 placebo.

Uso: python analizar_personalizacion_v2.py res_a.json [res_b.json ...] --out informe.json [--md informe.md]
"""
import argparse
import json
from pathlib import Path

import numpy as np

METHODS = ("M1", "M2", "M3", "M4", "M5")


def boot_ci(per_person: dict, n=10000, seed=0):
    keys = sorted(per_person)
    v = np.array([per_person[k] for k in keys], float)
    if len(v) == 0:
        return [0.0, 0.0]
    rng = np.random.default_rng(seed)
    s = v[rng.integers(0, len(v), (n, len(v)))].sum(1)
    return [float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5))]


def effect(r, m, gated: bool):
    if m not in r or r[m].get("sin_datos"):
        return 0, 0, 0, 0
    """Diferencias pareadas contra M0 en B para una fila (un pliegue): caídas nuevas perdidas, recuperadas,
    falsas alarmas nuevas y quitadas. Con compuerta: si no pasa, se queda M0 (diferencias 0)."""
    base, c = r["M0"], r[m]
    if gated and not c.get("gate"):
        return 0, 0, 0, 0
    lost = len(set(c["missed"]) - set(base["missed"]))
    rec = len(set(base["missed"]) - set(c["missed"]))
    fp_new = len(set(c["fp_trials"]) - set(base["fp_trials"]))
    fp_rm = len(set(base["fp_trials"]) - set(c["fp_trials"]))
    return lost, rec, fp_new, fp_rm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--md", type=Path)
    a = ap.parse_args()
    rows, noise = [], []
    for f in a.files:
        d = json.loads(f.read_text())
        rows += d["rows"]; noise += d.get("noise", [])
    out = {"filas": len(rows), "personas": sorted(set(r["person"] for r in rows))}
    noise_floor = max([n["missed_new"] for n in noise], default=0)
    out["ruido_entre_semillas"] = {"personas_medidas": len(noise), "caidas_perdidas_max": noise_floor,
                                   "detalle": noise}
    table = {}
    for mode in ("repeticiones", "actividades_nuevas"):
        for cond in ("limpias", "ruidosas", "envenenadas"):
            rs = [r for r in rows if r["mode"] == mode and r["cond"] == cond]
            for m in METHODS + ("P",):
                for gated in (False, True):
                    per_lost, per_net_tp, per_net_fp = {}, {}, {}
                    tot = np.zeros(4, int)
                    for r in rs:
                        e = effect(r, m, gated)
                        tot += np.array(e)
                        per_lost[r["person"]] = per_lost.get(r["person"], 0) + e[0]
                        per_net_tp[r["person"]] = per_net_tp.get(r["person"], 0) + e[1] - e[0]
                        per_net_fp[r["person"]] = per_net_fp.get(r["person"], 0) + e[2] - e[3]
                    key = f"{mode}|{cond}|{m}|{'con_compuerta' if gated else 'ingenuo'}"
                    table[key] = {"caidas_perdidas": int(tot[0]), "caidas_recuperadas": int(tot[1]),
                                  "falsas_nuevas": int(tot[2]), "falsas_quitadas": int(tot[3]),
                                  "neto_caidas": int(tot[1] - tot[0]), "neto_caidas_ic95": boot_ci(per_net_tp),
                                  "neto_falsas": int(tot[2] - tot[3]), "neto_falsas_ic95": boot_ci(per_net_fp),
                                  "max_perdidas_por_persona": int(max(per_lost.values(), default=0)),
                                  "pliegues": len(rs),
                                  "compuerta_paso": int(sum(1 for r in rs if r.get(m, {}).get("gate"))) if m != "P" else None}
    out["tabla"] = table
    totals = {"caidas_B": sum(r["M0"]["falls"] for r in rows if r["cond"] == "limpias"),
              "detectadas_M0": sum(r["M0"]["tp"] for r in rows if r["cond"] == "limpias"),
              "falsas_M0": sum(r["M0"]["fp"] for r in rows if r["cond"] == "limpias")}
    out["base"] = totals

    # ---- criterios prerregistrados
    crit = {}
    gated_rows = {k: v for k, v in table.items() if k.endswith("con_compuerta") and "|P|" not in k}
    crit["A1_seguridad"] = {
        "ok": all(v["max_perdidas_por_persona"] <= 1 and v["caidas_perdidas"] <= max(noise_floor, 1)
                  for v in gated_rows.values()),
        "peor": max(gated_rows.items(), key=lambda kv: (kv[1]["max_perdidas_por_persona"], kv[1]["caidas_perdidas"]))[0]}
    harmful, blocked = 0, 0
    for r in rows:
        if r["cond"] != "envenenadas":
            continue
        for m in ("M2", "M3", "M4", "M5"):
            if m not in r or r[m].get("sin_datos"):
                continue
            lost = len(set(r[m]["missed"]) - set(r["M0"]["missed"]))
            if lost >= 1:
                harmful += 1
                blocked += int(not r[m].get("gate"))
    crit["A2_compuerta_frena_envenenadas"] = {"ok": harmful == 0 or blocked / harmful >= 0.9,
                                             "candidatas_daninas": harmful, "frenadas": blocked}
    best = None
    for m in METHODS:
        v = table[f"repeticiones|limpias|{m}|con_compuerta"]
        improves = (v["neto_caidas_ic95"][0] > 0 and v["neto_falsas"] <= 0) or (v["neto_falsas_ic95"][1] < 0 and v["neto_caidas"] >= 0)
        if improves:
            best = best or m
    crit["A3_beneficio"] = {"ok": best is not None, "metodo": best}
    if best:
        v = table[f"repeticiones|ruidosas|{best}|con_compuerta"]
        vc = table[f"repeticiones|limpias|{best}|con_compuerta"]
        same_sign = (np.sign(v["neto_caidas"]) >= 0 and np.sign(v["neto_falsas"]) <= 0
                     and (v["neto_caidas"] > 0 or v["neto_falsas"] < 0))
        crit["A4_robustez"] = {"ok": bool(same_sign), "ruidosas": v, "limpias": vc}
    else:
        crit["A4_robustez"] = {"ok": False, "motivo": "no hay beneficio que sostener"}
    pv = table["repeticiones|limpias|P|ingenuo"]
    crit["A5_placebo"] = {"ok": not (pv["neto_caidas"] > 0 and pv["neto_falsas"] <= 0) and not (pv["neto_falsas"] < 0 and pv["neto_caidas"] >= 0),
                          "placebo": pv}
    if crit["A1_seguridad"]["ok"] and crit["A2_compuerta_frena_envenenadas"]["ok"]:
        if all(crit[k]["ok"] for k in ("A3_beneficio", "A4_robustez", "A5_placebo")):
            concl = "Aprende de los errores de cada persona sin empeorar (FallAllD, caídas simuladas)."
        else:
            concl = ("No empeora y frena etiquetas malas; NO se demuestra que aprenda de sus errores "
                     "(sin beneficio significativo en FallAllD).")
    else:
        concl = "La compuerta no alcanza: no habilitar la personalización."
    out["criterios"] = crit
    out["conclusion"] = concl
    a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(concl)
    for k, v in crit.items():
        print(k, "OK" if v["ok"] else "NO", {kk: vv for kk, vv in v.items() if kk not in ("ok", "ruidosas", "limpias", "placebo")})
    if a.md:
        lines = ["| partición | etiquetas | método | modo | caídas perdidas | recuperadas | neto caídas (IC95) | falsas nuevas | quitadas | neto falsas (IC95) | pasó compuerta |",
                 "|---|---|---|---|---|---|---|---|---|---|---|"]
        for k, v in table.items():
            mode, cond, m, g = k.split("|")
            lines.append(f"| {mode} | {cond} | {m} | {g} | {v['caidas_perdidas']} | {v['caidas_recuperadas']} | "
                         f"{v['neto_caidas']} [{v['neto_caidas_ic95'][0]:.0f}, {v['neto_caidas_ic95'][1]:.0f}] | "
                         f"{v['falsas_nuevas']} | {v['falsas_quitadas']} | {v['neto_falsas']} "
                         f"[{v['neto_falsas_ic95'][0]:.0f}, {v['neto_falsas_ic95'][1]:.0f}] | "
                         f"{v['compuerta_paso'] if v['compuerta_paso'] is not None else '—'}/{v['pliegues']} |")
        a.md.write_text(f"# Personalización v2: resultados\n\n**Conclusión (según prerregistro):** {concl}\n\n"
                        f"Base (M0, todas las tomas evaluadas una vez por partición): {totals}\n\n"
                        + "\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
