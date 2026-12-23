# -*- coding: utf-8 -*-
"""tools/gen_assets.py —— 合成输入素材，并按取值表画设计稿、导出标注。

在 task/ 目录下执行：

    python tools/gen_assets.py           # 生成并写盘 4 个文件
    python tools/gen_assets.py --check   # 只比对不写盘；全部一致时退出码 0

写盘的 4 个文件：

    02-inputs/sessions.csv              12 场日程（固定随机种子合成，5 个日期）
    03-reference/src/sessions-data.js   由 sessions.csv 派生的页面数据
    02-inputs/设计稿-日程页.svg          按取值表画的分层稿（四个图层）
    02-inputs/标注.json                 同一张取值表导出

取值表（画板、配色、间距、每个节点的 x/y/w/h、字号、行高、圆角、边框、阴影）
写死在本文件里；设计稿、标注与成品样式都对着这一张表。脚本不读外部数据，
不涉及真实活动与嘉宾信息。
"""
import argparse
import csv
import datetime
import io
import json
import math
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SEED = 20270305

DATES = ["2027-11-10", "2027-11-11", "2027-11-12", "2027-11-13", "2027-11-14"]
SLOTS = [("08:40", "09:30"), ("10:00", "10:50"), ("13:20", "14:10"), ("15:00", "15:50")]
ROOMS = ["南厅 201", "南厅 305", "北厅 102", "北厅 208"]
TOPICS = [
    "版式网格", "字体配对", "图表标注", "色彩系统", "图标语言", "数据叙事",
    "动效节奏", "地图制图", "表格设计", "印刷适配", "阅读器排版", "无障碍阅读",
]
SHAPES = [
    "{t}：从草图到定稿", "十分钟讲清{t}", "{t}的常见误区",
    "用三个例子说透{t}", "当{t}遇到长文本", "{t}现场演示",
]
SURNAMES = ["沈", "陆", "顾", "谢", "程", "傅", "霍", "祁", "晏", "骆", "裴", "简"]
GIVEN = ["知遥", "景行", "清晏", "明川", "星野", "南乔", "怀瑾", "一苇", "听澜", "照野", "青梧", "拾安"]
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
COLUMNS = ["session_id", "date", "time", "title", "speaker", "room"]

# ---------------------------------------------------------------- 文案与取值表

ORG = "潮汐原野信息设计社"
HEADLINE = "2027 潮汐原野排版周｜日程与预约"
DATELINE = "2027-11-10 至 11-14 · 潮汐原野信息设计社"
SCENE = "设计稿像素级复刻"
QUESTION_TYPE = "Visual Coding 参考设计复刻"
DIFFICULTY = "中等"
TOPICLINE = "场景：%s · 题型：%s · 难度：%s" % (SCENE, QUESTION_TYPE, DIFFICULTY)

PAPER = "#f5f1ea"
SURFACE = "#fffdf8"
INK = "#33284a"
ON_INK = "#fff6e9"
ON_INK_SOFT = "#e6c9a2"
TEXT = "#2a2433"
MUTED = "#6f6480"
LINE = "#e2d9cb"
ACCENT = "#a0460f"
ACCENT_SOFT = "#f9e6d6"
DISABLED_BG = "#ebe4d8"
DISABLED_TEXT = "#a69c8d"
PLACEHOLDER = "#b5ab9c"

PALETTE = {
    "paper": PAPER, "surface": SURFACE, "ink": INK, "on_ink": ON_INK, "on_ink_soft": ON_INK_SOFT,
    "text": TEXT, "muted": MUTED, "line": LINE, "accent": ACCENT, "accent_soft": ACCENT_SOFT,
    "disabled_bg": DISABLED_BG, "disabled_text": DISABLED_TEXT, "placeholder": PLACEHOLDER,
}

TALK_SHADOW = "0 4px 14px rgba(51, 40, 74, 0.09)"
RSVP_SHADOW = "0 12px 32px rgba(51, 40, 74, 0.12)"
TALK_RING = "0 0 0 3px rgba(160, 70, 15, 0.24)"

