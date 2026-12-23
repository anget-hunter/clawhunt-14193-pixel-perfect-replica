# -*- coding: utf-8 -*-
"""04-rubric/check.py —— 「活动日程页 · 设计稿像素级复刻」rubric 自动判定。

用法（在 task/ 目录下执行）：

    python 04-rubric/check.py
    python 04-rubric/check.py --viewport 1600x1000 --port 4173 --shots out/shots

每条断言输出一行：PASS|FAIL  编号  名称  实测值；页面类断言的实测值前面带 file:// 或 http://。
任一断言为 FAIL 时退出码 1；缺 Playwright 时退出码 2；超过 300 秒时限时退出码 3。
stdout 只有断言结果（与路径、端口、耗时无关），URL、端口、耗时写到 stderr。

判定口径：
  * 期望值取 02-inputs/标注.json 与 02-inputs/sessions.csv，实测值取页面 DOM 与计算样式。
  * 页面类断言用 file:// 与本地服务各跑一遍。
  * 几何、字号、行高容差 0.25 px；卡片间距与标签间距容差 0.5 px。
  * 文字断言的是固定尺寸的容器盒，不断言字形包围盒。
  * 判定视口默认 1440×900；画板固定尺寸，视口小于画板时版面类断言会 FAIL。
"""
import argparse
import csv
import datetime
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TASK = Path(__file__).resolve().parents[1]
BRIEF = TASK / "01-brief" / "需求原文.md"
INPUTS = TASK / "02-inputs"
SPEC = INPUTS / "标注.json"
CSV = INPUTS / "sessions.csv"
MOCKUP = INPUTS / "设计稿-日程页.svg"
REF = TASK / "03-reference"
PAGE = REF / "index.html"
RUBRIC = TASK / "04-rubric" / "rubric.md"
LICENSE = TASK / "05-licenses" / "来源与授权.md"
GENERATOR = TASK / "tools" / "gen_assets.py"

MANIFEST = [
    "01-brief/需求原文.md",
    "02-inputs/设计稿-日程页.svg",
    "02-inputs/标注.json",
    "02-inputs/sessions.csv",
    "03-reference/index.html",
    "03-reference/src/sessions-data.js",
    "03-reference/assets/schedule.css",
    "03-reference/assets/schedule.js",
    "03-reference/README.md",
    "04-rubric/rubric.md",
    "04-rubric/check.py",
    "05-licenses/来源与授权.md",
    "tools/gen_assets.py",
]
PAGE_SOURCES = ["index.html", "assets/schedule.css", "assets/schedule.js", "src/sessions-data.js"]
NODE_FIELDS = ["fill", "radius", "border_width", "border_color", "shadow", "type", "color", "anchor",
               "copy", "placeholder", "placeholder_color", "wrap", "slot", "day", "session", "active"]
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
SVG_NS = "{http://www.w3.org/2000/svg}"

TOL = 0.25
GAP_TOL = 0.5
OVERFLOW_TOL = 1.0
CONTRAST_MIN = 4.5
TIME_LIMIT = 300.0
LICENSE_SENTENCE = ("上述自拟、自绘、自写的素材与代码按「本单样本许可」授权：授权委托方用于 AI 模型训练与评测，"
                    "允许改写加工；样本仅供委托方评测与训练，不转售，不向第三方再分发。")

# (编号, 名称, 范围)；static 只输出一次，page 在 file:// 与 http:// 下各输出一次，final 最后输出
CHECKS = [
    ("E1", "Playwright 可导入", "static"),
    ("T1", "题目四部分与授权、工具目录齐全", "static"),
    ("T2", "合同点名的 13 个文件都在", "static"),
    ("T3", "task/ 里没有缓存、临时与字体文件", "static"),
    ("T4", "需求原文写了自拟声明与 R1–R7", "static"),
    ("T5", "判据与需求双向覆盖", "static"),
    ("T6", "判据四要素齐全", "static"),
    ("T7", "rubric 与 check.py 断言编号双向对应", "static"),
    ("T8", "逐文件授权表覆盖素材与成品", "static"),
    ("T9", "授权声明与工具说明齐全", "static"),
    ("T10", "成品源码没有外链、位图与构建依赖", "static"),
    ("T11", "设计稿的图层、节点与标注对得上", "static"),
    ("T12", "素材可再生", "static"),
    ("T13", "README 与 R7 写了启动与判定命令", "static"),
    ("T14", "页面标题含选题段三项", "static"),
    ("V1a", "画板在视口内且无滚动条", "page"),
    ("V1b", "四区块在视口内且命中测试通过", "page"),
    ("V1c", "四区块两两不相交且次序正确", "page"),
    ("V2a", "节点底色等于标注", "page"),
    ("V2b", "文字色、边框色、占位色等于标注", "page"),
    ("V2c", "正文与底色对比度不低于 4.5:1", "page"),
    ("V3a", "页面起得来：数据、标签、卡片、按钮就位", "page"),
    ("V3b", "页面里没有位图、canvas 与背景图", "page"),
    ("V3c", "字体族为系统字体栈", "page"),
    ("V3d", "文字盒文本等于标注且不溢出", "page"),
    ("F1a", "点标签后列表只剩当天的场次", "page"),
    ("F1b", "只有被点的标签处于选中态，摘要行同步", "page"),
    ("F1c", "键盘可切换日期", "page"),
    ("F2a", "没选场次时按钮是禁用态", "page"),
    ("F2b", "点一张卡后按钮启用、面板填上该场次", "page"),
    ("F2c", "改选另一场后面板随之更新", "page"),
    ("F2d", "再点同一张卡回到未选", "page"),
    ("F2e", "换日期后选择保留", "page"),
    ("F3a", "提交后给出本地回执且按钮进入已预约态", "page"),
    ("F3b", "报名过程零新增请求", "page"),
    ("F3c", "改选后按钮与回执复位", "page"),
    ("F4a", "默认日期每张卡片的六个字段等于 CSV", "page"),
    ("F4b", "五天合计 12 场、编号不重复", "page"),
    ("F4c", "页面数据对象与 CSV 逐行相同", "page"),
    ("Q1a", "四个区块的外框等于标注", "page"),
    ("Q1b", "区块里每个节点的外框等于标注", "page"),
    ("Q1c", "栅格关系成立", "page"),
    ("Q2a", "间距与内边距等于标注", "page"),
    ("Q2b", "字号、行高、字重等于标注", "page"),
    ("Q3a", "卡片的尺寸、圆角、边框、阴影等于标注", "page"),
    ("Q3b", "日程卡选中态与标注一致", "page"),
    ("Q3c", "设计稿里的日程卡与成品对位", "page"),
    ("N1", "控制台无 error、无未捕获异常", "page"),
    ("N2", "页面请求全部是本地文件或本机服务", "page"),
    ("E2", "判定未超时", "final"),
]
ID_PATTERN = re.compile(r"\b(?:[VFQ]\d[a-z]|[TNE]\d{1,2})\b")

