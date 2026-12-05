# 迭代208：逐条修复与提交 TODO 清单

> 对应方案：[README.md](README.md) | 审阅证据：[AUDIT.md](AUDIT.md)
> 进度统计：**18 / 18 已完成**（P0: 3/3 | P1: 8/8 | P2: 5/5 | P3: 2/2）
> 提交约束：**每修复一条，运行回归验证并独立提交一次 Git Commit（显式暂存目标文件，绝不混入无关改动）**。

---

## P0 — 门禁红灯与构建/独立运行阻断（3 项）

- [x] **REV208-01**（Commit `fd998a68d`）：修复 `bt_api_workspace` 破坏 `check_deps_sync.py` 及后端独立环境导入失败问题
  - 涉及文件：`src/backend/pyproject.toml`、`src/backend/app/utils/bt_workspace_compat.py`、`src/backend/app/services/auto_trading_scheduler.py`、`src/backend/app/services/trading_workspace_startup.py`、`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/reports.py`、`src/backend/tests/test_iteration208_bt_workspace_compat.py`
  - 验收结果：`check_deps_sync.py` 通过；`scripts/ci/tests` 257 passed；`test_iteration208_bt_workspace_compat.py` 5 passed

- [x] **REV208-02**（Commit `4078932c6`）：修复前端 `@bt-api/workspace-ui` 仓外路径依赖断裂与 `useWorkspaceUiBridge.ts` 隐式 `any`
  - 涉及文件：`src/frontend/packages/workspace-ui/**`、`src/frontend/package.json`、`src/frontend/package-lock.json`、`src/frontend/tsconfig.json`、`src/frontend/vite.config.ts`、`src/frontend/eslint.config.js`、`src/frontend/src/composables/useWorkspaceUiBridge.ts`
  - 验收结果：`npm run typecheck` 0 errors、`npm run lint` 0 errors/warnings、23 个 workspace Vitest 套件 245/245 passed、`npm run build` 通过

- [x] **REV208-03**（Commit `4207b356e`）：修复 4 个 AI 投研策略组件硬编码中文导致的 CI i18n CJK 阻断门禁失败
  - 涉及文件：`src/frontend/src/views/strategy-components/AIResearchRunHistoryPanel.vue`、`AIResearchLiveHandoffCard.vue`、`AIResearchResultPanel.vue`、`AIResearchMandatePanel.vue`、`src/frontend/src/i18n/locales/{zh-CN,en-US,ja-JP}.ts`
  - 验收结果：`check_i18n_coverage.py --check-parity` 0 violations、`--strict --cjk-only` 0 CJK violations、`locale-completeness.test.ts` 18 passed、`StrategyPage.test.ts` 163 passed

---

## P1 — 业务逻辑缺陷与安全/数据边界修复（8 项）

- [x] **REV208-04**（Commit `252bcc7eb`）：修复工作区 `compute_rename` 替换模式字段错位、200 字符长度上限及 AI 投研受保护单元重命名绕过
  - 涉及文件：`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/units.py`、`src/backend/app/services/workspace_service.py`、`src/backend/app/api/workspace_api.py`、`src/backend/tests/test_iteration208_workspace_rename.py`
  - 验收结果：`test_iteration208_workspace_rename.py` 4 passed、`large_file_ratchet.py` passed

- [x] **REV208-05**（Commit `4defcc007`）：补齐回测取消、过拟合分析提交与压力测试接口的 `RequireRunBacktest` RBAC 权限校验
  - 涉及文件：`src/backend/app/api/backtest_enhanced.py`、`src/backend/app/api/overfitting.py`、`src/backend/app/api/risk_analytics.py`、`src/backend/tests/test_iteration208_rbac_backtest_endpoints.py`
  - 验收结果：`test_iteration208_rbac_backtest_endpoints.py` 3 passed（`GUEST` 返回 403，`USER` 返回 200）

- [x] **REV208-06**（Commit `4978d73cc`）：加固 `open_unit_runtime_dir` 生产环境禁用守卫、子进程会话隔离与命令缺失异常处理
  - 涉及文件：`src/backend/app/services/workspace/_helpers.py`、`src/backend/app/services/workspace/units.py`、`src/backend/app/api/workspace_api.py`、`src/backend/tests/test_iteration208_runtime_open_guard.py`
  - 验收结果：`test_iteration208_runtime_open_guard.py` 3 passed（生产环境 403、缺失二进制 503、标准流与新会话隔离）

- [x] **REV208-07**（Commit `a79ace7c5`）：补齐 `MysqlBase` 与 `AkshareToMySql` 动态 SQL 标识符校验、非有限浮点数过滤及期货合约采集空表保护
  - 涉及文件：`src/backend/app/data_fetch/core/mysql_base.py`、`src/backend/app/data_fetch/providers/akshare_to_mysql.py`、`src/backend/tests/test_data_fetch_common_utils.py`、`src/backend/tests/test_iteration208_mysql_akshare_guards.py`
  - 验收结果：`test_iteration208_mysql_akshare_guards.py` 4 passed

- [x] **REV208-08**（Commit `904b7803a`）：修复 SDK `BacktestAnalyzer` 标的提取运算符优先级、零本金除零、空序列越界、穿仓负值复数崩溃及 `NaN` JSON 序列化缺陷
  - 涉及文件：`src/ai_for_investor/analyzer.py`、`src/backend/tests/test_iteration208_sdk_analyzer.py`
  - 验收结果：`test_iteration208_sdk_analyzer.py` 3 passed