FONT_FAMILY = ('system-ui, -apple-system, "Segoe UI", "PingFang SC", "Hiragino Sans GB", '
               '"Microsoft YaHei", "Noto Sans CJK SC", sans-serif')

CANVAS = {"width": 1440, "height": 900, "fill": PAPER}
VIEWPORT = {"width": 1440, "height": 900}

HEADER = (0, 0, 1440, 96)
STRIP = (96, 132, 1248, 56)
LIST = (96, 216, 780, 612)
RSVP = (924, 216, 420, 612)
CHIP = (224, 56, 256)       # 宽、高、节距
TALK = (780, 132, 148)      # 宽、高、节距
WHEN = (176, 104)           # 卡内时间面板

METRICS = {
    "margin_x": 96,
    "gap_header_strip": STRIP[1] - (HEADER[1] + HEADER[3]),
    "gap_strip_list": LIST[1] - (STRIP[1] + STRIP[3]),
    "gap_columns": RSVP[0] - (LIST[0] + LIST[2]),
    "gap_talks": TALK[2] - TALK[1],
    "talk_padding": 14,
    "chip_gap": CHIP[2] - CHIP[0],
    "rsvp_padding": 24,
    "rsvp_button_bottom": 24,
}

TEMPLATES = {
    "tally": "{short} 当天 {n} 场 · 全周共 {total} 场",
    "day_line": "{cn} {weekday}",
    "chip_count": "{n} 场",
    "speaker_line": "分享人：{name}",
    "place_line": "地点：{room}",
    "when_line": "{cn} {time}",
    "button": "提交预约",
    "button_booked": "已预约 · {id}",
    "receipt": "已预约 {id} · {cn} {start}（演示，未提交）",
}

STATES = {
    "chip_selected": {"fill": INK, "border": INK, "text": ON_INK, "sub": ON_INK_SOFT},
    "talk_selected": {"border": ACCENT, "ring": TALK_RING},
    "talk_booked": {"badge_fill": ACCENT, "badge_text": ON_INK},
    "button_enabled": {"fill": ACCENT, "text": ON_INK},
    "button_booked": {"fill": ACCENT_SOFT, "text": ACCENT},
}

# ---------------------------------------------------------------- 数据

def build_sessions():
    """固定随机种子合成 12 场：第 1 天 4 场（设计稿画 4 张卡），其余 4 天各 2 场。"""
    rng = random.Random(SEED)
    shapes = SHAPES * 2
    rng.shuffle(shapes)
    titles = [shape.format(t=topic) for shape, topic in zip(shapes, TOPICS)]
    surnames = SURNAMES[:]
    rng.shuffle(surnames)
    givens = GIVEN[:]
    rng.shuffle(givens)
    speakers = [s + g for s, g in zip(surnames, givens)]
    rows = []
    for index, date in enumerate(DATES):
        count = 4 if index == 0 else 2
        if index == 0:
            slot_ids = list(range(len(SLOTS)))
        else:
            slot_ids = sorted(rng.sample(range(len(SLOTS)), count))
        rooms = rng.sample(ROOMS, count)
        for slot_id, room in zip(slot_ids, rooms):
            start, end = SLOTS[slot_id]
            rows.append({
                "date": date,
                "time": "%s–%s" % (start, end),
                "title": titles.pop(0),
                "speaker": speakers.pop(0),
                "room": room,
            })
    rows.sort(key=lambda r: (r["date"], r["time"]))
    out = []
    for n, row in enumerate(rows, 1):
        item = {"session_id": "T%d" % (100 + n)}
        item.update(row)
        out.append(item)
    return out


def build_days(sessions):
    days = []
    for date in DATES:
        d = datetime.date.fromisoformat(date)
        days.append({
            "date": date,
            "short": date[5:],
            "cn": "%d月%d日" % (d.month, d.day),
            "weekday": WEEKDAY_CN[d.weekday()],
            "count": sum(1 for s in sessions if s["date"] == date),
        })
    return days


def render_csv(sessions):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for s in sessions:
        writer.writerow(s)
    return buf.getvalue()


