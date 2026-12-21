"""Generate a standalone, read-only view of a local MTB task index."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
import hashlib
from html import escape
import os
from pathlib import Path
import re
import sys

from timings import BridgeError, VERDICTS, index_report, number, read, require, safe, valid_id

STATES = ("CONSISTENT", "REVIEW", "NOT_STARTED", "NOT_RUN")
DASH = "—"
STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f2f5f8;color:#142d40;font:15px/1.6 system-ui,sans-serif}
main{width:min(96%,1480px);margin:2rem auto}
h1,h2{line-height:1.2;margin:.5em 0}
h2{font-size:20px;margin-top:1.6em}
p,small{color:#4a6074}
.metrics,form{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center}
article{flex:auto;background:#14364b;color:white;padding:.8rem 1rem;border-radius:.6rem}
strong{font-size:24px;display:block}
section{overflow:auto;max-height:62vh;border:1px solid #d5dfe6;background:white;border-radius:.6rem}
table{width:100%;border-spacing:0;font:14px/1.5 ui-monospace,monospace;white-space:nowrap}
th,td{text-align:left;padding:.55rem .7rem;border-bottom:1px solid #e4ecf1}
th{position:sticky;top:0;background:#e5edf3}
tbody tr:hover{background:#f4faf9}
input,select,button{padding:.45rem;background:white;border:1px solid #bacbd8;border-radius:.35rem;color:inherit;font:inherit}
button,select{cursor:pointer}
th button{border:0;padding:0;background:none;font-weight:bold}
th button:after{content:" ↕"}
[aria-sort=ascending] button:after{content:" ↑"}
[aria-sort=descending] button:after{content:" ↓"}
form{margin:.8rem 0}
form[hidden]{display:none}
b{display:inline-block;background:#e2ecf6;border-radius:.3rem;color:#21476b;padding:.15rem .4rem}
.PASS,.CONSISTENT{background:#d9f4e8;color:#075b42}
.FAIL,.REVIEW,.INDETERMINATE{background:#ffe5e5;color:#992c37}
.BLOCKED,.UNVERIFIED,.NOT_STARTED,.NOT_RUN{background:#fff0ce;color:#784604}
@media print{section{overflow:visible;max-height:none}form{display:none}table{font-size:9px;white-space:normal}th,td{padding:2px}}
"""
SCRIPT = """
const form=document.querySelector("form"), rows=Array.from(document.querySelectorAll("#tasks tbody tr"));
const terms=rows.map(row=>Array.from(row.cells,cell=>cell.textContent).join(" ").toLowerCase());
function filter(){
  let count=0;
  const query=form.elements.q.value.trim().toLowerCase(), v=form.elements.verdict.value;
  for(const [index,row] of rows.entries()){
    row.hidden=(v && row.dataset.verdict!==v) || !terms[index].includes(query);
    if(!row.hidden) count++;
  }
  document.querySelector("output").textContent="显示 "+count+" / "+rows.length;
}
form.addEventListener("input",filter);
form.addEventListener("submit",e=>e.preventDefault());
form.addEventListener("reset",()=>setTimeout(filter,0));
form.hidden=false;
filter();
for(const table of document.querySelectorAll("table")){
  const body=table.tBodies[0];
  for(const th of table.querySelectorAll("th")){
    const button=document.createElement("button");
    button.textContent=th.textContent;
    th.replaceChildren(button);
    button.onclick=()=>{
      const asc=th.getAttribute("aria-sort")!=="ascending";
      for(const h of table.querySelectorAll("th")) h.removeAttribute("aria-sort");
      th.setAttribute("aria-sort",asc?"ascending":"descending");
      const key=r=>r.cells[th.cellIndex].textContent;
      const sorted=Array.from(body.rows).sort((a,b)=>{
        const x=key(a),y=key(b);
        if(x==="—" || y==="—") return Number(x==="—")-Number(y==="—");
        return (asc?1:-1)*x.localeCompare(y,"zh",{numeric:true});
      });
      for(const r of sorted) body.append(r);
    };
  }
}
"""


def integrity(text):
    return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


def cell(value):
    return "<td>" + (DASH if value is None else escape(str(value))) + "</td>"


def badge(value):
    return f'<b class="{escape(value)}">{escape(value)}</b>'


def table(name, headings, rows):
    titles = "".join(f"<th>{escape(title)}</th>" for title in headings)
    return (f'<section><table id="{name}"><thead><tr>{titles}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></section>')


def flag(value):
    require(value is None or type(value) is bool, "Invalid flag")
    return DASH if value is None else ("是" if value else "否")


def code(value):
    return value if isinstance(value, str) and re.fullmatch("[A-Z][A-Z0-9_]{0,63}", value) else None