- [x] **REV208-13**（Commit `b73430d7e`，二次复核确认）：修复 `TradingUnitDetailDialog.vue` 多空持仓标签误绑 `tradingUnits.flat`（英文显示 `Flat`）及 4 处工作区硬编码 `'zh-CN'` 时间区域
  - 涉及文件：`src/frontend/src/components/workspace/TradingUnitDetailDialog.vue`、`TradingWorkspaceUnitsTab.vue`、`src/frontend/src/composables/useUnitTableRendering.ts`、`useWorkspaceUnitsTab.ts`、`src/frontend/src/i18n/locales/{zh-CN,en-US,ja-JP}.ts`、`src/frontend/src/__tests__/components/workspace/TradingUnitDetailDialog.test.ts`
  - 验收结果：`check_i18n_coverage.py` 0 violations（4,931 keys）、`npm run typecheck` 0 errors、`npm run lint` 0 errors、Vitest 10/10 passed

- [x] **REV208-14**（Commit `3da5895e8`，二次复核确认）：修复 `update_workspace` 遇到未绑定 `strategy_id` 草稿单元触发 500 崩溃及显式 `trading_config: null` 擦除自动交易配置漏洞
  - 涉及文件：`src/backend/app/services/workspace/lifecycle.py`、`src/backend/app/api/workspace_api.py`、`src/backend/tests/test_iteration208_workspace_lifecycle_guard.py`
  - 验收结果：`test_iteration208_workspace_lifecycle_guard.py` 2 passed、`large_file_ratchet.py` passed

- [x] **REV208-16**（Commit `2687c4151` / `2ec0e627e`，二次复核确认）：移除 `fund_detail_info.py` 工作目录不安全 `pickle.load`/`dump` 改用受控临时目录 JSON 缓存，并修复空表 `KeyError: 'FUND_CODE'` 与 `None` 返回崩溃
  - 涉及文件：`src/backend/app/data_fetch/scripts/funds/weekly/fund_detail_info.py`、`src/backend/tests/test_iteration208_fund_detail_info.py`
  - 验收结果：`test_iteration208_fund_detail_info.py` 2 passed、`large_file_ratchet.py` passed

---

## P2 — 跨平台脚本一致性、资源生命周期与工作流最小权限（5 项）

- [x] **REV208-09**（Commit `ea372a160`）：同步 Windows 启动脚本 `scripts/windows/app.ps1` 与说明文档至 Python 3.11+ 最低版本要求
  - 涉及文件：`scripts/windows/app.ps1`、`scripts/windows/README.md`、`scripts/ci/tests/test_windows_python_version_contract.py`
  - 验收结果：`test_windows_python_version_contract.py` 2 passed

- [x] **REV208-10**（Commit `c28637c85`）：修复 `diagnose_project.py` 仓库根路径层级错误与 `shell=True` 调用，并清理脚本裸 `except:`
  - 涉及文件：`scripts/diagnostics/diagnose_project.py`、`scripts/dev/analyze_project.py`、`tests/e2e/run_tests.py`、`scripts/ci/tests/test_script_hygiene_iter208.py`
  - 验收结果：`test_script_hygiene_iter208.py` 3 passed

- [x] **REV208-11**（Commit `cd918da98`）：为 `.github/workflows/ci.yml` 与 `e2e.yml` 补齐顶层及任务级最小权限 `permissions:` 声明
  - 涉及文件：`.github/workflows/ci.yml`、`.github/workflows/e2e.yml`、`scripts/ci/tests/test_workflow_permissions.py`
  - 验收结果：`test_workflow_permissions.py` 与 `test_workflow_governance_contract.py` 17 passed

- [x] **REV208-15**（Commit `9e1b7a04c`，二次复核确认）：修复 `useBacktestRuntime.ts` 与 `useOverfittingRuntime.ts` 轮询 `sleep` 定时器结束未解绑 `AbortSignal` 监听器累积泄漏
  - 涉及文件：`src/frontend/src/composables/useBacktestRuntime.ts`、`src/frontend/src/composables/useOverfittingRuntime.ts`、`src/frontend/src/__tests__/composables/runtimeAbortListenerCleanup.test.ts`
  - 验收结果：`npm run typecheck` 0 errors、`npm run lint` 0 errors、3 个运行时 Vitest 套件 62/62 passed

- [x] **REV208-17**（Commit `84fdbe077`，二次复核确认）：将 `paper_trading_service.py` 裸 `asyncio.create_task` 接入 `spawn_tracked_task` 强引用与异常日志托管，并为 `live_trading/manager.py` 跨目录探测补齐 `PermissionError`/`OSError` 容错
  - 涉及文件：`src/backend/app/services/paper_trading_service.py`、`src/backend/app/services/live_trading/manager.py`、`src/backend/tests/test_iteration208_task_and_path_guards.py`
  - 验收结果：`test_iteration208_task_and_path_guards.py` 3 passed、`large_file_ratchet.py` passed

---

## P3 — 迭代文档与索引闭环（2 项）

- [x] **REV208-12**（Commit `42f8b448a`）：首轮迭代索引与迭代 208 完成状态及提交回执登记
- [x] **REV208-18**（本次提交）：二次复核审阅结论修正、`REV208-13`..`REV208-17` 台账补充与全量离线门禁复验闭环
  - 涉及文件：`docs/iterations/README.md`、`docs/iterations/迭代208-OpenCodeReview全仓复审与缺陷修复计划/{AUDIT.md,README.md,TODO.md}`
  - 验收结果：`check_doc_links.py`、`check_deps_sync.py`、`large_file_ratchet.py`、`check-generated-artifacts.sh`、`check_frontend_icon_a11y.py`、`check_i18n_coverage.py`、CI 契约套件、后端迭代 208 全套回归测试与前端 Vitest 回归套件全绿