PROBE_JS = r"""
() => {
  const board = document.getElementById('artboard');
  const b = board.getBoundingClientRect();
  const de = document.documentElement;
  const solid = (el) => {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const c = getComputedStyle(cur).backgroundColor;
      const m = c.match(/^rgba?\(([^)]+)\)$/);
      if (m) {
        const v = m[1].split(',').map(Number);
        if (v.length < 4 || v[3] > 0) { return c; }
      }
      cur = cur.parentElement;
    }
    return 'rgb(255, 255, 255)';
  };
  const nodes = [];
  for (const el of document.querySelectorAll('[data-node]')) {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const isField = el.tagName === 'INPUT';
    const ph = isField ? getComputedStyle(el, '::placeholder') : null;
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    nodes.push({
      node: el.dataset.node,
      tag: el.tagName.toLowerCase(),
      x: r.x - b.x, y: r.y - b.y, w: r.width, h: r.height,
      left: r.left, top: r.top,
      fill: cs.backgroundColor,
      radius: cs.borderTopLeftRadius,
      borderWidth: cs.borderTopWidth,
      borderColor: cs.borderTopColor,
      shadow: cs.boxShadow,
      size: cs.fontSize,
      leading: cs.lineHeight,
      weight: cs.fontWeight,
      color: cs.color,
      copy: (el.textContent || '').replace(/\s+/g, ' ').trim(),
      placeholder: isField ? (el.getAttribute('placeholder') || '') : '',
      placeholderColor: ph ? ph.color : '',
      value: isField ? el.value : '',
      scrollW: el.scrollWidth, scrollH: el.scrollHeight,
      clientW: el.clientWidth, clientH: el.clientHeight,
      display: cs.display, visibility: cs.visibility, opacity: cs.opacity,
      disabled: el.disabled === true,
      ariaDisabled: el.getAttribute('aria-disabled'),
      ariaSelected: el.getAttribute('aria-selected'),
      ariaPressed: el.getAttribute('aria-pressed'),
      booked: el.getAttribute('data-booked'),
      done: el.getAttribute('data-done'),
      day: el.getAttribute('data-day'),
      session: el.getAttribute('data-session'),
      under: solid(el),
      hit: !!top && (top === el || el.contains(top) || top.contains(el))
    });
  }
  return {
    title: document.title,
    viewport: { w: window.innerWidth, h: window.innerHeight },
    scroll: {
      w: de.scrollWidth, cw: de.clientWidth,
      h: de.scrollHeight, ch: de.clientHeight,
      bodyW: document.body.scrollWidth
    },
    board: { x: b.x, y: b.y, w: b.width, h: b.height },
    family: getComputedStyle(document.body).fontFamily,
    fontFaces: document.fonts ? document.fonts.size : 0,
    counts: {
      svg: document.querySelectorAll('svg').length,
      svgImage: document.querySelectorAll('svg image').length,
      bitmap: document.querySelectorAll('img, canvas, video, picture, object, embed').length,
      bgImage: Array.from(document.querySelectorAll('*'))
        .filter((el) => getComputedStyle(el).backgroundImage !== 'none').length,
      chip: document.querySelectorAll('[role="tab"]').length,
      field: document.querySelectorAll('input').length
    },
    feed: window.SCHEDULE_FEED
      ? { days: window.SCHEDULE_FEED.days, sessions: window.SCHEDULE_FEED.sessions }
      : null,
    nodes: nodes
  };
}
"""


# ---------------------------------------------------------------- 小工具

def read_text(path):
    if not path.is_file():
        return ""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def show(value):
    if value is None:
        return "?"
    r = round(float(value), 2)
    if abs(r - round(r)) < 1e-9:
        return str(int(round(r)))
    return "%.2f" % r


def length(css):
    m = re.match(r"^(-?\d+(?:\.\d+)?)px$", str(css).strip())
    return float(m.group(1)) if m else None


def near(a, b, tol=TOL):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return "rgb(%d, %d, %d)" % (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rgba_tuple(css):
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", css or "")]
    if len(nums) == 3:
        nums.append(1.0)
    return tuple(nums[:4]) if len(nums) >= 4 else None


def luminance(color):
    def channel(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = color[:3]
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(fg, bg):
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def split_layers(css):
    out, depth, cur = [], 0, ""
    for ch in css:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def parse_layer(text):
    m = re.search(r"rgba?\(([^)]*)\)", text)
    color = None
    if m:
        color = rgba_tuple(m.group(0))
        text = text[:m.start()] + text[m.end():]
    vals = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]
    while len(vals) < 4:
        vals.append(0.0)
    return {"x": vals[0], "y": vals[1], "blur": vals[2], "spread": vals[3], "color": color}


def shadow_layers(css):
    if not css or css.strip() == "none":
        return []
    return [parse_layer(part) for part in split_layers(css)]


def same_layer(a, b):
    if a["color"] is None or b["color"] is None:
        return False
    return (all(abs(a[k] - b[k]) <= 0.01 for k in ("x", "y", "blur", "spread"))
            and all(abs(x - y) <= 0.005 for x, y in zip(a["color"], b["color"])))


def layer_text(layer):
    c = layer["color"]
    return "%s %s %s %s rgba(%d, %d, %d, %s)" % (
        show(layer["x"]), show(layer["y"]), show(layer["blur"]), show(layer["spread"]),
        c[0], c[1], c[2], show(round(c[3], 3)))


def display_width(text):
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in text)


def pad(text, width):
    return text + " " * max(0, width - display_width(text))


def section(text, heading):
    """取 Markdown 里以 heading 开头的一节，到下一个同级或更高级标题为止。"""
    lines = text.splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    body, on = [], False
    for line in lines:
        if line == heading or line.startswith(heading + " "):
            on = True
            continue
        if on:
            m = re.match(r"^(#{1,6}) ", line)
            if m and len(m.group(1)) <= level:
                break
            body.append(line)
    return "\n".join(body)


def rubric_table(text):
    rows = []
    pattern = re.compile(r"^\|\s*([VFQ]\d)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$")
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            cid, cat, _name, rs, aids = m.groups()
            rows.append({
                "id": cid,
                "cat": cat,
                "needs": [x.strip() for x in re.split(r"[、,，]", rs) if x.strip()],
                "asserts": [x.strip() for x in re.split(r"[、,，]", aids) if x.strip()],
            })
    return rows


def rubric_bodies(text):
    bodies, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^### ([VFQ]\d) ", line)
        if m:
            cur = m.group(1)
            bodies[cur] = []
        elif re.match(r"^## ", line):
            cur = None
        elif cur:
            bodies[cur].append(line)
    return {k: "\n".join(v) for k, v in bodies.items()}


def bullet(body, label):
    """取一条以 "- label：" 开头、可能跨行的列表项全文。"""
    lines = body.splitlines()
    out, on = [], False
    for line in lines:
        if line.startswith("- " + label + "："):
            on = True
            out.append(line)
        elif on and (line.startswith("- ") or line.startswith("#") or not line.strip()):
            break
        elif on:
            out.append(line)
    return "\n".join(out)


def brief_topic(text):
    body = section(text, "## 选题")
    out = {}
    for key in ("场景", "题型", "难度"):
        m = re.search(r"^-\s*%s：(.+?)\s*$" % key, body, re.M)
        out[key] = m.group(1) if m else ""
    return out


def html_title(text):
    m = re.search(r"<title>(.*?)</title>", text, re.S)
    return m.group(1).strip() if m else ""


def load_inputs():
    spec = json.loads(read_text(SPEC))
    rows = list(csv.DictReader(io.StringIO(read_text(CSV))))
    dates = []
    for row in rows:
        if row["date"] not in dates:
            dates.append(row["date"])
    days = []
    for date in dates:
        d = datetime.date.fromisoformat(date)
        days.append({
            "date": date,
            "short": date[5:],
            "cn": "%d月%d日" % (d.month, d.day),
            "weekday": WEEKDAY_CN[d.weekday()],
            "count": sum(1 for row in rows if row["date"] == date),
        })
    nodes = {n["node"]: n for n in spec["nodes"]}
    return spec, rows, days, nodes


