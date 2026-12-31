"""Standalone local report for the technical walk-forward experiment."""
from html import escape


def percent(x):
    return f"{100*x:.2f}%"


def interval(effect):
    low,high = effect["interval95"]
    return f'{100*effect["delta"]:+.2f} [{100*low:+.2f}, {100*high:+.2f}]'


def bars(values, scale, unit):
    parts = []
    for key,value in values.items():
        width = min(abs(value)/scale*50,50)
        left = 50-width if value < 0 else 50
        color = "#b9472b" if value < 0 else "#007965"
        parts.append(f'<div class="row"><span>{escape(key)}</span>'
                     f'<div class="track"><i style="left:{left}%;width:{width}%;background:{color}"></i></div>'
                     f'<b>{value:+.2f} {unit}</b></div>')
    return "".join(parts)


def confidence_tables(results, models):
    html = ["<h2>Raw forecast confidence</h2><p>Confidence is the probability assigned "
            "to the predicted direction, not to a profitable trade. Coverage is the share of "
            "non-flat calls. Bands include the lower bound; the last includes 100%. "
            "Top groups are retrospective, including ties. Dashes mean no estimate.</p>"]
    for horizon,result in results.items():
        for key,metrics in result["confidence"].items():
            auc = metrics["roc_auc"]
            html.append(f'<details><summary>{horizon} min · {models[key]}</summary>'
                        f'<p>Brier {metrics["brier"]:.4f} · Log loss {metrics["log_loss"]:.4f} · '
                        f'ROC-AUC {format(auc,".4f") if auc is not None else "—"}</p>'
                        '<table><tr><th>Band (%)</th><th>Calls</th><th>Sessions</th>'
                        '<th>Coverage</th><th>Mean confidence</th><th>Accuracy</th></tr>')
            for label,row in (metrics["bands"] | metrics["ranked"]).items():
                html.append(f'<tr><td>{escape(label)}</td><td>{row["calls"]}</td>'
                            f'<td>{row["sessions"]}</td><td>{percent(row["coverage"])}</td>')
                for field in ("confidence","accuracy"):
                    value = row[field]
                    html.append('<td>—</td>' if value is None else
                                f'<td>{percent(value)}<br><meter min="0" max="1" value="{value}"></meter></td>')
                html.append("</tr>")
            html.append("</table>")
            calibrated = result["calibration"][key]
            html.append(f'<p>Matched calibration: {calibrated["calls"]} calls over '
                        f'{calibrated["sessions"]} sessions. Only earlier forward calls train the calibrators.</p>')
            if calibrated["scores"]:
                html.append("<table><tr><th>Method</th><th>Brier</th><th>Log loss</th></tr>")
                for method,scores in calibrated["scores"].items():
                    html.append(f'<tr><td>{method}</td><td>{scores["brier"]:.4f}</td>'
                                f'<td>{scores["log_loss"]:.4f}</td></tr>')
                html.append("</table>")
            html.append("</details>")
    return "".join(html)


def research_checks(report):
    html = []
    audit = report.get("selection_audit")
    if audit:
        html.append("<h2>Session exclusions</h2><p>Reason counts can overlap: "
                    + escape(str(audit["reasons"])) + ".</p>")
        html.append(f'<p>Full sessions through {escape(audit["through"])}: median absolute '
                    'first-open to last-close movement, excluding reserved dates.</p>')
        for group,row in audit["moves"].items():
            value = row["median_absolute_bps"]
            move = "unavailable" if value is None else f"{value:.1f} bp"
            html.append(f'<p>{group}: {move} ({row["measured"]}/{row["full_sessions"]} measured)</p>')
    html.append("<h2>Movement labels</h2><p>Both models score the same windows including neutral "
                "outcomes. Binary training omits neutral labels. Barrier results require v2 or later.</p>"
                "<table><tr><th>Minutes / target</th><th>Calls</th><th>Excluded</th>"
                "<th>Skipped</th><th>Binary</th><th>With neutral</th></tr>")
    for horizon,result in report["results"].items():
        for name,row in result["movement"].items():
            label = "±0.20%" if name == "neutral" else "First barrier"
            html.append(f'<tr><td>{horizon} / {label}</td><td>{row["calls"]}</td>'
                        f'<td>{row["excluded"]}</td><td>{row["skipped"]}</td>')
            for metric in ("binary_accuracy","accuracy"):
                html.append("<td>—</td>" if row[metric] is None else f"<td>{percent(row[metric])}</td>")
            html.append("</tr>")
    html.append("</table>")
    return "".join(html)


