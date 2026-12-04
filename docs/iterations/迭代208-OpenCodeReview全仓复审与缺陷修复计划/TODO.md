# 迭代208：逐条修复与提交 TODO 清单

> 对应方案：[README.md](README.md) | 审阅证据：[AUDIT.md](AUDIT.md)
> 进度统计：**0 / 12 已完成**（P0: 0/3 | P1: 0/5 | P2: 0/3 | P3: 0/1）
> 提交约束：**每修复一条，运行回归验证并独立提交一次 Git Commit（显式暂存目标文件，绝不混入无关改动）**。

---

## P0 — 门禁红灯与构建/独立运行阻断（3 项）

- [ ] **REV208-01**：修复 `bt_api_workspace` 破坏 `check_deps_sync.py` 及后端独立环境导入失败问题
  - 涉及文件：`src/backend/pyproject.toml`、`src/backend/app/utils/bt_workspace_compat.py`、`src/backend/app/services/auto_trading_scheduler.py`、`src/backend/app/services/trading_workspace_startup.py`、`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/reports.py`、新增回归单测
  - 验收命令：`python3 scripts/ci/check_deps_sync.py`、`pytest -p no:postgresql scripts/ci/tests/test_check_deps_sync.py` 及兼容层单测

- [ ] **REV208-02**：修复前端 `@bt-api/workspace-ui` 仓外路径依赖断裂与 `useWorkspaceUiBridge.ts` 隐式 `any`
  - 涉及文件：`src/frontend/packages/workspace-ui/**`、`src/frontend/package.json`、`src/frontend/package-lock.json`、`src/frontend/tsconfig.json`、`src/frontend/vite.config.ts`、`src/frontend/src/composables/useWorkspaceUiBridge.ts`
  - 验收命令：`cd src/frontend && npm run typecheck && npm run lint && npx vitest run src/__tests__/components/workspace src/__tests__/views/workspace`

- [ ] **REV208-03**：修复 4 个 AI 投研策略组件 84 处硬编码中文导致的 CI i18n CJK 阻断门禁失败
  - 涉及文件：`src/frontend/src/views/strategy-components/AIResearchRunHistoryPanel.vue`、`AIResearchLiveHandoffCard.vue`、`AIResearchResultPanel.vue`、`AIResearchMandatePanel.vue`、`src/frontend/src/i18n/locales/*.ts`
  - 验收命令：`python3 scripts/dev/check_i18n_coverage.py --check-parity && python3 scripts/dev/check_i18n_coverage.py --strict --cjk-only`

---

## P1 — 业务逻辑缺陷与安全/数据边界修复（5 项）

- [ ] **REV208-04**：修复工作区 `compute_rename` 替换模式字段错位、200 字符长度上限及 AI 投研受保护单元重命名绕过
  - 涉及文件：`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/units.py`、`src/backend/app/api/workspace_api.py`、新增回归单测

- [ ] **REV208-05**：补齐回测取消、过拟合分析提交与压力测试接口的 `RequireRunBacktest` RBAC 权限校验
  - 涉及文件：`src/backend/app/api/backtest_enhanced.py`、`src/backend/app/api/overfitting.py`、`src/backend/app/api/risk_analytics.py`、新增 RBAC 回归单测

- [ ] **REV208-06**：加固 `open_unit_runtime_dir` 生产环境禁用守卫、子进程会话隔离与命令缺失异常处理
  - 涉及文件：`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/units.py`、`src/backend/app/api/workspace_api.py`、新增回归单测

- [ ] **REV208-07**：补齐 `MysqlBase` 与 `AkshareToMySql` 动态 SQL 标识符校验、非有限浮点数过滤及期货合约采集空表保护
  - 涉及文件：`src/backend/app/data_fetch/core/mysql_base.py`、`src/backend/app/data_fetch/providers/akshare_to_mysql.py`、新增回归单测

- [ ] **REV208-08**：修复 SDK `BacktestAnalyzer` 标的提取运算符优先级、零本金除零、空序列越界、穿仓负值复数崩溃及 `NaN` JSON 序列化缺陷
  - 涉及文件：`src/ai_for_investor/analyzer.py`、新增回归单测

---

## P2 — 跨平台脚本一致性、异常处理与工作流最小权限（3 项）

- [ ] **REV208-09**：同步 Windows 启动脚本 `scripts/windows/app.ps1` 与说明文档至 Python 3.11+ 最低版本要求
  - 涉及文件：`scripts/windows/app.ps1`、`scripts/windows/README.md`、`scripts/ci/tests/` 新增契约测试

- [ ] **REV208-10**：修复 `diagnose_project.py` 仓库根路径层级错误与 `shell=True` 调用，并清理脚本裸 `except:`
  - 涉及文件：`scripts/diagnostics/diagnose_project.py`、`scripts/dev/analyze_project.py`、`tests/e2e/run_tests.py`、新增单测

- [ ] **REV208-11**：为 `.github/workflows/ci.yml` 与 `e2e.yml` 补齐顶层及任务级最小权限 `permissions:` 声明
  - 涉及文件：`.github/workflows/ci.yml`、`.github/workflows/e2e.yml`、`scripts/ci/tests/` 契约测试

---

## P3 — 迭代文档与索引闭环（1 项）

- [ ] **REV208-12**：更新迭代索引与迭代 208 完成状态及提交回执
  - 涉及文件：`docs/iterations/README.md`、`docs/iterations/迭代208-OpenCodeReview全仓复审与缺陷修复计划/README.md`、`docs/iterations/迭代208-OpenCodeReview全仓复审与缺陷修复计划/TODO.md`
  - 验收命令：`python3 scripts/ci/check_doc_links.py`