def render_js(sessions, days):
    feed = {"seed": SEED, "source": "02-inputs/sessions.csv", "days": days, "sessions": sessions}
    body = json.dumps(feed, ensure_ascii=False, indent=2)
    return ("/* 由 tools/gen_assets.py 生成，请勿手改。\n"
            "   数据源：02-inputs/sessions.csv（固定随机种子 %d 合成）。 */\n"
            "window.SCHEDULE_FEED = %s;\n" % (SEED, body))


# ---------------------------------------------------------------- 节点取值表

FIELD_ORDER = ["fill", "radius", "border_width", "border_color", "shadow", "type", "color", "anchor",
               "copy", "placeholder", "placeholder_color", "wrap", "slot", "day", "session", "active"]


def make(node_id, layer, parent, role, x, y, w, h, **kw):
    item = {"node": node_id, "layer": layer, "parent": parent, "role": role,
            "rect": {"x": x, "y": y, "w": w, "h": h}}
    for key in FIELD_ORDER:
        if key in kw:
            item[key] = kw[key]
    return item


def words(node_id, layer, parent, x, y, w, h, size, leading, weight, color, copy, anchor="left", **kw):
    return make(node_id, layer, parent, "text", x, y, w, h,
                type={"size": size, "leading": leading, "weight": weight},
                color=color, anchor=anchor, copy=copy, **kw)