def render(report):
    results = report["results"]
    primary = results[90]
    models = dict(majority="Training majority",ridge="Ridge",logistic_4="Logistic · 4",
                  logistic_12="Logistic · 12",rolling60="Logistic · last 60",xgboost="XGBoost")
    html = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Athena | NIFTY technical study</title>
<style>
body{max-width:870px;margin:4vw auto;padding:1rem;color:#153349;font:16px/1.5 system-ui}
h1,h2{line-height:1.2}h2{margin-top:2em}table{width:100%;border-collapse:collapse}
th,td{padding:.6em .3em;text-align:right;border-bottom:1px solid #dae5e8}
th:first-child,td:first-child{text-align:left}code{overflow-wrap:anywhere}
.row{display:grid;grid-template-columns:30% 50% 20%;align-items:center;padding:.25em 0}
.track{height:1.1em;background:linear-gradient(to right,#eef3f5 49.8%,#69828e 50%,#eef3f5 50.2%)}
i{display:block;position:relative;height:100%}b{text-align:right}small{color:#466779}
@media(max-width:600px){body{font-size:12px;padding:6px}.row{font-size:11px}}
</style><main><small>ATHENA &nbsp; / &nbsp; OFFLINE RESEARCH</small>
<h1>NIFTY direction from technical indicators</h1>"""]
    html.append(f'<p>{len(report["development"])} development dates · '
                f'{primary["evaluated_sessions"]} evaluated · {len(report["reserved"])} reserved · '
                f'{len(report["excluded"])} excluded</p>')
    html.append("<h2>Accuracy by horizon</h2><table><tr><th>Model</th>")
    html.extend(f"<th>{h} min</th>" for h in results)
    html.append("<th>90 min balanced</th></tr>")
    for key,name in models.items():
        html.append(f"<tr><td>{name}</td>")
        html.extend(f'<td>{percent(r["metrics"][key]["accuracy"])}</td>' for r in results.values())
        html.append(f'<td>{percent(primary["metrics"][key]["balanced_accuracy"])}</td></tr>')
    html.append("</table><p>Minute accuracy excludes flat targets. Balanced accuracy gives "
                "equal weight to up and down moves. Overlapping minutes are correlated.</p>")
    html.append(confidence_tables(results, models))
    html.append(research_checks(report))
    html.append("<h2>90-minute accuracy by training history</h2>")
    curve = primary["learning_curve"]
    if curve:
        values = {k:100*v["session_accuracy"]-50 for k,v in curve["metrics"].items()}
        html.append(f'<p>Twelve indicators on the same {len(curve["dates"])} forward dates. '
                    'Bars show percentage points above or below 50% with equal weight per day.</p>')
        html.append(bars(values,max(1,max(map(abs,values.values()))),"pp"))
    else:
        html.append("<p>Requires over 120 development sessions.</p>")
    html.append("<h2>Contribution to 90-minute accuracy</h2><p>Each bar shows the change "
                "in session-average accuracy when adding that indicator back to the other eleven. "
                "Correlated inputs may substitute for one another.</p>")
    effects = primary["indicator_effects"]
    values = {k:100*v["delta"] for k,v in sorted(effects.items(),key=lambda x:-x[1]["delta"])}
    html.append(bars(values,max(.01,max(map(abs,values.values()))),"pp"))
    html.append(f'<p>All twelve versus the original four in percentage points, '
                f'including a 95% paired block interval {interval(primary["added_eight"])}.</p>')
    html.append("<h2>Stability over time</h2><table><tr><th>90-minute dates</th>"
                "<th>Majority</th><th>Logistic · 12</th><th>XGBoost</th></tr>")
    for block in primary["blocks"]:
        html.append(f'<tr><td>{escape(block["first"])} – {escape(block["last"])}</td>')
        html.extend(f'<td>{percent(block["accuracy"][k])}</td>'
                    for k in ("majority","logistic_12","xgboost"))
        html.append("</tr>")
    html.append("</table><p>Exploratory session averages. No news, fills, costs or option "
                "returns are modeled. No paper weights are changed.</p>")
    html.append(f'<small>Dataset <code>{escape(report["dataset_id"])}</code></small></main></html>')
    return "".join(html)