def svg_index():
    root = ET.parse(MOCKUP).getroot()
    layers, members = [], {}
    for group in root:
        if group.tag != SVG_NS + "g" or not group.get("data-node"):
            continue
        lid = group.get("id")
        layers.append(lid)
        members[lid] = {"layer": lid, "group": group}
        for child in group:
            if child.tag == SVG_NS + "g" and child.get("data-node"):
                members[child.get("data-node")] = {"layer": lid, "group": child}
    return layers, members


def want_attrs(node):
    out = {"data-node": node["node"], "data-layer": node["layer"], "data-parent": node["parent"],
           "data-role": node["role"]}
    rect = node["rect"]
    out.update({"data-x": rect["x"], "data-y": rect["y"], "data-w": rect["w"], "data-h": rect["h"]})
    for key in NODE_FIELDS:
        if key not in node:
            continue
        if key == "type":
            for name, value in node[key].items():
                out["data-" + name] = value
        else:
            out["data-" + key.replace("_", "-")] = node[key]
    return out


def attr_text(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def body_rect(group):
    for child in group:
        if child.tag == SVG_NS + "rect" and child.get("data-part") == "body":
            return child
    return None


def talks_in(probe):
    """按槽位顺序返回列表里各张卡片的节点名。"""
    slots = {}
    for rec in probe["nodes"]:
        m = re.fullmatch(r"talk-(\d+)", rec["node"])
        if m:
            slots[int(m.group(1))] = rec["node"]
    return [slots[n] for n in sorted(slots)]


def index_nodes(probe):
    return {rec["node"]: rec for rec in probe["nodes"]}


# ---------------------------------------------------------------- 结构与静态断言

def run_static(put, spec):
    # T1 目录
    dirs = ["01-brief", "02-inputs", "03-reference", "04-rubric", "05-licenses", "tools"]
    missing = [d for d in dirs if not (TASK / d).is_dir()]
    put("T1", not missing, "目录 %d/%d" % (len(dirs) - len(missing), len(dirs)) if not missing
        else "缺 " + "、".join(missing))

    # T2 文件清单
    missing = [f for f in MANIFEST if not (TASK / f).is_file()]
    put("T2", not missing, "文件 %d/%d" % (len(MANIFEST) - len(missing), len(MANIFEST)) if not missing
        else "缺 " + "、".join(missing))

    # T3 文件卫生
    bad_ext = {".pyc", ".pyo", ".tmp", ".bak", ".log", ".swp", ".ttf", ".otf", ".woff", ".woff2"}
    bad_names = {"__pycache__", "node_modules", ".DS_Store", "Thumbs.db"}
    bad, extra = [], 0
    for path in sorted(TASK.rglob("*")):
        rel = path.relative_to(TASK).as_posix()
        if path.is_dir():
            if path.name in bad_names:
                bad.append(rel)
        elif path.suffix.lower() in bad_ext:
            bad.append(rel)
        elif rel not in MANIFEST:
            extra += 1
    put("T3", not bad,
        "缓存/临时/字体/node_modules 文件 %d 个；清单外其它文件 %d 个（不判）" % (len(bad), extra)
        if not bad else "问题文件 %d 个：%s" % (len(bad), "、".join(bad[:4])))

    # T4 需求条目
    brief = read_text(BRIEF)
    declared = "本需求为自拟委托，不是真实委托脱敏" in brief
    defined = sorted(set(re.findall(r"^### R(\d+) ", brief, re.M)), key=int)
    put("T4", declared and defined == [str(i) for i in range(1, 8)],
        "自拟声明%s；定义 %d 条：%s" % ("已写" if declared else "缺失", len(defined),
                                    "、".join("R" + d for d in defined)))

    # T5 / T6 判据与需求
    rubric = read_text(RUBRIC)
    table = rubric_table(rubric)
    want_ids = {"V1", "V2", "V3", "F1", "F2", "F3", "F4", "Q1", "Q2", "Q3"}
    cats = {}
    covered, stray = set(), []
    for row in table:
        cats[row["cat"]] = cats.get(row["cat"], 0) + 1
        for need in row["needs"]:
            if re.fullmatch(r"R[1-7]", need):
                covered.add(need)
            else:
                stray.append("%s→%s" % (row["id"], need))
    want_needs = {"R%d" % i for i in range(1, 8)}
    ok = ({row["id"] for row in table} == want_ids and cats == {"视觉": 3, "功能": 4, "定量": 3}
          and covered == want_needs and not stray and all(row["needs"] for row in table))
    put("T5", ok,
        "判据 %d 条（视觉 %d、功能 %d、定量 %d）；覆盖 %s" % (
            len(table), cats.get("视觉", 0), cats.get("功能", 0), cats.get("定量", 0),
            "、".join(sorted(covered, key=lambda r: int(r[1:]))))
        if ok else "判据 %d 条；未覆盖 %s；标错 %s" % (
            len(table), "、".join(sorted(want_needs - covered)) or "无", "、".join(stray[:4]) or "无"))

    bodies = rubric_bodies(rubric)
    incomplete = []
    for row in table:
        body = bodies.get(row["id"], "")
        if not all(key in body for key in ("判定方法：", "达标条件：", "check.py 断言：", "覆盖需求：")):
            incomplete.append(row["id"] + ":缺要素")
            continue
        cond = bullet(body, "达标条件")
        if "则达标" not in cond:
            incomplete.append(row["id"] + ":达标条件不是是/否判断")
    put("T6", not incomplete and len(table) == 10,
        "%d 条判据都写了判定方法、达标条件、断言编号、覆盖需求，达标条件都是是/否判断" % len(table)
        if not incomplete else "、".join(incomplete[:4]))

    # T7 断言编号双向对应
    registered = {aid for aid, _name, _scope in CHECKS}
    quoted = set(ID_PATTERN.findall(rubric))
    only_rubric = sorted(quoted - registered)
    only_py = sorted(registered - quoted)
    put("T7", not only_rubric and not only_py,
        "rubric 引用 %d 个编号，check.py 登记 %d 个，双向一致" % (len(quoted), len(registered))
        if not only_rubric and not only_py
        else "rubric 多出 %s；check.py 多出 %s" % ("、".join(only_rubric) or "无", "、".join(only_py) or "无"))

    # T8 / T9 来源与授权
    lic = read_text(LICENSE)
    lines = lic.splitlines()
    miss = []
    for rel in MANIFEST:
        if not rel.startswith(("02-inputs/", "03-reference/")):
            continue
        if not any(rel in line and "本单样本许可" in line for line in lines):
            miss.append(rel)
    put("T8", not miss, "02-inputs 与 03-reference 的合同文件 %d 个，逐文件写了来源与 本单样本许可"
        % len([f for f in MANIFEST if f.startswith(("02-inputs/", "03-reference/"))])
        if not miss else "缺条目 " + "、".join(miss))
    keywords = ["tools/gen_assets.py", str(spec["about"]["seed"]), "系统字体", "Python 3", "Playwright"]
    miss = [k for k in keywords if k not in lic]
    put("T9", not miss and LICENSE_SENTENCE in lic and "CC BY 4.0" not in lic,
        "种子 %d；关键词 %d/%d；授权声明原句齐全；无 CC BY 4.0"
        % (spec["about"]["seed"], len(keywords) - len(miss), len(keywords))
        if not miss else "缺关键词 " + "、".join(miss))

    # T10 源码扫描
    scan = [(r"https?://", "外部地址"), (r"data:image/", "内嵌位图"), (r"<img\b", "位图标签"),
            (r"<canvas\b", "canvas"), (r"<video\b", "video"), (r"<iframe\b", "iframe"),
            (r"<object\b", "object"), (r"<embed\b", "embed"),
            (r"type\s*=\s*[\"']module", "模块脚本"), (r"@import", "@import"), (r"url\(", "url()"),
            (r"@font-face", "@font-face"), (r"\bfetch\s*\(", "fetch"), (r"XMLHttpRequest", "XHR"),
            (r"sendBeacon", "sendBeacon"), (r"WebSocket", "WebSocket"), (r"\bimport\s*\(", "动态 import")]
    problems = []
    for rel in PAGE_SOURCES:
        text = read_text(REF / rel)
        for pattern, label in scan:
            n = len(re.findall(pattern, text, re.I))
            if n:
                problems.append("%s:%s×%d" % (rel, label, n))
    put("T10", not problems, "扫描 %d 个源文件，问题 %d 个" % (len(PAGE_SOURCES), len(problems))
        if not problems else "、".join(problems[:4]))

    # T11 设计稿与标注
    diffs = []
    try:
        layers, members = svg_index()
    except Exception as exc:
        layers, members = [], {}
        diffs.append("设计稿无法解析：%s" % type(exc).__name__)
    if layers != spec["layers"]:
        diffs.append("图层 %s" % layers)
    for node in spec["nodes"]:
        entry = members.get(node["node"])
        if entry is None:
            diffs.append(node["node"] + ":缺失")
            continue
        if entry["layer"] != node["layer"]:
            diffs.append(node["node"] + ":图层")
        for key, value in want_attrs(node).items():
            if entry["group"].get(key) != attr_text(value):
                diffs.append("%s.%s" % (node["node"], key))
    for name in members:
        if name not in {n["node"] for n in spec["nodes"]}:
            diffs.append(name + ":多余")
    put("T11", not diffs, "图层 %d 个、节点 %d 个，data-* 与标注 nodes 逐项相同且落在自己的图层里"
        % (len(layers), len(members)) if not diffs else "%d 处不同 %s" % (len(diffs), diffs[:4]))

    # T12 素材可再生
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run([sys.executable, str(GENERATOR), "--check"], capture_output=True, text=True,
                              encoding="utf-8", cwd=str(TASK), env=env, timeout=120)
        tail = [ln for ln in (proc.stdout or "").strip().splitlines() if ln.strip()]
        last = tail[-1] if tail else ""
        ok = proc.returncode == 0 and last == "一致 4/4"
    except Exception as exc:
        ok, last = False, "生成脚本无法执行：%s" % type(exc).__name__
    put("T12", ok, last or "生成脚本没有输出")

    # T13 启动与判定命令
    readme = read_text(REF / "README.md")
    r7 = section(brief, "### R7")
    need = ["双击", "03-reference/index.html", "python -m http.server 4173 --directory 03-reference",
            "python 04-rubric/check.py"]
    miss = [k for k in need if k not in readme] + [k for k in need if k not in r7]
    put("T13", not miss, "README 与 R7 均含两种启动方式与判定命令" if not miss else "缺 " + "、".join(miss))

    # T14 选题与页面标题
    topic = brief_topic(brief)
    title = html_title(read_text(PAGE))
    vals = [topic["场景"], topic["题型"], topic["难度"]]
    ok = all(v and v in title for v in vals)
    put("T14", ok, "页面标题「%s」含选题段三项" % title if ok
        else "页面标题「%s」缺 %s" % (title, "、".join(v or "（空）" for v in vals if not v or v not in title)))


# ---------------------------------------------------------------- 页面驱动

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server(port):
    handler = partial(QuietHandler, directory=str(REF))
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


class Driver:
    def __init__(self, browser, url, base, vw, vh, mode, shots):
        self.mode = mode
        self.shots = shots
        self.url_base = base
        self.errors = []
        self.requests = []
        self.ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1)
        self.pg = self.ctx.new_page()
        self.pg.set_default_timeout(20000)
        self.pg.on("console", lambda msg: self.errors.append(msg.text) if msg.type == "error" else None)
        self.pg.on("pageerror", lambda exc: self.errors.append("pageerror: " + str(exc)))
        self.pg.on("request", lambda req: self.requests.append(req.url))
        self.pg.goto(url, wait_until="load")
        self.settle()

    def settle(self):
        self.pg.evaluate("() => document.fonts.ready.then(() => new Promise("
                         "r => requestAnimationFrame(() => requestAnimationFrame(() => r(true)))))")

    def probe(self):
        return self.pg.evaluate(PROBE_JS)

    def tap(self, selector):
        self.pg.click(selector)
        self.settle()

    def press(self, selector, key):
        self.pg.focus(selector)
        self.pg.keyboard.press(key)
        self.settle()

    def fill(self, selector, value):
        self.pg.fill(selector, value)

    def shot(self, name):
        if self.shots:
            self.pg.screenshot(path=str(self.shots / ("%s-%s.png" % (self.mode, name))))

    def close(self):
        self.ctx.close()


