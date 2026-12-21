"""Read one archived blueprint.verify step. No submission, network or world access."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys

from instance import BASE, require, safe

sys.path.insert(0, str(BASE / "sdk-python"))
from mtb import Bridge, BridgeError, canonical
from mtb.blueprint import Footprints, validate_plan
from mtb.protocol import check_task_id


KINDS = {"missing": ("缺块", "#b93438"), "wrong": ("错块", "#a05b04"),
         "extra": ("多余", "#2e64c5"), "preservedChanged": ("保留格变化", "#6e409c"),
         "changed": ("基线变化", "#a33977"), "unloaded": ("未知 · 未加载", "#536471")}
MATERIAL = re.compile(r"(?:UNLOADED|PRESERVE|[A-Za-z0-9_.-]+:[A-Za-z0-9_./-]+@(?:[0-9]|1[0-5])(?:\+tile)?)")


def geometry(scene, target):
    footprints, sources = Footprints(), {}
    for step in scene["steps"]:
        if step["op"] not in ("blueprint.capture", "blueprint.build", "blueprint.verify"):
            continue
        placement = footprints.add(step)
        plan = step["plan"] if "plan" in step else sources[step["source"]]
        sources[step["id"]] = plan
        if step["id"] == target and step["op"] == "blueprint.verify":
            return step, placement, plan
    raise ValueError("Expected a blueprint.verify step")


def silhouette(plan, placement, volume):
    # Store only planned occupancy in world YZX order. A transformed X run may go along Z.
    x0, y0, z0 = placement.origin
    w, _, d = placement.size
    cells = bytearray(volume)
    for y, z, x, n, material in plan["runs"]:
        if plan["palette"][material]["block"] == "minecraft:air":
            continue
        def index(local):
            i, j, k = placement.world([local, y, z])
            return ((j - y0) * d + k - z0) * w + i - x0
        lo, hi = sorted((index(x), index(x + n - 1)))
        stride = w if placement.rotation % 180 else 1
        cells[lo:hi + 1:stride] = b"\1" * n
    return base64.b64encode(cells).decode("ascii")


def view(scene, summary, target, outline=False):
    """Project only a bounded sample. A cell absent from this page has no inferred verdict."""
    step, placement, plan = geometry(scene, target)
    stats = validate_plan(plan)
    volume = stats["volume"]
    scan = summary["results"][target]
    comparison = ("unchanged" if step.get("unchanged") else "clearance" if step.get("clearance")
                  else "plan_and_baseline" if "baseline" in step else "plan_only")
    expected = {**placement.fields(), "size": placement.size, "origin": placement.origin,
                "volume": volume, "scanned": volume, "comparison": comparison,
                "coordinateSystem": "world_xyz", "offset": step.get("offset", 0),
                **{k: stats[k] for k in ("solid", "preserve", "explicitAir")}}
    require(all(canonical(scan[k]) == canonical(v) for k, v in expected.items())
            and scan.get("anchor") == placement.anchor, "Inconsistent geometry")
    counts = {kind: scan[kind] for kind in KINDS}
    require(all(type(scan[k]) is int and 0 <= scan[k] <= volume
                for k in (*KINDS, "matched", "ignoredPreserve", "total")), "Invalid counters")
    total = sum(counts.values())
    rows, offset = scan["differences"], scan["offset"]
    require(isinstance(rows, list) and scan["total"] == total
            and scan["matched"] + scan["ignoredPreserve"] + total == volume
            and scan["ignoredPreserve"] <= (stats["preserve"] if comparison == "plan_only" else 0)
            and scan["verified"] is (total == 0) and scan["truncated"] is (total > len(rows))
            and len(rows) == min(64, max(0, total - offset)), "Inconsistent coverage")
    samples, seen, detail = Counter(), set(), []
    for row in rows:
        kind, point = row["kind"], row["xyz"]
        require(kind in counts and canonical(point) == canonical(placement.world(row["local"]))
                and tuple(point) not in seen, "Invalid difference position")
        seen.add(tuple(point))
        samples[kind] += 1
        require(samples[kind] <= counts[kind], "Inconsistent sample counts")
        states = [row[k] for k in ("expected", "actual")]
        require(all(len(s) <= 170 and MATERIAL.fullmatch(s) for s in states)
                and (states[1] == "UNLOADED") == (kind == "unloaded"), "Invalid states")
        detail.append({"xyz": point, "kind": kind, "expected": states[0], "actual": states[1]})
    return {"size": placement.size, "origin": placement.origin, "counts": counts, "offset": offset,
            "matched": scan["matched"], "ignored": scan["ignoredPreserve"], "mode": comparison,
            "total": total, "rows": detail, "step": target, "verdict": summary["verdict"],
            "outline": silhouette(plan, placement, volume) if outline else None}


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f0f4f6;color:#183346;font:15px/1.6 system-ui,sans-serif}
main{width:min(96%,1200px);margin:2rem auto}h1{font-size:26px;margin:0}small{color:#42596b}
nav,#legend,header{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{justify-content:space-between}
article,aside{padding:1rem;background:white;border-radius:12px;min-width:0}#split{display:grid;grid-template-columns:55% 1fr;gap:14px}
button,input{cursor:pointer}button{border:1px solid #ccdbe2;background:white;border-radius:6px;padding:.4rem;color:inherit}
button:hover,button:focus{background:#e5f4fb}#legend{margin:1rem 0}b{color:white;border-radius:5px;padding:3px 8px}
canvas{display:block;max-width:100%;max-height:64vh;margin:1rem auto;cursor:crosshair}#list{overflow:auto;max-height:60vh}
#list button{display:block;text-align:left;width:100%;margin:.5rem 0;overflow-wrap:anywhere}#notice{color:#954517}
output{display:block;overflow-wrap:anywhere}input{width:40%}@media(max-width:850px){#split{grid-template-columns:1fr}}
"""