def task_row(task, occurrence, batch):
    verdict = task.get("verdict")
    require(verdict is None or verdict in VERDICTS or verdict == "UNVERIFIED", "Invalid verdict")
    verdict = verdict or "UNVERIFIED"
    state = task["state"]
    expected, matched = task.get("expected"), task.get("matched")
    require(expected is None or expected in VERDICTS, "Invalid expectation")
    flag(matched)
    require(matched is not True or (state == "FINISHED" and expected == verdict), "Conflicting match")
    comparison = DASH
    if expected:
        comparison = "预期负例" if matched and verdict in ("FAIL", "BLOCKED", "UNSUPPORTED") else flag(matched)
    step, xyz = task.get("step"), task.get("xyz")
    coord = None
    if xyz is not None:
        require(isinstance(xyz, list) and len(xyz) == 3 and
                all(type(n) is int and -2**31 <= n < 2**31 for n in xyz), "Invalid coordinate")
        coord = "[" + ", ".join(map(str, xyz)) + "]"
    assertions = task.get("assertions")
    if assertions is not None:
        number(assertions)
    rest = (expected, comparison, task.get("elapsedMs"), assertions, code(task.get("code")),
            step if valid_id(step) else None, coord, batch)
    return (f'<tr data-verdict="{escape(verdict)}">{cell(task["taskId"])}{cell(occurrence)}'
            f'<td>{badge(verdict)}</td><td>{badge(state)}</td>' + "".join(map(cell, rest)) + "</tr>")


def lab_row(lab, timing):
    state = lab.get("state")
    require(state is None or state in STATES, "Invalid lab state")
    profile = lab.get("profile")
    phases = " · ".join(f"{key} {value}" for key, value in timing.get("phaseMs", {}).items())
    counts = []
    for key in ("issues", "missing", "notReached", "missingChecks"):
        values = lab.get(key)
        require(values is None or isinstance(values, list), "Invalid gaps")
        counts.append(len(values) if values is not None else None)
    cells = (profile if profile in ("forge", "gtnh") else None, flag(lab.get("matched")),
             flag(lab.get("clean")), code(lab.get("blocked")), *counts, timing.get("wallMs"),
             timing.get("trackedMs"), phases or None)
    return (f'<tr>{cell(lab["runId"])}<td>{badge(state) if state else DASH}</td>' +
            "".join(map(cell, cells)) + "</tr>")


def render(doc):
    labs = doc.get("labs", [])
    require(isinstance(labs, list) and all(isinstance(lab, dict) and
            isinstance(lab.get("tasks", []), list) for lab in labs), "Invalid labs")
    require("tasks" not in doc or all("tasks" not in lab for lab in labs), "Mixed index layouts")
    summary = index_report(doc)
    counts = summary["counts"]
    attempts = Counter()
    rows = []
    uncertain = 0
    groups = [(None, doc["tasks"])] if "tasks" in doc else [(lab["runId"], lab.get("tasks", [])) for lab in labs]
    for batch, tasks in groups:
        for task in tasks:
            name = task["taskId"]
            attempts[name] += 1
            uncertain += task["state"] == "INDETERMINATE"
            rows.append(task_row(task, attempts[name], batch))
    tasks_html = table("tasks", ("任务号", "同号次序", "原始结论", "终态", "预期", "符合", "耗时 ms",
                                 "断言", "错误码", "步骤", "坐标", "批次"), rows)
    batches_html = table("labs", ("批次", "审计", "环境", "符合", "干净退出", "阻断", "问题", "缺回执",
                                  "其中未进入", "缺检查", "历时 ms", "阶段合计 ms", "阶段明细 ms"),
                         [lab_row(lab, timing) for lab, timing in zip(labs, summary["labs"])])
    status, rev = doc.get("status"), doc.get("sourceCommit")
    label = badge(status) if status in ("REVIEW", "CONSISTENT") else "审计状态未知"
    version = rev[:12] if isinstance(rev, str) and re.fullmatch("[0-9a-f]{40}", rev) else "版本未知"
    elapsed = f"{summary['sumTaskMs']:,}" if summary["attempts"] > summary["withoutElapsed"] else DASH
    metrics = (("尝试", len(rows)), ("不同任务号", len(attempts)), ("批次", len(labs)),
               ("执行结果不确定", uncertain), ("已记录任务累计 ms", elapsed))
    cards = "".join(f"<article>{k}<strong>{v}</strong></article>" for k, v in metrics)
    totals = "　".join(f"{badge(v)} {n}" for v, n in sorted(counts.items()))
    options = "".join(f"<option>{escape(v)}</option>" for v in sorted(counts))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{integrity(SCRIPT)}'; style-src 'sha256-{integrity(STYLE)}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MTB 实机测试回执</title><style>{STYLE}</style></head>
<body><main><small>MineTestBridge　/　{version}　/　{label}</small><h1>实机测试回执</h1>
<div class="metrics">{cards}</div><p>{totals}</p>
<p>统计保留所有尝试。INDETERMINATE 已计入原始结论。{summary["withoutElapsed"]} 条缺少耗时。
任务累计不含启服、登录或排队，无法代表整轮历时。</p>
<h2>任务明细</h2><small>预期负例保留原始结论。横线表示索引未提供可展示的值。</small>
<form hidden><input name="q" type="search" aria-label="搜索任务" placeholder="任务、错误码、坐标或终态">
<select name="verdict" aria-label="原始结论"><option value="">全部结论</option>{options}</select>
<button type="reset">清除筛选</button><output></output></form>{tasks_html}
<h2>批次与耗时</h2><p>CONSISTENT 只表示回执一致。阶段合计仅涵盖有记录的阶段。筛选仅影响上方任务明细。</p>
{batches_html}</main><script>{SCRIPT}</script></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        page = render(read(Path(os.path.abspath(args.index))))
        output = Path(os.path.abspath(args.out))
        require(output.suffix.lower() == ".html", "Expected an HTML output")
        safe(output.parent)
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
    except (OSError, BridgeError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        print("生成失败。请检查索引格式、路径与目标文件是否已存在。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
