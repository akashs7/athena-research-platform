"""Render the local range benchmark from aggregate scores only."""
from html import escape
from statistics import mean


def bp(value):
    return f"{10000*value:.2f}"


def interval(metric):
    lo, hi = metric["interval95"]
    return f'{bp(metric["delta"])} [{bp(lo)}, {bp(hi)}]'


def render(report):
    models = {"historical":"Historical", "volatility_scaled":"Volatility scaled"}
    labels = {"max_up_return":"Maximum rise", "max_down_return":"Maximum fall",
              "future_range":"Total range", "return":"Final return"}
    info = report["results"]["historical"]
    parts = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Athena | NIFTY range forecasts</title>
<style>
body{font:16px/1.5 system-ui;color:#16334c;max-width:960px;margin:3vw auto;padding:1rem}
section{overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:.45rem;text-align:right;border-bottom:1px solid #dae4e8}
th:first-child,td:first-child{text-align:left}thead{background:#edf4f8}
h2,summary{color:#006958}summary{font-size:1.3rem;font-weight:bold;cursor:pointer}
details{margin:1rem 0;border-top:1px solid #ccdce1;padding-top:1rem}
small{overflow-wrap:anywhere}meter{display:block;width:100%;height:.55rem}
</style><main><small>ATHENA / OFFLINE RESEARCH</small><h1>NIFTY range forecasts</h1>"""]
    parts.append(f'<p>{info["windows"]:,} common windows per method over {info["sessions"]} sessions. '
                 f'{len(report.get("reserved", []))} dates reserved. Each method uses earlier sessions '
                 'in the same half-hour slot. The scaled forecast adjusts for trailing volatility.</p>')
    parts.append("<p>Lower errors and Brier scores are better. Compare coverage against the 80% target "
                 "alongside interval width. One basis point (bp) equals 0.01% of the entry level.</p>")

    def table(headers, rows):
        parts.append("<section><table><thead><tr>"+"".join(f"<th>{h}</th>" for h in headers)
                     +"</tr></thead><tbody>")
        for row in rows:
            parts.append("<tr>"+"".join(f"<td>{v}</td>" for v in row)+"</tr>")
        parts.append("</tbody></table></section>")

    for h in (90,60,120):
        title = "90 minutes · primary" if h == 90 else f"{h} minutes"
        parts.append(f'<details{" open" if h == 90 else ""}><summary>{title}</summary>')
        rows, differences, touches = [], [], []
        for target,label in labels.items():
            for key,model in models.items():
                scores = report["results"][key]["horizons"][h][target]
                rows.append([label,model,bp(scores["median_mae"]),bp(mean(scores["pinball"].values())),
                             f'{scores["coverage80"]:.1%}',bp(scores["width80"])])
                for level,rates in scores.get("touch_rates",{}).items():
                    values = [f'{v:.1%}<meter min="0" max="1" value="{v}"></meter>'
                              for v in (rates["predicted"],rates["observed"])]
                    touches.append([label,level,model,*values,f'{scores["touch_brier"][level]:.4f}'])
            paired = report["scaled_minus_historical"][h][target]
            differences.append([label,interval(paired["median_mae"]),interval(paired["mean_pinball"])])
        table(["Target","Method","Median forecast MAE (bp)","Mean pinball (bp)",
               "Coverage","Width (bp)"], rows)
        parts.append("<h3>Effect of scaling</h3><p>Negative differences favor scaling. Each session "
                     "has equal weight. Brackets show 95% intervals from 2,000 paired resamples "
                     "of five-session blocks. Pinball loss averages the five forecast quantiles.</p>")
        table(["Target","MAE difference (bp)","Pinball difference (bp)"],differences)
        parts.append("<h3>Touch probabilities</h3><p>Average probability and observed frequency "
                     "of reaching each distance. Both sides can be reached within a window.</p>")
        table(["Target","Distance (bp)","Method","Predicted","Observed","Brier"],touches)
        parts.append("</details>")
    parts.append("<p>Overlapping index windows exclude late entries. These results do not establish "
                 "executable option prices or profitability.</p>")
    parts.append(f'<small>Dataset {escape(report.get("dataset_id",""))}</small></main></html>')
    return "".join(parts)
