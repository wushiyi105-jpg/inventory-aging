# 页面清单（阶段 C）

| 路径 | 用途 | 截图 |
| --- | --- | --- |
| `/` | 落地页：四类证据口径、统计、最近处置单与接口入口 | `01-home.png` |
| `/workbench` | 工作台：处置单总数、优先项与锚点 | `02-workbench.png` |
| `/intake` | 录入页：粘贴案例 JSON 并生成草稿 | `03-intake.png` |
| `/reports-page` | 报告列表：全部处置单与状态 | `04-reports.png` |
| `/agent` | Agent 执行页：运行 tool-or-final 计划并显示轨迹 | `05-agent.png` |
| `/reports/{id}/page` | 详情页：仓库/SKU/处置表、工具轨迹、计划/成稿 SHA、门禁与成稿 | `05-detail.png` |
| `/settings` | BYOK 设置：base_url、模型名、Key 末四位与探活 | `06-settings.png` |
| `/about` | 边界与可靠性：工具协议、失败语义、重放与篡改判定 | `07-about.png` |

移动端（390×844）：`08-home-mobile.png`、`09-agent-mobile.png`。

静态文件：`static/app.css`、`static/workbench.js`、`static/agent.js`、`static/settings.js`。模板共 9 个（含 `base.html`）。
