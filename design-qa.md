# NOVAE 响应式外壳 Design QA

## 对照目标

- source visual truth path: `C:\Users\MaFangming\AppData\Local\Temp\codex-clipboard-d9d4f182-d6b0-4758-b4b6-9b1147c7f553.png`
- implementation URL: `http://127.0.0.1:5173/?view=potential`
- desktop implementation screenshot: `E:\AI\项目\berkshire\.superpowers\sdd\qa\novae-desktop-potential-1440x900-final.png`
- mobile implementation screenshot: `E:\AI\项目\berkshire\.superpowers\sdd\qa\novae-mobile-potential-375x812-final.png`
- desktop viewport: `1440 x 900`
- mobile viewports: `375 x 812`、`390 x 844`、`320 x 568`
- state: 深色主题、高倍潜力真实缓存数据、筛选默认状态、未打开详情抽屉

## Full-view Comparison Evidence

参考图与桌面实现已在同一次视觉输入中对照。实现保留了参考图的深青背景、荧光绿主强调色、细描边、低圆角、轻微绿色辉光和紧凑交易终端层级。以下差异属于明确的产品约束，不判为设计漂移：

- 参考图带外围展示画布；NOVAE 按用户要求使用四边无网页留白的全屏工作台。
- 参考图展示交易账户、计算器和营销内容；NOVAE 展示股票筛选与研究榜单，信息架构按业务任务重组。
- 当前榜单页不需要参考图中的人物、地图或营销插画；实现使用统一 Lucide 图标，没有用 CSS 图形或自制 SVG 冒充素材。

移动端没有独立源稿。移动实现与同一桌面参考图在同一次视觉输入中对照，以色彩、字体层级、表面处理和控件风格作为设计语言基准，不做伪精确的像素比对。

## Focused Region Comparison Evidence

- 桌面密集表格：对照 `novae-desktop-potential-1440x900.png` 与 `novae-desktop-potential-1440x900-final.png`，重点检查表头、辅助文案、筛选控件和数据行可读性。
- 移动榜单卡片：对照 `novae-mobile-potential-390x844.png` 与 `novae-mobile-potential-375x812-final.png`，重点检查筛选高度、首卡完整度、触控尺寸、底部导航和横向溢出。
- 字体：Manrope 用于数字与拉丁字符，中文回退系统字体；标题 `22px`，辅助文案移动端 `14px`，桌面表格正文 `13px`、表头 `12px`。
- 间距与布局：桌面边到边工作台；移动端三列筛选、榜单独立滚动、底部固定五入口；`320px` 下文档宽度与视口均为 `320px`。
- 颜色与 token：背景、表面、边框、警告、涨跌和荧光绿强调均使用现有设计 token，未发现低对比度主操作。
- 图片与资产：当前视图没有业务图片需求；所有可见功能图标来自 Lucide，股票分时图使用实际图表组件。
- 文案：导航、筛选、统计、风险和数据质量提示均为中文，能够脱离设计说明独立理解。

## Comparison History

### Iteration 1 - blocked

- [P1] 移动虚拟列表按 `184px` 固定排布，但真实卡片约 `210px`，连续卡片会覆盖。
- [P2] 桌面辅助文案和数据行主要为 `10-11px`，明显小于参考图的可读密度。
- [P1] 移动筛选占四行，榜单视窗小于一张卡片，首屏无法完整阅读单只股票。

Fixes made:

- 改为 `measureElement` 动态测量卡片，移除行内固定高度，并增加回归测试。
- 桌面辅助文案、筛选、表头和正文提升到 `12-13px`；移动辅助文案提升到 `14px`。
- 移动筛选改为三列、搜索独占一行；榜单页单独释放底部空间，其他页面仍保留导航安全距离。

Post-fix evidence:

- `375 x 812` 下首张卡片完整可见，下一张卡片露出提示可继续滚动。
- `320 x 568` 下 `documentElement.scrollWidth === 320`，五个底部入口文字均未溢出。
- 移动自选按钮与顶部按钮均为 `44 x 44px`。
- 动态测量后相邻卡片边界连续，无覆盖；首卡实测约 `215px`。

### Iteration 2 - passed

未发现仍需修复的 P0、P1 或 P2 问题。

## Interaction And Runtime Checks

- 工作区导航从高倍潜力进入自选股后，浏览器返回恢复 `?view=potential` 和正确标题。
- 榜单内“关注巨人网络”可切换为“取消关注”，不会误开详情；复测后已恢复原状态。
- 设置弹窗可以打开并关闭。
- 桌面 `1440 x 900`、移动 `390 x 844`、`375 x 812`、窄屏 `320 x 568` 无页面级横向溢出。
- 浏览器交互复核期间未捕获 `console` 或 `pageerror` 事件。
- 前端全量测试 `45/45` 通过；生产构建通过。构建仅保留已有 Kline 图表 chunk 大小提示，不影响本次视觉与交互验收。

## Findings

无可执行的 P0、P1、P2 finding。

## Follow-up Polish

- [P3] 后续重构全球观察台时，可把关键趋势图和产业链指数作为主视觉区域，进一步接近参考图的图表层次；不属于当前响应式外壳范围。

final result: passed
