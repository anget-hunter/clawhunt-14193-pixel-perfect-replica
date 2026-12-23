# 活动日程页 · 设计稿像素级复刻（Visual Coding 参考设计复刻 · 中等）

一道 Visual Coding 题：把一份自绘的活动日程页设计稿按标注取值复刻成网页。原始需求、输入素材、参考成品、
rubric 四部分都在 `task/` 下。

- 场景：设计稿像素级复刻　题型：Visual Coding 参考设计复刻　难度：中等
- 选题：活动日程页——标题条、日期标签栏、日程卡列表、报名卡四个区块；桌面 1440 宽稿面；12 场日程分 5 个日期。
- 活动、日期、场次、分享人、文案与全部取值都是虚构自拟；需求原文是自拟委托，不是真实委托脱敏。

## 目录

| 路径 | 内容 |
|---|---|
| `task/01-brief/需求原文.md` | 原始需求：取值口径与 R1–R7 |
| `task/02-inputs/设计稿-日程页.svg` | 自绘分层稿（`titlebar`、`daytabs`、`sessionlist`、`signupcard` 四个图层） |
| `task/02-inputs/标注.json` | 每个节点的 x/y/w/h、间距、字号、行高、圆角、阴影取值与交互态取值 |
| `task/02-inputs/sessions.csv` | 12 场日程：`session_id,date,time,title,speaker,room` |
| `task/03-reference/` | 参考成品：`index.html`、`src/sessions-data.js`、`assets/schedule.css`、`assets/schedule.js`、`README.md` |
| `task/04-rubric/` | `rubric.md`（视觉 3 条、功能 4 条、定量 3 条）与 `check.py` |
| `task/05-licenses/来源与授权.md` | 素材与代码的来源和授权 |
| `task/tools/gen_assets.py` | 合成 `sessions.csv`、生成 `src/sessions-data.js`、画设计稿、导出标注 |

## 运行

- 双击 `task/03-reference/index.html`；
- 或在 `task/` 目录下执行 `python -m http.server 4173 --directory 03-reference`，访问 `http://127.0.0.1:4173/`。

零构建、零外链，不装第三方运行时库；图形全部是 SVG 节点，文字用系统字体。

## 判定

在 `task/` 目录下执行：

    python 04-rubric/check.py

依赖 Python 3 与 Playwright（含 Chromium）：`pip install playwright`、`playwright install chromium`。逐条打印
`PASS|FAIL  编号  名称  实测值`，页面类断言用 `file://` 与本地服务各跑一遍；任一断言为 FAIL 时退出码 1，缺
Playwright 时退出码 2 并打印安装命令。

## 素材

在 `task/` 目录下执行 `python tools/gen_assets.py` 重新生成 `02-inputs/` 三份文件与
`03-reference/src/sessions-data.js`；加 `--check` 只比对不写盘。