# ---------------------------------------------------------------- 页面断言

def run_page(put, drv, mode, spec, rows, days, nodes):
    palette = spec["palette"]
    states = spec["states"]
    tpl = spec["templates"]
    metrics = spec["metrics"]
    by_id = {s["session_id"]: s for s in rows}
    first = days[0]

    def say(aid, ok, text):
        put(aid, ok, text, mode)

    def box_matches(rec, want, tol=TOL):
        return all(near(rec[k], want[k], tol) for k in ("x", "y", "w", "h"))

    def panel_text(by):
        return (by["rsvp-pick-name"]["copy"], by["rsvp-pick-when"]["copy"],
                by["rsvp-pick-by"]["copy"], by["rsvp-pick-place"]["copy"])

    def panel_for(s):
        day = next(d for d in days if d["date"] == s["date"])
        return (s["title"], tpl["when_line"].format(cn=day["cn"], time=s["time"]),
                tpl["speaker_line"].format(name=s["speaker"]), tpl["place_line"].format(room=s["room"]))

    def idle_panel():
        return tuple(nodes[n]["copy"] for n in
                     ("rsvp-pick-name", "rsvp-pick-when", "rsvp-pick-by", "rsvp-pick-place"))

    def pressed(by):
        return [name for name in talks_in({"nodes": list(by.values())})
                if by[name]["ariaPressed"] == "true"]

    def button_idle(by):
        go = by["rsvp-go"]
        return (go["disabled"] and go["ariaDisabled"] == "true"
                and go["fill"] == rgb(palette["disabled_bg"]) and go["color"] == rgb(palette["disabled_text"])
                and go["copy"] == tpl["button"] and panel_text(by) == idle_panel())

    def button_ready(by):
        go = by["rsvp-go"]
        return (not go["disabled"] and go["ariaDisabled"] == "false" and go["done"] == "false"
                and go["fill"] == rgb(states["button_enabled"]["fill"])
                and go["color"] == rgb(states["button_enabled"]["text"]) and go["copy"] == tpl["button"])

    p0 = drv.probe()
    by = index_nodes(p0)
    missing = [name for name in nodes if name not in by]
    if missing:
        for aid, _name, scope in CHECKS:
            if scope == "page":
                say(aid, False, "页面缺少节点 " + "、".join(missing[:4]))
        return

    # ---- V1 首屏构图 ----
    b = p0["board"]
    sc = p0["scroll"]
    vp = p0["viewport"]
    inside = (b["x"] >= -TOL and b["y"] >= -TOL
              and b["x"] + b["w"] <= vp["w"] + TOL and b["y"] + b["h"] <= vp["h"] + TOL)
    say("V1a", inside and sc["w"] <= sc["cw"] and sc["h"] <= sc["ch"] and sc["bodyW"] <= vp["w"],
        "画板 %sx%s @ (%s, %s)；视口 %sx%s；scrollWidth=%s clientWidth=%s scrollHeight=%s clientHeight=%s"
        % (show(b["w"]), show(b["h"]), show(b["x"]), show(b["y"]), show(vp["w"]), show(vp["h"]),
           show(sc["w"]), show(sc["cw"]), show(sc["h"]), show(sc["ch"])))

    bad = []
    for name in spec["layers"]:
        c = by[name]
        in_view = (c["left"] >= -TOL and c["top"] >= -TOL
                   and c["left"] + c["w"] <= vp["w"] + TOL and c["top"] + c["h"] <= vp["h"] + TOL)
        shown = c["display"] != "none" and c["visibility"] != "hidden" and float(c["opacity"]) > 0
        if not (in_view and shown and c["hit"]):
            bad.append(name)
    say("V1b", not bad, "4/4 区块在视口内、已渲染、中心点命中：%s" % "、".join(spec["layers"])
        if not bad else "不满足 " + "、".join(bad))

    zones = [by[name] for name in spec["layers"]]
    crossing = []
    for i in range(len(zones)):
        for j in range(i + 1, len(zones)):
            a, c = zones[i], zones[j]
            if (a["x"] < c["x"] + c["w"] - TOL and c["x"] < a["x"] + a["w"] - TOL
                    and a["y"] < c["y"] + c["h"] - TOL and c["y"] < a["y"] + a["h"] - TOL):
                crossing.append(a["node"] + "×" + c["node"])
    tb, strip, lst, rsvp = zones
    ordered = (tb["y"] + tb["h"] <= strip["y"] + TOL and strip["y"] + strip["h"] <= lst["y"] + TOL
               and lst["x"] + lst["w"] <= rsvp["x"] + TOL)
    say("V1c", not crossing and ordered,
        "四区块两两不相交；标题条在标签栏上方、标签栏在列表上方、列表在报名卡左侧"
        if not crossing and ordered else "相交 %s；次序%s" % ("、".join(crossing) or "无", "正确" if ordered else "不对"))

    # ---- V2 主题配色 ----
    bad, n = [], 0
    for name, want in nodes.items():
        if "fill" not in want:
            continue
        n += 1
        expect = "rgba(0, 0, 0, 0)" if want["fill"] == "transparent" else rgb(want["fill"])
        if by[name]["fill"] != expect:
            bad.append("%s(%s)" % (name, by[name]["fill"]))
    say("V2a", not bad, "底色 %d 项，全部一致" % n if not bad else "%d 项不同 %s" % (len(bad), bad[:4]))

    bad, n = [], 0
    for name, want in nodes.items():
        rec = by[name]
        if "color" in want:
            n += 1
            if rec["color"] != rgb(want["color"]):
                bad.append("%s(%s)" % (name, rec["color"]))
        if want.get("border_width", 0) > 0:
            n += 1
            if rec["borderColor"] != rgb(want["border_color"]):
                bad.append("%s 边框(%s)" % (name, rec["borderColor"]))
        if "placeholder" in want:
            n += 2
            if rec["placeholder"] != want["placeholder"]:
                bad.append("%s 占位文字(%s)" % (name, rec["placeholder"]))
            if rec["placeholderColor"] != rgb(want["placeholder_color"]):
                bad.append("%s 占位色(%s)" % (name, rec["placeholderColor"]))
    say("V2b", not bad, "文字色、边框色、占位文字与占位色 %d 项，全部一致" % n if not bad
        else "%d 项不同 %s" % (len(bad), bad[:4]))

    low, ratios = [], []
    for name, want in nodes.items():
        if "copy" not in want or "color" not in want:
            continue
        rec = by[name]
        if rec["disabled"]:
            continue
        fg, bg = rgba_tuple(rec["color"]), rgba_tuple(rec["under"])
        if fg is None or bg is None:
            low.append("%s(颜色无法解析)" % name)
            continue
        ratio = contrast(fg, bg)
        ratios.append((ratio, name))
        if ratio < CONTRAST_MIN:
            low.append("%s(%.2f)" % (name, ratio))
    say("V2c", not low and ratios, "非禁用文字 %d 处，最低对比度 %.2f:1（%s；阈值 %.1f:1）"
        % (len(ratios), min(ratios)[0], min(ratios)[1], CONTRAST_MIN)
        if not low else "低于阈值 %s" % "、".join(low[:4]))

    # ---- V3 零构建运行与图形 ----
    cnt = p0["counts"]
    opening = talks_in(p0)
    feed = p0["feed"]
    ok = (p0["title"] == html_title(read_text(PAGE)) and feed is not None
          and len(feed["days"]) == len(days) and len(feed["sessions"]) == len(rows)
          and cnt["chip"] == len(days) and len(opening) == first["count"]
          and by["rsvp-go"]["disabled"] and cnt["svg"] >= 2)
    say("V3a", ok, "标题「%s」；数据 %s 天 %s 场；标签 %d 个；默认日期卡片 %d 张；按钮禁用；SVG 节点 %d 个"
        % (p0["title"], len(feed["days"]) if feed else "?", len(feed["sessions"]) if feed else "?",
           cnt["chip"], len(opening), cnt["svg"]))

    icons = [name for name, want in nodes.items() if want["role"] == "svg"]
    ok = (cnt["svg"] >= 2 and cnt["svgImage"] == 0 and cnt["bitmap"] == 0 and cnt["bgImage"] == 0
          and all(by[name]["tag"] == "svg" for name in icons))
    say("V3b", ok, "svg 节点 %d 个（图标 %d 个都是 <svg>）；svg 内 image、img、canvas 等位图节点 %d 个；背景图 %d 处"
        % (cnt["svg"], len(icons), cnt["svgImage"] + cnt["bitmap"], cnt["bgImage"]))

    family = p0["family"].replace('"', "")
    ok = (family.startswith("system-ui") and family.endswith("sans-serif") and "http" not in family
          and p0["fontFaces"] == 0)
    say("V3c", ok, "font-family 以 system-ui 开头、以 sans-serif 结尾；document.fonts.size=%d" % p0["fontFaces"])

    bad, wrong, n, worst = [], [], 0, 0.0
    for name, want in nodes.items():
        if "copy" not in want:
            continue
        rec = by[name]
        n += 1
        if rec["copy"] != want["copy"]:
            wrong.append("%s(%s)" % (name, rec["copy"]))
        over = max(rec["scrollW"] - rec["clientW"], rec["scrollH"] - rec["clientH"])
        worst = max(worst, float(over))
        if over > OVERFLOW_TOL:
            bad.append("%s(+%s)" % (name, show(over)))
    say("V3d", not bad and not wrong,
        "文字盒 %d 个，文本与标注一致，最大溢出 %s px（容差 %s px）" % (n, show(worst), show(OVERFLOW_TOL))
        if not bad and not wrong
        else "文本不同 %s；溢出 %s" % ("、".join(wrong[:3]) or "无", "、".join(bad[:3]) or "无"))

    # ---- F2a 未选场次 ----
    say("F2a", button_idle(by) and not pressed(by),
        "按钮 disabled=%s、aria-disabled=%s、底色 %s、文字 %s、文案「%s」；面板「%s」；%d 张卡片均未按下"
        % (str(by["rsvp-go"]["disabled"]).lower(), by["rsvp-go"]["ariaDisabled"], by["rsvp-go"]["fill"],
           by["rsvp-go"]["color"], by["rsvp-go"]["copy"], by["rsvp-pick-name"]["copy"], len(opening)))

    # ---- F4a / F4c 默认日期与 CSV ----
    bad = []
    for name in opening:
        s = by_id[by[name]["session"]]
        want = {
            name + "-code": s["session_id"],
            name + "-day": tpl["day_line"].format(cn=first["cn"], weekday=first["weekday"]),
            name + "-clock": s["time"],
            name + "-place": s["room"],
            name + "-name": s["title"],
            name + "-by": tpl["speaker_line"].format(name=s["speaker"]),
        }
        for key, value in want.items():
            if by[key]["copy"] != value:
                bad.append("%s(%s)" % (key, by[key]["copy"]))
    say("F4a", not bad and len(opening) == first["count"],
        "默认日期 %d 张卡片、6 个字段与 CSV 逐行一致" % len(opening) if not bad
        else "%d 处不同 %s" % (len(bad), bad[:4]))
    say("F4c", feed is not None and feed["sessions"] == rows,
        "window.SCHEDULE_FEED.sessions 与 CSV 的 %d 行逐行相同" % len(rows)
        if feed is not None and feed["sessions"] == rows else "页面数据对象与 CSV 不同")

    # ---- Q1 几何与栅格 ----
    bad = [name for name in spec["layers"] if not box_matches(by[name], nodes[name]["rect"])]
    say("Q1a", not bad, "四区块包围盒与标注相等（容差 %s px）" % show(TOL)
        if not bad else "不同 %s" % "、".join(bad[:4]))
    rest = [name for name in nodes if name not in spec["layers"]]
    bad = [name for name in rest if not box_matches(by[name], nodes[name]["rect"])]
    say("Q1b", not bad, "区块内节点 %d 个，包围盒与标注相等" % len(rest) if not bad
        else "%d 个与标注不同 %s" % (len(bad), bad[:4]))

    canvas_w = spec["canvas"]["width"]
    grid = [
        ("左外边距", strip["x"], metrics["margin_x"]),
        ("右外边距", canvas_w - (rsvp["x"] + rsvp["w"]), metrics["margin_x"]),
        ("标签栏左缘−列表左缘", strip["x"] - lst["x"], 0),
        ("报名卡右缘−标签栏右缘", (rsvp["x"] + rsvp["w"]) - (strip["x"] + strip["w"]), 0),
        ("列表顶边−报名卡顶边", lst["y"] - rsvp["y"], 0),
        ("列表底边−报名卡底边", (lst["y"] + lst["h"]) - (rsvp["y"] + rsvp["h"]), 0),
        ("标题条宽−画板宽", tb["w"] - canvas_w, 0),
    ]
    say("Q1c", all(near(v, want) for _label, v, want in grid),
        "、".join("%s %s" % (label, show(v)) for label, v, _want in grid))

    # ---- Q2 间距与文字度量 ----
    t1 = by[opening[0]]
    gaps = [
        ("标题条→标签栏", strip["y"] - (tb["y"] + tb["h"]), metrics["gap_header_strip"], TOL),
        ("标签栏→列表", lst["y"] - (strip["y"] + strip["h"]), metrics["gap_strip_list"], TOL),
        ("列表→报名卡", rsvp["x"] - (lst["x"] + lst["w"]), metrics["gap_columns"], TOL),
        ("卡片内边距·左", by[opening[0] + "-when"]["x"] - t1["x"], metrics["talk_padding"], TOL),
        ("卡片内边距·上", by[opening[0] + "-when"]["y"] - t1["y"], metrics["talk_padding"], TOL),
        ("卡片内边距·右", (t1["x"] + t1["w"]) - (by[opening[0] + "-code"]["x"] + by[opening[0] + "-code"]["w"]),
         metrics["talk_padding"], TOL),
        ("报名卡内边距·左", by["rsvp-head"]["x"] - rsvp["x"], metrics["rsvp_padding"], TOL),
        ("报名卡内边距·上", by["rsvp-head"]["y"] - rsvp["y"], metrics["rsvp_padding"], TOL),
        ("按钮下边距", (rsvp["y"] + rsvp["h"]) - (by["rsvp-go"]["y"] + by["rsvp-go"]["h"]),
         metrics["rsvp_button_bottom"], TOL),
    ]
    for a, c in zip(opening, opening[1:]):
        gaps.append(("卡片间距", by[c]["y"] - (by[a]["y"] + by[a]["h"]), metrics["gap_talks"], GAP_TOL))
    chips = ["chip-%d" % (i + 1) for i in range(len(days))]
    for a, c in zip(chips, chips[1:]):
        gaps.append(("标签间距", by[c]["x"] - (by[a]["x"] + by[a]["w"]), metrics["chip_gap"], GAP_TOL))
    bad = ["%s %s≠%s" % (label, show(v), want) for label, v, want, tol in gaps if not near(v, want, tol)]
    say("Q2a", not bad, "%d 处间距与内边距（%s）" % (len(gaps), "、".join(
        "%s %s" % (label, show(v)) for label, v, _want, _tol in gaps)) if not bad else "、".join(bad[:4]))

    bad, n = [], 0
    for name, want in nodes.items():
        if "type" not in want:
            continue
        rec = by[name]
        kind = want["type"]
        n += 1
        if not near(length(rec["size"]), kind["size"]):
            bad.append("%s.字号" % name)
        if "leading" in kind and not near(length(rec["leading"]), kind["leading"]):
            bad.append("%s.行高" % name)
        if "weight" in kind and rec["weight"] != str(kind["weight"]):
            bad.append("%s.字重" % name)
    say("Q2b", not bad, "文字节点 %d 个，字号、行高、字重与标注相等" % n if not bad
        else "%d 处不同 %s" % (len(bad), bad[:4]))

    # ---- Q3a 日程卡样式 ----
    cards = [by[name] for name in opening]
    want = nodes[opening[0]]
    ok = all(box_matches(c, nodes[c["node"]]["rect"]) and near(length(c["radius"]), want["radius"])
             and near(length(c["borderWidth"]), want["border_width"])
             and len(shadow_layers(c["shadow"])) == 1
             and same_layer(shadow_layers(c["shadow"])[0], parse_layer(want["shadow"]))
             for c in cards)
    say("Q3a", ok, "%d 张卡片 %sx%s、圆角 %s px、边框 %s px、阴影 %s（标注 %s）"
        % (len(cards), show(cards[0]["w"]), show(cards[0]["h"]), show(length(cards[0]["radius"])),
           show(length(cards[0]["borderWidth"])), layer_text(shadow_layers(cards[0]["shadow"])[0]),
           want["shadow"]))

    drv.shot("01-default")

    # ---- F1a / F1b / F4b 日期标签筛选 ----
    f1a_bad, f1b_bad, counts, seen = [], [], [], []
    for i, day in enumerate(days):
        chip = "chip-%d" % (i + 1)
        drv.tap("#" + chip)
        p = drv.probe()
        by = index_nodes(p)
        names = talks_in(p)
        expect = sorted([r for r in rows if r["date"] == day["date"]], key=lambda r: r["time"])
        ids = [by[name]["session"] for name in names]
        counts.append(len(names))
        seen.extend(ids)
        if ids != [r["session_id"] for r in expect]:
            f1a_bad.append(day["short"])
        for name in names:
            if by[name + "-day"]["copy"] != tpl["day_line"].format(cn=day["cn"], weekday=day["weekday"]):
                f1a_bad.append(day["short"] + " 日期行")
        selected = [c for c in chips if by[c]["ariaSelected"] == "true"]
        want_tally = tpl["tally"].format(short=day["short"], n=len(expect), total=len(rows))
        sel = states["chip_selected"]
        style_ok = (selected == [chip] and by[chip]["fill"] == rgb(sel["fill"])
                    and by[chip]["borderColor"] == rgb(sel["border"])
                    and by[chip + "-day"]["color"] == rgb(sel["text"])
                    and by[chip + "-num"]["color"] == rgb(sel["sub"])
                    and by[chip + "-wk"]["color"] == rgb(sel["sub"]))
        if not style_ok or by["tally"]["copy"] != want_tally:
            f1b_bad.append(day["short"])
        if i == 1:
            drv.shot("02-day-2")
    say("F1a", not f1a_bad, "%d 个日期：%s 场，场次编号与日期行与 CSV 一致"
        % (len(days), "/".join(str(c) for c in counts)) if not f1a_bad else "不一致 %s" % "、".join(f1a_bad[:4]))
    say("F1b", not f1b_bad, "每次只有被点的标签 aria-selected=true 且取选中态取值；摘要行与标签同步"
        if not f1b_bad else "不一致 %s" % "、".join(f1b_bad[:4]))
    all_ids = sorted(r["session_id"] for r in rows)
    say("F4b", len(seen) == len(rows) and sorted(set(seen)) == all_ids,
        "五个日期合计 %d 场，编号 %d 个、不重复，与 CSV 的 %d 个编号一致"
        % (len(seen), len(set(seen)), len(all_ids)))

    # ---- F1c 键盘 ----
    drv.press("#chip-4", "Enter")
    pk = drv.probe()
    bk = index_nodes(pk)
    day4 = next(d for d in days if d["date"] == days[3]["date"])
    ids4 = [bk[n]["session"] for n in talks_in(pk)]
    ok4 = (ids4 == [r["session_id"] for r in sorted([r for r in rows if r["date"] == day4["date"]],
                                                    key=lambda r: r["time"])]
           and bk["chip-4"]["ariaSelected"] == "true")
    drv.press("#chip-2", "Space")
    ps = drv.probe()
    bs = index_nodes(ps)
    day2 = next(d for d in days if d["date"] == days[1]["date"])
    ids2 = [bs[n]["session"] for n in talks_in(ps)]
    ok2 = (ids2 == [r["session_id"] for r in sorted([r for r in rows if r["date"] == day2["date"]],
                                                    key=lambda r: r["time"])]
           and bs["chip-2"]["ariaSelected"] == "true")
    say("F1c", ok4 and ok2,
        "第 4 个标签按 Enter → %s：%s（%d 场，aria-selected=%s）；第 2 个标签按空格 → %s：%s（%d 场，aria-selected=%s）"
        % (day4["short"], "、".join(ids4), len(ids4), bk["chip-4"]["ariaSelected"],
           day2["short"], "、".join(ids2), len(ids2), bs["chip-2"]["ariaSelected"]))

    # ---- F2b / Q3b 选中一场 ----
    drv.tap("#chip-1")
    drv.tap("#talk-2")
    p = drv.probe()
    by = index_nodes(p)
    names = talks_in(p)
    picked = by[names[1]]
    s2 = by_id[picked["session"]]
    ok = (button_ready(by) and pressed(by) == [names[1]] and panel_text(by) == panel_for(s2)
          and picked["borderColor"] == rgb(states["talk_selected"]["border"]))
    say("F2b", ok, "点第 2 张卡（%s）：按钮可用、底色 %s；面板「%s」「%s」「%s」「%s」；只有这张卡 aria-pressed=true、边框 %s"
        % (s2["session_id"], by["rsvp-go"]["fill"], *panel_text(by), picked["borderColor"]))
    drv.shot("03-picked")

    layers = shadow_layers(picked["shadow"])
    others = [by[n] for n in names if n != names[1]]
    ok = (len(layers) == 2 and same_layer(layers[0], parse_layer(states["talk_selected"]["ring"]))
          and same_layer(layers[1], parse_layer(nodes[names[1]]["shadow"]))
          and all(o["borderColor"] == rgb(nodes[o["node"]]["border_color"]) for o in others))
    say("Q3b", ok, "选中卡边框 %s；光环 %s；底影 %s；其余 %d 张边框未变"
        % (picked["borderColor"], layer_text(layers[0]) if layers else "无",
           layer_text(layers[1]) if len(layers) > 1 else "无", len(others)))

    # ---- Q3c 设计稿对位 ----
    try:
        _layers, members = svg_index()
    except Exception as exc:
        members = {}
        svg_err = type(exc).__name__
    else:
        svg_err = ""
    bad, n = [], 0
    for name in names:
        for suffix in ("", "-when", "-code"):
            key = name + suffix
            entry = members.get(key)
            rect = body_rect(entry["group"]) if entry else None
            if rect is None:
                bad.append(key + ":设计稿缺 rect")
                continue
            n += 1
            stroke = float(rect.get("stroke-width", "0") or 0)
            outer = {"x": float(rect.get("x")) - stroke / 2.0, "y": float(rect.get("y")) - stroke / 2.0,
                     "w": float(rect.get("width")) + stroke, "h": float(rect.get("height")) + stroke}
            want = nodes[key]
            if not box_matches(by[key], outer):
                bad.append("%s:外框" % key)
            if rect.get("rx") is None or not near(float(rect.get("rx")), length(by[key]["radius"])):
                bad.append("%s:圆角" % key)
            if not near(stroke, length(by[key]["borderWidth"])):
                bad.append("%s:描边" % key)
    say("Q3c", not bad and not svg_err, "设计稿里卡片、时间面板、编号徽标 %d 个 rect，外框、圆角、描边宽度与成品相等" % n
        if not bad and not svg_err else ("设计稿无法解析：%s" % svg_err) if svg_err else "、".join(bad[:4]))

    # ---- F2c / F2d / F2e ----
    drv.tap("#talk-1")
    p = drv.probe()
    by = index_nodes(p)
    names = talks_in(p)
    s1 = by_id[by[names[0]]["session"]]
    say("F2c", button_ready(by) and pressed(by) == [names[0]] and panel_text(by) == panel_for(s1),
        "改选第 1 张卡（%s）：只有它 aria-pressed=true；面板「%s」「%s」"
        % (s1["session_id"], by["rsvp-pick-name"]["copy"], by["rsvp-pick-by"]["copy"]))

    drv.tap("#talk-1")
    p = drv.probe()
    by = index_nodes(p)
    say("F2d", button_idle(by) and not pressed(by),
        "再点一次：按钮 disabled=%s、面板「%s」、%d 张卡片均未按下"
        % (str(by["rsvp-go"]["disabled"]).lower(), by["rsvp-pick-name"]["copy"], len(talks_in(p))))

    drv.tap("#talk-3")
    p = drv.probe()
    by = index_nodes(p)
    s3 = by_id[by["talk-3"]["session"]]
    drv.tap("#chip-2")
    p = drv.probe()
    by = index_nodes(p)
    names = talks_in(p)
    kept = (button_ready(by) and not pressed(by) and panel_text(by) == panel_for(s3)
            and by["rsvp-msg"]["copy"] == nodes["rsvp-msg"]["copy"])
    drv.tap("#chip-1")
    p = drv.probe()
    by = index_nodes(p)
    back = pressed(by) == ["talk-3"] and button_ready(by)
    say("F2e", kept and back,
        "选中 %s 后换到 %s：面板与按钮不变、%d 张卡片均未按下；换回后 %s 仍是按下态"
        % (s3["session_id"], days[1]["short"], len(names), s3["session_id"]))

    # ---- F3a / F3b / F3c 报名回执 ----
    before = len(drv.requests)
    drv.tap("#talk-2")
    drv.fill("#rsvp-who", "演示用户")
    drv.fill("#rsvp-mail", "demo@example.org")
    drv.tap("#rsvp-go")
    p = drv.probe()
    by = index_nodes(p)
    names = talks_in(p)
    booked = by[names[1]]
    s2 = by_id[booked["session"]]
    day = next(d for d in days if d["date"] == s2["date"])
    want_note = tpl["receipt"].format(id=s2["session_id"], cn=day["cn"], start=s2["time"].split("–")[0])
    go = by["rsvp-go"]
    code = by[names[1] + "-code"]
    ok = (by["rsvp-msg"]["copy"] == want_note
          and go["copy"] == tpl["button_booked"].format(id=s2["session_id"]) and go["disabled"]
          and go["ariaDisabled"] == "true" and go["done"] == "true"
          and go["fill"] == rgb(states["button_booked"]["fill"])
          and go["color"] == rgb(states["button_booked"]["text"])
          and code["fill"] == rgb(states["talk_booked"]["badge_fill"])
          and code["color"] == rgb(states["talk_booked"]["badge_text"])
          and by["rsvp-who"]["value"] == "演示用户" and by["rsvp-mail"]["value"] == "demo@example.org")
    say("F3a", ok, "回执「%s」；按钮「%s」disabled=%s、底色 %s；徽标底色 %s；输入框的值原样保留"
        % (by["rsvp-msg"]["copy"], go["copy"], str(go["disabled"]).lower(), go["fill"], code["fill"]))
    drv.shot("04-booked")
    added = len(drv.requests) - before
    say("F3b", added == 0, "填表与提交过程新增请求 %d 个" % added)

    drv.tap("#talk-1")
    p = drv.probe()
    by = index_nodes(p)
    reset = (button_ready(by) and by["rsvp-msg"]["copy"] == nodes["rsvp-msg"]["copy"]
             and by["talk-2"]["booked"] == "true" and by["talk-1"]["booked"] == "false")
    drv.tap("#talk-2")
    p = drv.probe()
    by = index_nodes(p)
    again = (by["rsvp-go"]["copy"] == tpl["button_booked"].format(id=s2["session_id"])
             and by["rsvp-go"]["disabled"] and by["rsvp-go"]["done"] == "true")
    say("F3c", reset and again, "改选第 1 张卡：按钮恢复可用与「%s」、回执恢复默认文案；改回 %s：按钮仍是「%s」"
        % (tpl["button"], s2["session_id"], by["rsvp-go"]["copy"]))

    # ---- N1 / N2 运行状况 ----
    say("N1", not drv.errors, "控制台 error 与未捕获异常共 %d 条" % len(drv.errors)
        if not drv.errors else "%d 条：%s" % (len(drv.errors), drv.errors[0][:80]))
    base = drv.url_base
    local = [u for u in drv.requests if not u.startswith("data:")]
    ext = [u for u in local if not u.startswith(base)]
    say("N2", not ext, "请求 %d 个，外链 %d 个" % (len(local), len(ext))
        if not ext else "外链 %d 个：%s" % (len(ext), ext[0][:80]))