def build_nodes(sessions, days):
    nodes = []
    # ---- 标题条 ----
    nodes.append(make("titlebar", "titlebar", "", "zone", *HEADER, fill=SURFACE))
    nodes.append(make("mark", "titlebar", "titlebar", "svg", 96, 24, 48, 48, fill="transparent"))
    nodes.append(words("org", "titlebar", "titlebar", 160, 22, 260, 19, 13, 19, 400, MUTED, ORG))
    nodes.append(words("headline", "titlebar", "titlebar", 160, 44, 640, 36, 26, 36, 700, TEXT, HEADLINE))
    nodes.append(words("dateline", "titlebar", "titlebar", 880, 26, 464, 21, 14, 21, 700, TEXT, DATELINE,
                       anchor="right"))
    nodes.append(words("topicline", "titlebar", "titlebar", 840, 54, 504, 19, 13, 19, 400, MUTED, TOPICLINE,
                       anchor="right"))
    nodes.append(make("rule", "titlebar", "titlebar", "rule", 0, 92, 1440, 4, fill=ACCENT))
    # ---- 日期标签栏 ----
    nodes.append(make("daytabs", "daytabs", "", "zone", *STRIP, fill="transparent"))
    for i, day in enumerate(days):
        n = i + 1
        x = STRIP[0] + i * CHIP[2]
        on = (i == 0)
        cid = "chip-%d" % n
        nodes.append(make(cid, "daytabs", "daytabs", "button", x, STRIP[1], CHIP[0], CHIP[1],
                          fill=INK if on else SURFACE, radius=10, border_width=2,
                          border_color=INK if on else LINE, slot=n, day=day["date"], active=on))
        nodes.append(words(cid + "-day", "daytabs", cid, x + 18, STRIP[1] + 8, 130, 23, 16, 23, 700,
                          ON_INK if on else TEXT, day["cn"]))
        nodes.append(words(cid + "-num", "daytabs", cid, x + 150, STRIP[1] + 10, 56, 19, 12, 19, 400,
                          ON_INK_SOFT if on else MUTED, TEMPLATES["chip_count"].format(n=day["count"]),
                          anchor="right"))
        nodes.append(words(cid + "-wk", "daytabs", cid, x + 18, STRIP[1] + 32, 130, 17, 12, 17, 400,
                          ON_INK_SOFT if on else MUTED, day["weekday"]))
    # ---- 日程卡列表（默认状态：第 1 个日期的 4 场）----
    nodes.append(make("sessionlist", "sessionlist", "", "zone", *LIST, fill="transparent"))
    first = days[0]
    opening = [s for s in sessions if s["date"] == first["date"]]
    for i, s in enumerate(opening):
        n = i + 1
        y = LIST[1] + i * TALK[2]
        tid = "talk-%d" % n
        nodes.append(make(tid, "sessionlist", "sessionlist", "card", LIST[0], y, TALK[0], TALK[1],
                          fill=SURFACE, radius=14, border_width=2, border_color=LINE, shadow=TALK_SHADOW,
                          slot=n, session=s["session_id"]))
        nodes.append(make(tid + "-when", "sessionlist", tid, "box", LIST[0] + 14, y + 14, WHEN[0], WHEN[1],
                          fill=PAPER, radius=8))
        nodes.append(words(tid + "-day", "sessionlist", tid + "-when", LIST[0] + 28, y + 26, 148, 18, 12, 18,
                           400, MUTED, TEMPLATES["day_line"].format(cn=first["cn"], weekday=first["weekday"])))
        nodes.append(words(tid + "-clock", "sessionlist", tid + "-when", LIST[0] + 28, y + 50, 148, 26, 17, 26,
                           700, TEXT, s["time"]))
        nodes.append(words(tid + "-place", "sessionlist", tid + "-when", LIST[0] + 28, y + 84, 148, 20, 13, 20,
                           400, MUTED, s["room"]))
        nodes.append(words(tid + "-name", "sessionlist", tid, LIST[0] + 212, y + 34, 440, 30, 20, 30, 700,
                           TEXT, s["title"]))
        nodes.append(words(tid + "-by", "sessionlist", tid, LIST[0] + 212, y + 74, 440, 22, 14, 22, 400,
                           MUTED, TEMPLATES["speaker_line"].format(name=s["speaker"])))
        nodes.append(make(tid + "-code", "sessionlist", tid, "badge", LIST[0] + TALK[0] - 14 - 64, y + 34, 64, 28,
                          fill=ACCENT_SOFT, radius=6, type={"size": 12, "leading": 28, "weight": 700},
                          color=ACCENT, anchor="center", copy=s["session_id"]))
    nodes.append(words("tally", "sessionlist", "sessionlist", LIST[0], LIST[1] + 4 * TALK[2], LIST[2], 19,
                       12, 19, 400, MUTED,
                       TEMPLATES["tally"].format(short=first["short"], n=len(opening), total=len(sessions))))
    # ---- 报名卡（默认状态：未选场次）----
    nodes.append(make("signupcard", "signupcard", "", "zone", *RSVP, fill=SURFACE, radius=18, border_width=2,
                      border_color=LINE, shadow=RSVP_SHADOW))
    left = RSVP[0] + 24
    inner = RSVP[2] - 48
    nodes.append(words("rsvp-head", "signupcard", "signupcard", left, 240, inner, 32, 21, 32, 700, TEXT, "预约这场"))
    nodes.append(words("rsvp-tip", "signupcard", "signupcard", left, 294, inner, 20, 13, 20, 400, MUTED,
                       "先在左边点一场日程，再点下面的按钮。"))
    nodes.append(make("rsvp-pick", "signupcard", "signupcard", "box", left, 336, inner, 160, fill=PAPER, radius=10))
    nodes.append(make("rsvp-pick-mark", "signupcard", "rsvp-pick", "svg", left + 16, 352, 18, 18,
                      fill="transparent"))
    nodes.append(words("rsvp-pick-cap", "signupcard", "rsvp-pick", left + 42, 352, 300, 19, 12, 19, 400, MUTED,
                       "当前选择"))
    nodes.append(words("rsvp-pick-name", "signupcard", "rsvp-pick", left + 16, 381, 340, 29, 19, 29, 700, TEXT,
                       "还没有选场次"))
    nodes.append(words("rsvp-pick-when", "signupcard", "rsvp-pick", left + 16, 414, 340, 20, 13, 20, 400, MUTED,
                       "点左边的日程卡选一场"))
    nodes.append(words("rsvp-pick-by", "signupcard", "rsvp-pick", left + 16, 438, 340, 20, 13, 20, 400, MUTED,
                       "分享人：—"))
    nodes.append(words("rsvp-pick-place", "signupcard", "rsvp-pick", left + 16, 462, 340, 20, 13, 20, 400, MUTED,
                       "地点：—"))
    nodes.append(words("rsvp-who-label", "signupcard", "signupcard", left, 518, inner, 18, 12, 18, 400, MUTED,
                       "称呼"))
    nodes.append(make("rsvp-who", "signupcard", "signupcard", "input", left, 542, inner, 44, fill=SURFACE, radius=8,
                      border_width=2, border_color=LINE, type={"size": 14}, color=TEXT,
                      placeholder="怎么称呼你", placeholder_color=PLACEHOLDER))
    nodes.append(words("rsvp-mail-label", "signupcard", "signupcard", left, 608, inner, 18, 12, 18, 400, MUTED,
                       "邮箱"))
    nodes.append(make("rsvp-mail", "signupcard", "signupcard", "input", left, 632, inner, 44, fill=SURFACE, radius=8,
                      border_width=2, border_color=LINE, type={"size": 14}, color=TEXT,
                      placeholder="you@example.org", placeholder_color=PLACEHOLDER))
    nodes.append(words("rsvp-msg", "signupcard", "signupcard", left, 696, inner, 38, 13, 19, 400, MUTED,
                       "演示页面：信息只留在本机，不会提交到任何服务器。", wrap=True))
    nodes.append(make("rsvp-go", "signupcard", "signupcard", "button", left, 756, inner, 48, fill=DISABLED_BG,
                      radius=10, border_width=0, type={"size": 17, "leading": 25, "weight": 700},
                      color=DISABLED_TEXT, anchor="center", copy=TEMPLATES["button"]))

    by_id = {item["node"]: item for item in nodes}
    for item in nodes:
        if item["parent"]:
            box = by_id[item["parent"]]["rect"]
            item["offset"] = {"x": item["rect"]["x"] - box["x"], "y": item["rect"]["y"] - box["y"]}
    return nodes


