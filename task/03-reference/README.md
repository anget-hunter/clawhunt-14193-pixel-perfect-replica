# 参考成品 · 潮汐原野排版周日程页

零构建、零外链的单页成品。标题条、日期标签栏、日程卡列表、报名卡四个区块按 `02-inputs/标注.json` 的取值摆位；
日期标签与日程卡由 `src/sessions-data.js`（`window.SCHEDULE_FEED`）渲染。页面不引用外部地址、位图或第三方
运行时库，文字用系统字体栈。

## 启动

- 直接双击 `03-reference/index.html`；
- 或者在 `task/` 目录下运行 `python -m http.server 4173 --directory 03-reference`，再打开
  `http://127.0.0.1:4173/`。

画板固定 1440×900，不响应式；窗口不小于 1440×900 时整页一屏显示、没有滚动条。

## 判定

在 `task/` 目录下运行：

    python 04-rubric/check.py

只有 `python3` 的环境里，把命令里的 `python` 换成 `python3`（即 `python3 04-rubric/check.py`），其余不变。

依赖 Python 3 与 Playwright（含 Chromium）：`pip install playwright`、`playwright install chromium`。缺依赖时
脚本以退出码 2 结束并打印安装命令；超过 300 秒时限时退出码 3。脚本逐条打印每条断言的 PASS/FAIL 与实测值，
页面类断言用 `file://` 与本地服务各打开一次页面。可选参数：`--viewport 1600x1000`、`--port 4173`、
`--shots <目录>`（把各状态截图存到该目录）。

## 文件

| 文件 | 内容 |
|---|---|
| `index.html` | 页面骨架：标题条、日期标签栏容器、日程列表容器、报名卡 |
| `src/sessions-data.js` | 由 `tools/gen_assets.py` 从 `02-inputs/sessions.csv` 生成的数据文件，不要手改 |
| `assets/schedule.css` | 与 `02-inputs/标注.json` 对应的样式，取值集中在 `:root` |
| `assets/schedule.js` | 渲染日期标签与日程卡、场次选择、预约面板与按钮状态 |

## 构建

没有构建步骤。素材（`02-inputs/` 三份文件与 `src/sessions-data.js`）由 `python tools/gen_assets.py` 生成；
`python tools/gen_assets.py --check` 只比对不写盘，四个文件与生成结果一致时退出码 0。

## 交互

- 点日期标签（或聚焦后按 Enter / 空格）：列表只留该日期的场次；已选场次保留，预约面板与按钮不变。
- 点日程卡：预约面板显示该场次，「提交预约」按钮变为可用；改点另一张卡，选择转移；再点同一张卡取消选择，
  按钮回到禁用态。
- 点「提交预约」：提示行显示已预约的场次编号与时间，按钮变成「已预约 · 编号」并回到禁用态，该卡编号徽标
  反色；本地演示，不提交任何数据。改选另一场后按钮恢复可用。
