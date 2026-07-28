# NOVAE 评分口径与新闻日报质量实施计划

## 1. 高倍潜力行业景气

1. 在高倍潜力路由测试中增加信号/板块降级提供器覆盖，证明当前只使用同花顺会造成行业景气缺失。
2. 抽取或复用实时雷达的 A 股信号补充提供器工厂。
3. 高倍潜力改用东财信号、东财/新浪板块路由，保留数据源降级。
4. 更新高倍潜力评分版本和刷新提示。
5. 运行评分、服务、路由相关后端测试。

相关文件：

- `novae/backend/src/novae_api/api/routes/multibagger.py`
- `novae/backend/src/novae_api/api/routes/radar.py`
- `novae/backend/src/novae_api/services/radar_enrichment.py`
- `novae/backend/tests/api/test_multibagger_api.py`
- `novae/backend/tests/services/test_multibagger_service.py`

## 2. 自选股当前机会分

1. 增加前端测试：来源详情分数存在但决策快照未完成时不得显示来源分；决策快照完成后统一显示其分数。
2. 调整自选股数据合并优先级，仅以决策快照作为列表主分和操作建议来源。
3. 将页面表头与移动端标签改为“当前机会分”；实时雷达和高倍潜力分别明确为“短线机会分”“长线潜力分”。
4. 运行 Watchlist、RankingTable 和页面测试。

相关文件：

- `novae/frontend/src/pages/Watchlist.tsx`
- `novae/frontend/src/pages/Watchlist.test.tsx`
- `novae/frontend/src/pages/Radar.tsx`
- `novae/frontend/src/pages/Multibagger.tsx`

## 3. 日报完整正文与翻译补全

1. 为 `NewsEventAnalysis.content` 增加模型与旧报告兼容测试。
2. 为 NOVAE News 提供器增加按 ID 补译能力及超时、失败测试。
3. 为新闻窗口服务增加限量补译代理。
4. 增加日报测试：未翻译窗口事件会在匹配前有界并发补译、重新加载和重建事件；失败时降级生成。
5. AI 校验阶段固定 `content` 为源事件正文，防止模型改写。
6. 分析完成后过滤 `neutral`、`unknown`；事实版保留新闻。
7. 升级日报内容哈希版本。

相关文件：

- `novae/backend/src/novae_api/models/news_report.py`
- `novae/backend/src/novae_api/providers/news/novae_news.py`
- `novae/backend/src/novae_api/services/news_window.py`
- `novae/backend/src/novae_api/services/news_ai_analysis.py`
- `novae/backend/src/novae_api/services/daily_report.py`
- 对应后端测试

## 4. 日报界面

1. 增加组件测试：正文完整显示、影响解读独立、事实版无方向信息、方向位于标签最右侧。
2. 调整 `NewsReport` 卡片 DOM 顺序与历史数据回退。
3. 更新 CSS 的正文、解读、标签布局和移动端换行。
4. 更新 Markdown 渲染器，只输出最终可见方向事件；事实版不输出方向声明。

相关文件：

- `novae/frontend/src/components/report/NewsReport.tsx`
- `novae/frontend/src/components/report/NewsReport.test.tsx`
- `novae/frontend/src/styles.css`
- `novae/backend/src/novae_api/services/news_report_renderer.py`
- `novae/backend/tests/services/test_news_report_renderer.py`

## 5. 验证与发布

1. 后端定向测试、前端定向测试和类型检查。
2. 后端完整测试、前端完整测试和生产构建。
3. 代码审查，确认无无关文件进入提交。
4. 提交稳定阶段。
5. 原子部署后端与前端，重启 `novae-api`。
6. 验证服务健康、生产高倍潜力行业景气缺失率、日报新字段和页面资源。