# ---------------------------------------------------------------- 设计稿 SVG

def mark_icon():
    return ('<rect x="0" y="0" width="48" height="48" rx="10" fill="%s"/>'
            '<circle cx="24" cy="24" r="15" fill="none" stroke="%s" stroke-width="2"/>'
            '<path d="M16 18.5 H32 M24 18.5 V32" fill="none" stroke="%s" stroke-width="3.2" '
            'stroke-linecap="round"/>' % (INK, ON_INK_SOFT, ON_INK))


def pick_icon():
    return ('<circle cx="9" cy="9" r="7.4" fill="none" stroke="%s" stroke-width="1.6"/>'
            '<path d="M5.6 9.3 L8.2 11.9 L12.6 6.6" fill="none" stroke="%s" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round"/>' % (MUTED, ACCENT))


ICONS = {"mark": mark_icon, "rsvp-pick-mark": pick_icon}

ATTR_ORDER = ["fill", "radius", "border_width", "border_color", "shadow", "size", "leading", "weight",
              "color", "anchor", "copy", "placeholder", "placeholder_color", "wrap", "slot", "day",
              "session", "active"]
BOX_ROLES = ("zone", "rule", "box", "card", "button", "badge", "input")


def esc(value):
    return (str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def plain(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and abs(value - round(value)) < 1e-9:
        value = int(round(value))
    return str(value)


def flat_attrs(item):
    out = {"x": item["rect"]["x"], "y": item["rect"]["y"], "w": item["rect"]["w"], "h": item["rect"]["h"]}
    for key in FIELD_ORDER:
        if key not in item:
            continue
        value = item[key]
        if key == "type":
            out.update(value)
        else:
            out[key] = value
    return out


def data_attrs(item):
    parts = ['data-node="%s"' % esc(item["node"]), 'data-layer="%s"' % esc(item["layer"]),
             'data-parent="%s"' % esc(item["parent"]), 'data-role="%s"' % esc(item["role"])]
    flat = flat_attrs(item)
    for key in ["x", "y", "w", "h"] + ATTR_ORDER:
        if key in flat:
            parts.append('data-%s="%s"' % (key.replace("_", "-"), esc(plain(flat[key]))))
    return " ".join(parts)


def shadow_parts(value):
    m = re.match(r"^\s*(-?\d+)(?:px)?\s+(-?\d+)(?:px)?\s+(\d+)(?:px)?\s+"
                 r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([0-9.]+)\)\s*$", value)
    if not m:
        raise ValueError("阴影取值无法解析：%s" % value)
    dx, dy, blur, r, g, b, alpha = m.groups()
    return {"dx": int(dx), "dy": int(dy), "blur": int(blur), "rgb": (int(r), int(g), int(b)),
            "alpha": float(alpha)}


def baseline_y(top, leading, size, snap="floor"):
    """按浏览器行盒的算法取文字基线。

    行内盒的内容区高 = 1.25 × 字号（四舍五入到像素），行内盒顶 = 行框顶 + 半行距（向下取整），
    基线 = 行内盒顶 + 字号。度量取字体栈里 Windows 上 system-ui 解析到的中文字体的排版度量
    （上行 1 em、下行 0.25 em）。成品里文字用同一个字体栈和同样的行高，设计稿与成品的字形
    因此落在同一像素行上。
    """
    content = math.floor(1.25 * size + 0.5)
    edge = top + (leading - content) / 2.0
    return (math.floor(edge + 0.5) if snap == "round" else math.floor(edge + 1e-9)) + size


def svg_text(x, y, w, h, item, copy, color, leading=None, snap="floor"):
    size = item["type"]["size"]
    anchor = {"left": "start", "center": "middle", "right": "end"}[item.get("anchor", "left")]
    tx = x if anchor == "start" else (x + w / 2.0 if anchor == "middle" else x + w)
    if leading:
        top, line = y, leading
    else:
        line = item["type"].get("leading") or h
        top = y + (h - line) / 2.0
    ty = baseline_y(top, line, size, snap)
    attrs = ['x="%s"' % plain(tx), 'y="%s"' % plain(ty), 'font-size="%s"' % plain(size),
             'fill="%s"' % color, 'text-anchor="%s"' % anchor]
    weight = item["type"].get("weight", 400)
    if weight != 400:
        attrs.append('font-weight="%s"' % plain(weight))
    return "<text %s>%s</text>" % (" ".join(attrs), esc(copy))


def draw_node(item):
    rect = item["rect"]
    x, y, w, h = rect["x"], rect["y"], rect["w"], rect["h"]
    role = item["role"]
    if role == "text":
        return svg_text(x, y, w, h, item, item["copy"], item["color"], item["type"]["leading"])
    if role == "svg":
        return '<g transform="translate(%s %s)">%s</g>' % (plain(x), plain(y), ICONS[item["node"]]())
    out = []
    bw = item.get("border_width", 0)
    if item.get("shadow"):
        sh = shadow_parts(item["shadow"])
        out.append('<rect data-part="shade" x="%s" y="%s" width="%s" height="%s" rx="%s" fill="#%02x%02x%02x" '
                   'fill-opacity="%s" filter="url(#soft-%d)"/>'
                   % (plain(x + sh["dx"]), plain(y + sh["dy"]), plain(w), plain(h), plain(item.get("radius", 0)),
                      sh["rgb"][0], sh["rgb"][1], sh["rgb"][2], plain(sh["alpha"]), sh["blur"]))
    inset = bw / 2.0
    attrs = ['data-part="body"', 'x="%s"' % plain(x + inset), 'y="%s"' % plain(y + inset),
             'width="%s"' % plain(w - bw), 'height="%s"' % plain(h - bw)]
    if item.get("radius"):
        attrs.append('rx="%s"' % plain(item["radius"]))
    attrs.append('fill="%s"' % ("none" if item["fill"] == "transparent" else item["fill"]))
    if bw:
        attrs.append('stroke="%s"' % item["border_color"])
        attrs.append('stroke-width="%s"' % plain(bw))
    out.append("<rect %s/>" % " ".join(attrs))
    if role == "input":
        out.append(svg_text(x + 12, y, w - 24, h, item, item["placeholder"], item["placeholder_color"]))
    elif role in ("button", "badge") and item.get("copy"):
        out.append(svg_text(x, y, w, h, item, item["copy"], item["color"],
                            snap="round" if role == "button" else "floor"))
    return "".join(out)


def render_svg(nodes):
    layers = ["titlebar", "daytabs", "sessionlist", "signupcard"]
    defs = []
    for blur in sorted({shadow_parts(n["shadow"])["blur"] for n in nodes if n.get("shadow")}):
        defs.append('<filter id="soft-%d" x="-20%%" y="-20%%" width="140%%" height="160%%">'
                    '<feGaussianBlur stdDeviation="%s"/></filter>' % (blur, plain(blur / 2.0)))
    chunks = []
    for layer in layers:
        members = [n for n in nodes if n["layer"] == layer]
        head = members[0]
        body = [draw_node(head)]
        for item in members[1:]:
            body.append('<g id="%s" %s>%s</g>' % (esc(item["node"]), data_attrs(item), draw_node(item)))
        chunks.append('<g id="%s" %s>%s</g>' % (esc(layer), data_attrs(head), "".join(body)))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
        'font-family="%s">\n'
        '<title>活动日程页设计稿（自绘分层稿，默认状态：%s、未选场次）</title>\n'
        '<defs>%s</defs>\n'
        '<rect id="canvas" x="0" y="0" width="%d" height="%d" fill="%s"/>\n'
        '%s\n</svg>\n'
        % (CANVAS["width"], CANVAS["height"], CANVAS["width"], CANVAS["height"], esc(FONT_FAMILY),
           DATES[0], "".join(defs), CANVAS["width"], CANVAS["height"], CANVAS["fill"],
           "\n".join(chunks))
    )


def render_spec(nodes, sessions, days):
    opening = [s for s in sessions if s["date"] == days[0]["date"]]
    spec = {
        "about": {
            "name": "活动日程页设计稿标注",
            "scene": SCENE,
            "question_type": QUESTION_TYPE,
            "difficulty": DIFFICULTY,
            "generator": "tools/gen_assets.py",
            "seed": SEED,
            "unit": "px；设计稿 viewBox 用户单位与成品 CSS px 1:1",
            "origin": "画板左上角；成品里换算到 #artboard 的左上角",
            "note": "节点取值是默认状态（第一个日期、未选场次）下的取值；文字节点的 rect 是固定尺寸的容器盒，"
                    "不是字形包围盒；带边框的盒子边框画在盒子内侧，子节点以 padding box 定位",
        },
        "canvas": CANVAS,
        "viewport": VIEWPORT,
        "font_family": FONT_FAMILY,
        "palette": PALETTE,
        "metrics": METRICS,
        "states": STATES,
        "templates": TEMPLATES,
        "dataset": {
            "file": "sessions.csv",
            "columns": COLUMNS,
            "rows": len(sessions),
            "days": [d["date"] for d in days],
            "per_day": [d["count"] for d in days],
            "initial_day": days[0]["date"],
            "initial_sessions": [s["session_id"] for s in opening],
            "max_per_day": max(d["count"] for d in days),
        },
        "layers": ["titlebar", "daytabs", "sessionlist", "signupcard"],
        "nodes": nodes,
    }
    return json.dumps(spec, ensure_ascii=False, indent=2) + "\n"


def build_files():
    sessions = build_sessions()
    days = build_days(sessions)
    nodes = build_nodes(sessions, days)
    return {
        "02-inputs/sessions.csv": render_csv(sessions),
        "03-reference/src/sessions-data.js": render_js(sessions, days),
        "02-inputs/设计稿-日程页.svg": render_svg(nodes),
        "02-inputs/标注.json": render_spec(nodes, sessions, days),
    }


def load_text(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def save_text(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="生成或比对 02-inputs 素材与 sessions-data.js")
    parser.add_argument("--check", action="store_true", help="只比对不写盘")
    args = parser.parse_args()
    files = build_files()
    if args.check:
        bad = []
        for rel, content in files.items():
            path = ROOT / rel
            if not path.is_file():
                bad.append(rel + " 缺失")
            elif load_text(path) != content:
                bad.append(rel + " 与生成结果不一致")
        for line in bad:
            print("不一致  " + line)
        print("一致 %d/%d" % (len(files) - len(bad), len(files)))
        return 1 if bad else 0
    for rel, content in files.items():
        save_text(ROOT / rel, content)
        print("已写入  " + rel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