SCRIPT = """
const data=JSON.parse(document.getElementById("data").textContent);
const [ox,oy,oz]=data.origin,[w,h,d]=data.size, mask=data.outline && atob(data.outline);
const byId=id=>document.getElementById(id),layer=byId("layer"),canvas=byId("map"),ctx=canvas.getContext("2d");
const scale=Math.max(1,Math.floor(640/Math.max(w,d)));
canvas.width=w*scale; canvas.height=d*scale;
layer.min=oy; layer.max=oy+h-1; layer.value=data.rows.length?data.rows[0].xyz[1]:oy;
function label(r){return data.kinds[r.kind][0]+"  ["+r.xyz.join(", ")+"]   "+r.expected+" → "+r.actual}
function draw(selected){
  const y=Number(layer.value),level=(y-oy)*w*d;
  byId("depth").textContent="Y "+y;
  byId("detail").textContent=selected?label(selected):"移动指针查看世界坐标";
  ctx.fillStyle="#eef3f6";ctx.fillRect(0,0,canvas.width,canvas.height);
  if(mask){
    ctx.fillStyle="#a5becb";
    for(let i=0;i<w*d;i++)if(mask.charCodeAt(level+i))ctx.fillRect(i%w*scale,Math.floor(i/w)*scale,scale,scale);
  }
  if(scale>=10){
    ctx.beginPath();ctx.strokeStyle="#ffffff";
    for(let i=1;i<w;i++){ctx.moveTo(i*scale,0);ctx.lineTo(i*scale,d*scale)}
    for(let i=1;i<d;i++){ctx.moveTo(0,i*scale);ctx.lineTo(w*scale,i*scale)}
    ctx.stroke();
  }
  for(const row of data.rows){
    const [x,j,z]=row.xyz;if(j!==y)continue;
    ctx.fillStyle=data.kinds[row.kind][1];ctx.fillRect((x-ox)*scale,(z-oz)*scale,scale,scale);
    if(row===selected){
      ctx.strokeStyle="#142639";ctx.lineWidth=2;
      ctx.strokeRect((x-ox)*scale-1,(z-oz)*scale-1,scale+2,scale+2);ctx.lineWidth=1;
    }
  }
}
function inspect(event){
  const box=canvas.getBoundingClientRect(), x=ox+Math.floor(w*(event.clientX-box.left)/box.width);
  const z=oz+Math.floor(d*(event.clientY-box.top)/box.height),y=Number(layer.value);
  const found=data.rows.find(r=>r.xyz[0]===x && r.xyz[1]===y && r.xyz[2]===z);
  byId("detail").textContent=found?label(found):"["+[x,y,z].join(", ")+"] 本页没有差异明细";
}
canvas.onpointermove=inspect;canvas.onclick=inspect;layer.oninput=()=>draw();
byId("prev").onclick=()=>{layer.stepDown();draw()}; byId("next").onclick=()=>{layer.stepUp();draw()};
for(const row of data.rows){
  const button=document.createElement("button");button.textContent=label(row);
  button.onclick=()=>{layer.value=row.xyz[1];draw(row)};
  byId("list").appendChild(button);
}
draw();
"""


