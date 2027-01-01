"""Render an offline comparison from the aggregate V4 report."""
import argparse
from html import escape
import json
from pathlib import Path

GROUPS = {"V3":"Technical", "V4.1":"+ Futures", "V4.2":"+ India VIX", "combined":"+ Both"}
MODELS = {"ridge":"Ridge","logistic":"Logistic","rolling60":"Rolling 60","xgboost":"XGBoost"}


def pct(x):
    return "—" if x is None else f"{100*x:.2f}%"


def delta(x, scale=100):
    lo,hi = x["interval95"]
    return f'{x["delta"]*scale:+.2f} [{lo*scale:+.2f}, {hi*scale:+.2f}]'


def render(report):
    results = report["results"]
    html = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Athena | V4 development experiments</title>
<style>
body{max-width:1080px;margin:3vw auto;padding:16px;background:#f6f9fb;color:#163048;font:16px/1.5 system-ui}
section{overflow-x:auto}table{background:white;width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:9px;text-align:right;border-bottom:1px solid #dee8ef;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{background:#14334b;color:white}
summary{cursor:pointer;color:#006858;font-weight:650;font-size:1.4em}
details{margin:20px 0;padding:16px;background:white;border:1px solid #d5e2e9;border-radius:12px}
h3{margin:26px 0 8px}small{overflow-wrap:anywhere}meter{display:block;width:100%}
</style><main><small>ATHENA / OFFLINE RESEARCH</small>
<h1>What do futures and India VIX add?</h1>"""]
    html.append(f'<p>{len(report["development"])} development dates · {report["initial"]} initial '
                f'training dates · refit every {report["step"]} sessions · '
                f'{len(report["reserved"])} dates reserved</p>')
    html.append("<p>All comparisons use identical dates. Changes are paired daily differences "
                "against the same model with technical inputs alone. Brackets show exploratory "
                "95% intervals from five-session block resampling. Multiple comparisons are unadjusted.</p>")

    def table(headers, rows):
        html.append("<section><table><tr>"+"".join(f"<th>{h}</th>" for h in headers)+"</tr>")
        for row in rows:
            html.append("<tr>"+"".join(f"<td>{x}</td>" for x in row)+"</tr>")
        html.append("</table></section>")

    for h in ("90","60","120"):
        d = {k:results[k]["direction"][h] for k in GROUPS}
        html.append(f'<details{" open" if h=="90" else ""}><summary>{h} minutes · '
                    f'{d["V3"]["windows"]:,} non-flat windows</summary>')
        html.append("<h3>Direction</h3><p>Meters span 45–55% accuracy. Changes are in percentage points.</p>")
        table(["Inputs","Model","Accuracy","Balanced","Change [95% interval]","ROC-AUC"],
              ([label,title,f'{pct(m["accuracy"])}<meter min=".45" max=".55" value="{m["accuracy"]}"></meter>',
                pct(m["balanced_accuracy"]),delta(m["vs_v3"]),
                f'{m["confidence"]["roc_auc"]:.4f}' if "confidence" in m else "—"]
               for name,title in MODELS.items() for k,label in GROUPS.items()
               for m in [d[k]["metrics"][name]]))
        html.append("<h3>Confidence and calibration</h3><p>Coverage and accuracy at 60% raw confidence "
                    "or higher. Lower Brier scores are better. All three Brier columns use matched "
                    "dates after the calibration warm-up. A constant 50% forecast scores 0.2500.</p>")
        table(["Inputs","Model","Coverage","Accuracy","Raw","Platt","Isotonic"],
              ([label,title,pct(c["coverage"]),pct(c["accuracy"]),
                *[f'{s[key]["brier"]:.5f}' for key in ("raw","platt","isotonic")]]
               for name,title in MODELS.items() if name!="ridge" for k,label in GROUPS.items()
               for c in [d[k]["metrics"][name]["confidence60"]]
               for s in [d[k]["calibration"][name]["scores"]]))
        html.append("<h3>Three-class outcomes</h3><p>Expanding logistic regression with a fixed "
                    "neutral band and a separate volatility-based first-hit target.</p>")
        table(["Inputs","Neutral","Majority","First hit","Majority","First-hit change (pp)"],
              ([label,pct(d[k]["neutral"]["accuracy"]),pct(d[k]["neutral"]["majority"]),
                pct(row["accuracy"]),pct(row["majority"]),delta(row["vs_v3"])]
               for k,label in GROUPS.items() for row in [d[k]["first_hit"]]))
        html.append(f'<h3>Range forecasts · {results["V3"]["range_windows"]:,} common windows</h3>'
                    '<p>First two rows are the original benchmarks. Remaining rows use the same '
                    'depth-four tree. Mean absolute errors are in basis points. Lower is better. '
                    'Coverage target is 80%.</p>')
        rows = []
        for k,label in [("historical","Historical"),("volatility_scaled","Volatility scaled"),*GROUPS.items()]:
            model = results.get(k)
            scores = model["range"][h] if model else report["benchmarks"][k][h]
            rows.append([("Tree "+label if model else label),
                         *[f'{scores[t]["median_mae"]*10000:.2f}' for t in
                           ("max_up_return","max_down_return","future_range")],
                         pct(scores["future_range"]["coverage80"]),
                         delta(model["vs_v3_tree"][h]["future_range"]["median_mae"],10000) if model else "—"])
        table(["Method","Rise","Fall","Range","Coverage","Range change vs tree (bp)"],rows)
        html.append("</details>")
    html.append("<p>Reconstructed bars assume immediate availability at close. Overlapping windows "
                "are correlated. No transaction costs, executable option fills or paper results are included.</p>")
    for key in ("dataset_id","context_id"):
        html.append(f'<small>{key} · {escape(report[key])}</small><br>')
    return "".join(html)+"</main></html>"


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    folder = parser.parse_args().folder
    report = json.loads((folder/"report.json").read_text(encoding="utf8"))
    (folder/"report.html").write_text(render(report),encoding="utf8")