# ---------------------------------------------------------------- 输出

def emit(results):
    width = max(display_width(name) for _aid, name, _scope in CHECKS)
    lines = []
    total = passed = 0
    for aid, name, scope in CHECKS:
        modes = ("file", "http") if scope == "page" else ("",)
        for mode in modes:
            if (aid, mode) not in results:
                continue
            ok, measured = results[(aid, mode)]
            prefix = "%s:// " % mode if mode else ""
            lines.append("%s  %s  %s  %s%s" % ("PASS" if ok else "FAIL", aid, pad(name, width), prefix, measured))
            total += 1
            passed += 1 if ok else 0
    lines.append("合计 %d 条断言：PASS %d，FAIL %d" % (total, passed, total - passed))
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    return 0 if passed == total else 1


def main():
    parser = argparse.ArgumentParser(description="活动日程页设计稿复刻 · rubric 自动判定")
    parser.add_argument("--viewport", default="1440x900", help="判定视口，默认 1440x900")
    parser.add_argument("--port", type=int, default=0, help="本地服务端口，默认自动选取")
    parser.add_argument("--shots", default=None, help="把各状态截图存到这个目录")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except Exception:
            pass

    started = time.time()
    vw, vh = (int(x) for x in args.viewport.lower().split("x"))
    results = {}

    def put(aid, ok, measured, mode=""):
        results[(aid, mode)] = (bool(ok), str(measured))

    try:
        spec, rows, days, nodes = load_inputs()
    except Exception as exc:
        sys.stderr.write("[check] 读不到 02-inputs/标注.json 或 sessions.csv：%s\n" % exc)
        return 1

    run_static(put, spec)

    try:
        from importlib.metadata import version
        from playwright.sync_api import sync_playwright
        put("E1", True, "playwright %s" % version("playwright"))
    except Exception as exc:
        put("E1", False, "导入 playwright 失败：%s" % type(exc).__name__)
        emit(results)
        sys.stderr.write("[check] 需要 Playwright：pip install playwright && playwright install chromium\n")
        return 2

    shots = None
    if args.shots:
        shots = Path(args.shots)
        shots.mkdir(parents=True, exist_ok=True)

    if vw < spec["canvas"]["width"] or vh < spec["canvas"]["height"]:
        sys.stderr.write("[check] 视口 %dx%d 小于画板 %dx%d，版面类断言会 FAIL\n"
                         % (vw, vh, spec["canvas"]["width"], spec["canvas"]["height"]))

    file_url = PAGE.as_uri()
    file_base = file_url.rsplit("/", 1)[0] + "/"
    httpd = start_server(args.port)
    port = httpd.server_address[1]
    http_url = "http://127.0.0.1:%d/" % port
    timed_out = False
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                for mode, url, base in (("file", file_url, file_base), ("http", http_url, http_url)):
                    if time.time() - started > TIME_LIMIT:
                        timed_out = True
                        break
                    drv = None
                    done = set()

                    def record(aid, ok, measured, m=mode, _done=done):
                        _done.add(aid)
                        put(aid, ok, measured, m)

                    try:
                        drv = Driver(browser, url, base, vw, vh, mode, shots)
                        run_page(record, drv, mode, spec, rows, days, nodes)
                    except Exception as exc:
                        first = (str(exc).splitlines() or [""])[0].strip()
                        reason = "%s：%s" % (type(exc).__name__, first[:100])
                        for aid, _name, scope in CHECKS:
                            if scope == "page" and aid not in done:
                                put(aid, False, "判定中断（%s）" % reason, mode)
                        sys.stderr.write("[check] %s 模式中断：%s\n" % (mode, reason))
                    finally:
                        if drv is not None:
                            try:
                                drv.close()
                            except Exception:
                                pass
            finally:
                browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    elapsed = time.time() - started
    put("E2", not timed_out and elapsed <= TIME_LIMIT, "全程用时在 %d 秒上限内" % int(TIME_LIMIT))
    code = emit(results)
    sys.stderr.write("[check] file=%s http=%s viewport=%dx%d elapsed=%.2fs\n"
                     % (file_url, http_url, vw, vh, elapsed))
    if timed_out or elapsed > TIME_LIMIT:
        return 3
    return code


if __name__ == "__main__":
    raise SystemExit(main())