def integrity(text):
    return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode("ascii")


def render(data):
    body = json.dumps({**data, "kinds": KINDS}, ensure_ascii=False).replace("<", "\\u003c")
    colors = "".join(f"#legend b:nth-child({i}){{background:{color}}}"
                     for i, (_, color) in enumerate(KINDS.values(), 1))
    style = STYLE + colors
    legend = "".join(f"<b>{label} {data['counts'][kind]}</b>" for kind, (label, _) in KINDS.items())
    notice = ("本页仅含部分差异，其余位置未知。" if data["total"] > len(data["rows"]) else "")
    shape = "蓝灰底图为计划实体轮廓。" if data["outline"] else "未导出计划轮廓。"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{integrity(SCRIPT)}'; style-src 'sha256-{integrity(style)}'; base-uri 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MTB 蓝图差异</title>
<style>{style}</style></head><body><main>
<header><h1>蓝图差异 · {escape(data['step'])}</h1><span>原任务 {escape(data['verdict'])}　/　{data['mode']}</span></header>
<p>世界原点 {data['origin']}　尺寸 {data['size']}　匹配 {data['matched']}　忽略 {data['ignored']}　差异 {data['total']}</p>
<div id="legend">{legend}</div><div id="split"><article><nav>
<button id="prev">下层</button><input id="layer" aria-label="世界 Y 层" type="range"><button id="next">上层</button><strong id="depth"></strong>
</nav><small>向右 +X，向下 +Z。{shape} 无标记不代表通过。</small>
<canvas id="map"></canvas><output id="detail"></output></article>
<aside><strong>差异明细 · 偏移 {data['offset']} · {len(data['rows'])} 项</strong>
<p id="notice">{notice}</p><small>点击跳到对应层。世界 XYZ　预期 → 实测</small><div id="list"></div></aside></div>
<p>仅显示该步的原生扫描记录。蓝图来源和独立预期需要另行核对。请勿公开私有建筑数据。</p>
<noscript>需要在浏览器启用 JavaScript 才能查看分层地图。</noscript>
</main><script type="application/json" id="data">{body}</script><script>{SCRIPT}</script></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--step", required=True, help="blueprint.verify step ID")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--outline", action="store_true", help="Include private planned occupancy")
    args = parser.parse_args(argv)
    try:
        folder = safe(args.folder.absolute())
        require(folder.parent.name == "runs", "Expected runs/<taskId>")
        task = check_task_id(folder.name)
        root = safe(folder.parent.parent)
        bridge = Bridge(root)
        page = render(view(bridge.export(task), bridge.report(task), args.step, args.outline))
        out = args.out.absolute()
        safe(out.parent)
        require(root not in out.parents and out.suffix.lower() == ".html", "Expected independent output")
        with out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(page)
    except (OSError, ValueError, BridgeError, KeyError, TypeError, AttributeError, RecursionError):
        print("无法生成蓝图视图。请核对归档、核验步骤和交换目录外的新 HTML 路径。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
