# 迭代208：OpenCodeReview 详细审阅报告（AUDIT）

> 审阅工具：`/opt/homebrew/bin/ocr`（`open-code-review v1.14.4`）Host-Agent Delegation 模式
> 审阅基线：`dev` @ `3f69405f055de16649c98b2cf89e8e87ea047bdd`

---

## 1. 全仓文件覆盖核算

| 指标 | 数值 | 说明 |
|---|---:|---|
| `total_files` | 7,991 | `ocr scan --preview --format json` 全仓盘点总数 |
| `reviewed_files` | 2,676 | 后端 `src/backend/{app,alembic,scripts}`、SDK `src/ai_for_investor`、前端 `src/frontend`、工程脚本 `scripts/`、容器与工作流 `docker/` `deploy/` `.github/`、配置 `config/` 及实盘脚本 |
| `skipped_files` | 5,315 | `unsupported_ext` (3,066)、`non_runtime_docs_or_archived_template` (1,037)、`default_path` (896)、`binary` (292)、`too_large` (24) |
| `coverage_rate` | 100.0% | `reviewed_files + skipped_files == 7,991` |

---

## 2. 核验排除的误报清单（Pruned False Positives）

遵循 OpenCodeReview “宁缺毋滥、精确优先”原则，经首轮初筛与二次全量复核（逐条重检排除项、静态扫描 365 条规则命中及运行期异常），以下候选项经阅读上下游源码与测试后确认**不构成缺陷**，予以剔除（首轮曾列入本节的 `TradingUnitDetailDialog.vue` 空头标签及 `update_workspace` 邻近更新路径在二次复核中检出真实缺陷，已转入 §3 `REV208-13` 与 `REV208-14` 修复）：

1. **`WorkspaceDataSourceDialog.vue` 提交 `{ settings: { data_source } }` 覆盖同级 `settings` 子键**：核查 `src/backend/app/services/workspace/lifecycle.py:131-147` 确认后端对 `settings` 与 `data_source` 子字典执行深合并，不会丢失 `parallel_config` 或 `ai_research` 状态（注：同函数内的草稿单元 `sync_workspace_unit_runtime` 500 崩溃与显式 `trading_config: null` 擦除问题已独立确认为 `REV208-14` 修复）。
2. **前端 4 处 `v-html` 模板绑定（`ChatMessageBubble.vue`、`AssetAnalysisPage.vue`、`StockAnalysisPage.vue`、`StrategyDetailDialog.vue`）**：核查 `src/frontend/src/utils/markdown-sanitizer.ts` 确认全部输出均经 `DOMPurify` 严格标签、属性与协议白名单净化。
3. **GitHub Actions 使用 `actions/setup-python@v7` / `actions/checkout@v7` 主版本标签**：核对 `ocr-delegate-rules.txt` 及 `scripts/ci/tests`（262 项通过），官方一等 `actions/*` 允许使用主版本标签。
4. **`ci.yml` / `pr-check.yml` 读取 `${{ github.event.pull_request.body }}`**：核查确认均位于 `env:` 环境变量映射而非直接拼入 `run:` Shell 脚本，符合防脚本注入最佳实践。
5. **`/health`、`/templates*`、`/market-data/capabilities`、`/service-gateway/*` 未在函数签名显式声明 `current_user`**：核查 `src/backend/app/api/strategy/base.py:500-605` 与 `app/services/strategy/{core,templates}.py` 确认公开目录接口通过目录清单与路径穿越校验只读受限，而 `/service-gateway/*` 与 `/service-strategy-processes/*` 已通过 `Depends(require_persisted_owner_scope)` 强制鉴权与租户绑定。
6. **`MysqlBase.save_data` 返回前未调用 `disconnect_db()`**：核查采集批处理调用链确认多标的循环共享同一连接并在生命周期末尾统一释放，属有意连接复用。
7. **`akshare/script_worker.py:152` 与 `script_worker_runtime.py:280` 的 `pickle.load`**：核查确认系 `script_worker_runtime` 父进程与自身拉起的受控子进程 `python -m app.services.akshare.script_worker` 之间通过临时进程间回执文件通信，非外部不可信输入（区别于 `fund_detail_info.py` 在工作目录读写 `lost_codes.pkl` 的真实缺陷 `REV208-16`）。
8. **`monitoring_service.py:404`、`paper_runtime_scheduler.py:42`、`audit_service.py:44`、`ai_observability/logger.py:70`、`openbb_runner.py` 的 `asyncio.create_task`**：核查确认任务句柄均保存在实例强引用集合/字典（`self._monitoring_tasks`、`self._tasks`、`self._worker_task`）或由 `asyncio.gather` 统一回收（区别于 `paper_trading_service.py:1011` 丢弃返回句柄的真实缺陷 `REV208-17`）。

---

## 3. 确认成立的问题与优化项（Confirmed Findings）

### REV208-01（P0 / High）— `bt_api_workspace` 破坏依赖同步门禁且导致独立环境导入崩溃
- **规则分类**：构建与供应链一致性 / 模块边界容错
- **位置**：
  - `src/backend/pyproject.toml:14`
  - `src/backend/app/services/auto_trading_scheduler.py:28`
  - `src/backend/app/services/trading_workspace_startup.py:12`
  - `src/backend/app/services/workspace/_helpers.py:21-26`
  - `src/backend/app/services/workspace/reports.py:19`
- **证据等级**：E1（直接复现）
- **根因与复现**：提交 `7fbcfd5f2` 在 `src/backend/pyproject.toml` 新增 `"bt_api_workspace>=0.1.0"`，但该包与 `bt_api_base` / `bt_api_risk` / `bt_api_execution` 一样属于未发布到公共 PyPI 的内部工作区包，未写入 `config/requirements-prod.lock` 与 `src/backend/requirements.txt`。运行 `python3 scripts/ci/check_deps_sync.py` 立即报错退出码 `1`（`bt_api_workspace: missing from canonical production lock`），`pytest scripts/ci/tests/test_check_deps_sync.py` 同步失败；同时上述 4 个后端服务模块在顶层无条件导入 `bt_api_workspace`，在独立仓库检出、Docker 构建或未预装兄弟仓的环境中导入即抛出 `ModuleNotFoundError`。
- **修复方案**：对齐仓库内其他 `bt_api_*` 包治理方式，从 `src/backend/pyproject.toml` 核心公开依赖列表移除未发布的 `bt_api_workspace>=0.1.0`，新增 `src/backend/app/utils/bt_workspace_compat.py` 优先代理已安装的 `bt_api_workspace`，缺失时回退至契约完全等价的内置纯 Python 实现，恢复 `check_deps_sync.py` 与独立运行能力。

### REV208-02（P0 / High）— 前端 `@bt-api/workspace-ui` 仓外路径依赖导致类型检查、单测与独立构建断裂，且 `useWorkspaceUiBridge.ts` 存在隐式 `any`
- **规则分类**：前端构建可复现性 / TypeScript 严格类型安全
- **位置**：
  - `src/frontend/package.json:24`
  - `src/frontend/package-lock.json`
  - `src/frontend/tsconfig.json`
  - `src/frontend/vite.config.ts`
  - `src/frontend/src/composables/useWorkspaceUiBridge.ts:100`
- **证据等级**：E1（直接复现）
- **根因与复现**：`src/frontend/package.json` 将 `@bt-api/workspace-ui` 声明为仓外相对路径 `file:../../../bt_api_workspace/frontend`。在独立检出、容器构建（`docker/frontend.dev.Dockerfile`）、CI `npm ci` 及沙箱环境中，该路径不可达，导致 `npm run typecheck` 报 34 处 `TS2307`/`TS7006` 错误（其中 `useWorkspaceUiBridge.ts:100` 的 `t: (key, params) =>` 未显式标注参数类型触发 `TS7006`），且 13 个工作区相关 Vitest 测试套件全部加载失败。
- **修复方案**：在 `src/frontend/packages/workspace-ui` 提供完整契约兼容的仓内 `@bt-api/workspace-ui` 实现（覆盖 `/core`、`/trading`、`/research` 与 `/styles/*`），同步更新 `package.json`、`package-lock.json`、`tsconfig.json` `paths` 与 `vite.config.ts` 别名，并补齐 `useWorkspaceUiBridge.ts:100` 显式类型签名，确保 `npm run typecheck`、`npm run lint` 与全部工作区 Vitest 测试全绿。

### REV208-03（P0 / High）— 4 个 AI 策略投研前端组件遗留 84 处硬编码中文，导致 CI 阻断级 i18n CJK 门禁红灯
- **规则分类**：前端国际化门禁合规
- **位置**：
  - `src/frontend/src/views/strategy-components/AIResearchRunHistoryPanel.vue`（33 处）
  - `src/frontend/src/views/strategy-components/AIResearchLiveHandoffCard.vue`（21 处）
  - `src/frontend/src/views/strategy-components/AIResearchResultPanel.vue`（21 处）
  - `src/frontend/src/views/strategy-components/AIResearchMandatePanel.vue`（9 处）
  - `src/frontend/src/i18n/locales/*.ts`
- **证据等级**：E1（直接复现）
- **根因与复现**：`.github/workflows/ci.yml:1340` 将 `python scripts/dev/check_i18n_coverage.py --strict --cjk-only` 设为阻断门禁，当前本机执行返回退出码 `1`（`summary: 84 CJK violations`）。
- **修复方案**：将 4 个组件中的全部硬编码中文提取至 `src/frontend/src/i18n/locales/` 语言包（保持多语种 key 完全对齐），使 `--check-parity` 与 `--strict --cjk-only` 均返回 `0`。

### REV208-04（P1 / High）— 工作区单元重命名在 `replace` 模式下误覆写策略名、超长未按列宽裁剪，且绕过 AI 投研服务端签名锁
- **规则分类**：业务逻辑正确性 / 安全与状态完整性边界
- **位置**：
  - `src/backend/app/services/workspace/_helpers.py:396-418`
  - `src/backend/app/services/workspace/units.py:1223-1255`
  - `src/backend/app/api/workspace_api.py:451-469`
- **证据等级**：E2 + E1
- **根因与触发路径**：
  1. `compute_rename` 在 `mode == "replace"` 时固定传入 `current=str(unit.group_name or "")`。当用户通过 `rename_unit` 按查找替换重命名单元策略名（`unit.strategy_name`）时，代码实际拿 `unit.group_name` 做替换并覆盖 `unit.strategy_name`。
  2. `compute_rename` 设置 `max_len=256`，大于 ORM `StrategyUnit.group_name` 与 `StrategyUnit.strategy_name` 的 `String(200)` 定义（`app/models/workspace.py:121,123`），超过 200 字符在 MySQL/PostgreSQL 下触发截断或 `DataError`。
  3. `update_unit`、`delete_unit`、`bulk_delete_units` 均通过 `is_server_owned_ai_research_unit(unit)` 拦截对受保护 AI 投研单元的篡改，但 `rename_unit` 与 `rename_group` 遗漏该校验；而 `ai_research_provenance.py:536` 的实盘交接锚点将 `strategy_name` 纳入 HMAC 签名，允许公开重命名会直接破坏已签封实盘交接单元的验签完整性，且路由层未捕获映射 `AIStrategyResearchUnitMutationError` 为 `422`。
- **修复方案**：为 `compute_rename` 增加目标当前文本参数并将 `max_len` 收紧为 `200`；在 `rename_unit` 与 `rename_group` 中补齐 `is_server_owned_ai_research_unit` 守卫并在 `workspace_api.py` 映射 `422` 错误码。

### REV208-05（P1 / High）— 回测取消、过拟合检测提交与压力测试接口遗漏 `RequireRunBacktest` 权限控制
- **规则分类**：RBAC 访问控制完整性
- **位置**：
  - `src/backend/app/api/backtest_enhanced.py:328`（`cancel_backtest`）
  - `src/backend/app/api/overfitting.py:77`（`create_overfitting_task`）
  - `src/backend/app/api/risk_analytics.py:132`（`run_stress_test`）
- **证据等级**：E2 + E1
- **根因与触发路径**：迭代 207（`REV207-02`）为 `POST /backtests/run` 与 `POST /backtests/{task_id}/robustness` 接入了 `RequireRunBacktest`，阻止只读 `Role.GUEST`（仅拥 `READ_STRATEGY`、`READ_BACKTEST`）提交任务；但同属回测写/计算操作的 `cancel_backtest`、`create_overfitting_task`、`run_stress_test` 仍仅使用 `Depends(get_current_user)`，使 `GUEST` 角色仍可越权发起计算或取消任务（而 `USER`/`PREMIUM`/`ADMIN` 均具备 `RUN_BACKTEST`）。
- **修复方案**：统一将上述 3 个写接口切换为 `RequireRunBacktest`，并补充 `GUEST` 拒绝（`403`）与普通 `USER` 放行的双向回归测试。

### REV208-06（P1 / High）— `open_unit_runtime_dir` 在生产环境未禁用宿主桌面进程拉起，且命令缺失时抛未捕获 500 与子进程句柄泄漏
- **规则分类**：安全信任边界 / 进程资源卫生
- **位置**：
  - `src/backend/app/services/workspace/_helpers.py:325-334`
  - `src/backend/app/services/workspace/units.py:1073-1088`
  - `src/backend/app/api/workspace_api.py:386-395`
- **证据等级**：E2 + E1
- **根因与触发路径**：`POST /{workspace_id}/units/{unit_id}/runtime/open` 直接在服务端执行 `subprocess.Popen(["open"/"explorer"/"xdg-open", str(path)])`。在 `APP_ENV=production` 或远端容器部署下，一方面不应允许远程 HTTP 调用在宿主机拉起文件管理器，另一方面精简容器缺少 `xdg-open` 时直接抛出未捕获 `FileNotFoundError` 导致 `500 Internal Server Error`。
- **修复方案**：在 `APP_ENV == "production"` 时默认拒绝该操作（返回明确业务错误码 `403`）；在 `open_path_in_file_manager` 中使用 `DEVNULL` 标准流、`start_new_session=True` 隔离进程组并捕获 `OSError` 转换为可控异常，在路由层返回明确状态码而非未处理 500。

### REV208-07（P1 / Medium）— `MysqlBase` 与 `AkshareToMySql` 部分查询/写入路径缺少 SQL 标识符校验及非有限浮点数过滤
- **规则分类**：SQL 安全卫生 / 数值边界与性能
- **位置**：
  - `src/backend/app/data_fetch/core/mysql_base.py:701-761, 783-805`
  - `src/backend/app/data_fetch/providers/akshare_to_mysql.py:160-170, 299-366`
- **证据等级**：E2 + E1
- **根因与触发路径**：
  1. `MysqlBase.get_data_by_columns` 与子类重复实现的 `AkshareToMySql.get_data_by_columns` 直接拼接 `SELECT {columns} FROM {table_name}`，未像同文件 `delete_data`/`get_latest_date` 那样调用 `_validate_sql_identifier` 并加反引号；`insert_data` 与 `save_to_mysql`（`SHOW COLUMNS FROM`）同样遗漏 `_validate_sql_identifier`。
  2. `parse_numeric` 将字符串 `"nan"`、`"inf"`、`"-inf"` 解析为非有限 `float`，入库 MySQL 数值列时会报错，应统一过滤 `not math.isfinite` 返回 `None`。
  3. `AkshareToMySql.get_current_futures_contract_list` 未处理空返回或缺失 `"symbol"` 列，且在循环内重复执行 `pd.concat` 产生 $O(N^2)$ 拷贝开销。
- **修复方案**：统一补齐 `_validate_sql_identifier` 与反引号转义，复用基类 `get_data_by_columns`/`parse_numeric` 消除重复代码，过滤非有限浮点数，并将 `get_current_futures_contract_list` 改为列表收集后单次合并且增加空表保护。

### REV208-08（P1 / Medium）— SDK `BacktestAnalyzer` 存在运算符优先级错误、零初始资金除零、空行情越界、负权益转复数崩溃与 `NaN` 序列化缺陷
- **规则分类**：正确性与数值边界
- **位置**：`src/ai_for_investor/analyzer.py:162-275`
- **证据等级**：E1
- **根因与触发路径**：
  1. 第 218 行 `getattr(data, '_name', '') or getattr(data._dataname, 'name', 'Unknown') if hasattr(data, '_dataname') else 'Unknown'` 因条件表达式优先级低于 `or`，当 `data` 仅有 `_name` 而无 `_dataname` 属性时恒返回 `'Unknown'`。
  2. `initial_cash <= 0` 时第 166/178 行触发 `ZeroDivisionError`。
  3. `data.datetime.array` 为空时第 169/269 行触发 `IndexError`。
  4. 杠杆/期货穿仓导致 `final_value < 0` 且回测天数非整年时，`(final_value / initial_cash) ** (1 / years)` 产生 `complex` 复数，第 225 行 `round(annual_return, 2)` 直接抛出 `TypeError`。
  5. `sharpe_ratio` / `max_drawdown` 为 `float('nan')` 时 `bool(float('nan'))` 为 `True`，导致 `to_json()` 输出非法 `NaN`。
- **修复方案**：修正 `symbol` 提取括号与回退顺序，增加 `initial_cash <= 0`、空时间序列与穿仓负值保护，统一清洗非有限浮点数并在 `to_json()` 中确保标准 JSON 兼容。

### REV208-09（P2 / Medium）— Windows 启动器 `scripts/windows/app.ps1` 及说明文档仍允许选择 Python 3.10，与仓库 Python 3.11+ 基线冲突
- **规则分类**：跨平台配置一致性
- **位置**：`scripts/windows/app.ps1:77,85,117,123`、`scripts/windows/README.md:10,68`
- **证据等级**：E2 + E1
- **根因与触发路径**：提交 `6d24835db` 已将后端 `requires-python` 提升至 `>=3.11`，但 `app.ps1` 仍把 `'3.10'` 排在 `'3.13'`/`'3.14'` 之前并接受 `$minor -ge 10`，在装有 Python 3.10 的机器上会选中不兼容解释器导致安装或启动失败。
- **修复方案**：同步更新 `app.ps1` 版本白名单与最低次版本号校验至 `3.11+`，更新 `scripts/windows/README.md` 并在 `scripts/ci/tests/` 增加回归断言。

### REV208-10（P2 / Medium）— 诊断与辅助脚本存在根目录层级计算错误、`shell=True` 子进程调用及裸 `except:` 吞没中断信号
- **规则分类**：错误处理规范 / 脚本安全与可用性
- **位置**：
  - `scripts/diagnostics/diagnose_project.py:11,21`
  - `scripts/dev/analyze_project.py:16,53,74,96,117`
  - `tests/e2e/run_tests.py:36,45`
- **证据等级**：E1
- **根因与触发路径**：`diagnose_project.py` 位于二级子目录 `scripts/diagnostics/`，`Path(__file__).parent.parent` 指向 `scripts/` 而非仓库根目录（`parents[2]`），导致全部后端/前端/文档检查路径失效，且 `run_command` 使用 `shell=True`；`analyze_project.py` 与 `tests/e2e/run_tests.py` 共 7 处使用裸 `except:`，违反 OpenCodeReview Python 异常规则并吞没 `KeyboardInterrupt`/`SystemExit`。
- **修复方案**：修正 `diagnose_project.py` 的 `PROJECT_ROOT = Path(__file__).resolve().parents[2]` 并将命令改为参数列表调用（无 `shell=True`）；将 7 处裸 `except:` 精确收敛为具体异常类型。

### REV208-11（P2 / Low）— `.github/workflows/ci.yml` 与 `e2e.yml` 缺少顶层最小权限 `permissions:` 声明
- **规则分类**：CI/CD 供应链最小权限安全
- **位置**：`.github/workflows/ci.yml`、`.github/workflows/e2e.yml`
- **证据等级**：E2
- **根因与触发路径**：仓库其余 5 个工作流均已声明顶层 `permissions:`，唯独 `ci.yml` 与 `e2e.yml` 未声明顶层最小权限。其中 `ci.yml` 的 `frontend-build` 与 `ci-summary` 需读取 Actions 运行与产物元数据（`actions: read`），其余全部任务仅需 `contents: read`。
- **修复方案**：为 `ci.yml` 与 `e2e.yml` 补充顶层 `permissions: contents: read`，并为 `ci.yml` 中调用 GitHub Actions REST API 的 `frontend-build` 与 `ci-summary` 显式声明 `contents: read` + `actions: read`。

### REV208-12（P3 / Low）— 首轮迭代索引登记与迭代 208 闭环状态同步
- **规则分类**：文档治理
- **位置**：`docs/iterations/README.md`、`docs/iterations/迭代208-OpenCodeReview全仓复审与缺陷修复计划/{README.md,TODO.md}`
- **修复方案**：同步登记首轮 `REV208-01`..`REV208-11` 对应的 Git Commit SHA 与实测验收结果。

### REV208-13（P1 / Medium，二次复核确认）— `TradingUnitDetailDialog.vue` 多空持仓标签误绑 `tradingUnits.flat`（英文显示 `Flat`）且 4 个工作区模块硬编码 `'zh-CN'` 时间区域
- **规则分类**：前端国际化语义正确性
- **位置**：
  - `src/frontend/src/components/workspace/TradingUnitDetailDialog.vue:67,77,114`
  - `src/frontend/src/composables/useUnitTableRendering.ts:39`
  - `src/frontend/src/components/workspace/TradingWorkspaceUnitsTab.vue:280`
  - `src/frontend/src/composables/useWorkspaceUnitsTab.ts:103`
  - `src/frontend/src/i18n/locales/{zh-CN,en-US,ja-JP}.ts`
- **证据等级**：E1（二次复核推翻首轮误判并单测复现）
- **根因与触发路径**：`TradingUnitDetailDialog.vue` 展示 `long_position / short_position` 多空持仓数量时复用了 `t('tradingUnits.flat')`。虽然 `zh-CN.ts` 中 `flat` 为 `'空仓'`，但在 `en-US.ts` 中 `flat` 为 `'Flat'`、`ja-JP.ts` 中为 `'フラット'`，导致英文/日文界面把多空仓位渲染为语义错误的 `Long / Flat: 2 / 5` 而非 `Long / Short: 2 / 5`；同时上述 4 个工作区组件/composable 在格式化时间戳时硬编码 `toLocaleString('zh-CN')`，切换语言后仍强制中文日期格式。
- **修复方案**：在 `zh-CN`/`en-US`/`ja-JP` 语言包新增 `tradingUnits.shortPosition`（`空头` / `Short` / `ショート`），修正 `TradingUnitDetailDialog.vue` 空头标签绑定，并将 4 处时间戳格式化改为读取当前激活 `locale.value`，新增 `TradingUnitDetailDialog.test.ts` 验证多语种渲染。

### REV208-14（P1 / High，二次复核确认）— `update_workspace` 遇到未绑定 `strategy_id` 的草稿单元直接抛出 500 崩溃，且显式传入 `trading_config: null` 会擦除自动交易配置
- **规则分类**：业务逻辑健壮性 / 请求载荷空值防护
- **位置**：
  - `src/backend/app/services/workspace/lifecycle.py:131-171`
  - `src/backend/app/api/workspace_api.py:109-125`
- **证据等级**：E1（直接复现）
- **根因与触发路径**：
  1. `lifecycle.update_workspace` 在 `await session.commit()` 提交工作区元数据更新后，遍历 `ws.strategy_units` 无条件调用 `sync_workspace_unit_runtime(unit, ...)`；一旦工作区内存在尚未选择策略模板的草稿单元（`unit.strategy_id is None`）或历史损坏模板，`sync_workspace_unit_runtime` 立即抛出 `ValueError("Strategy unit is missing strategy_id")` 导致整个 `PATCH /workspaces/{id}` 请求返回 `500 Internal Server Error`（且此时 DB 已提交但响应失败）。
  2. `workspace_api.update_workspace` 已拦截显式 `{"settings": null}` 返回 `422 WORKSPACE_SETTINGS_NULL_FORBIDDEN`，却遗漏对显式 `{"trading_config": null}` 的同等校验，并在 `lifecycle.py:149` 执行 `ws.trading_config = data.trading_config`，导致传入 `null` 会直接把既有 `auto_trading` 配置覆写为 `None`。
- **修复方案**：在 `workspace_api.py` 拒绝显式 `{"trading_config": null}`（返回 `422 WORKSPACE_TRADING_CONFIG_NULL_FORBIDDEN`）并在 `lifecycle.py` 增加 `data.trading_config is not None` 保护；同步运行目录时跳过无 `strategy_id` 的草稿单元并捕获单个单元同步异常记录告警日志，避免阻断工作区元数据更新。

### REV208-15（P2 / Medium，二次复核确认）— `useBacktestRuntime.ts` 与 `useOverfittingRuntime.ts` 轮询 `sleep` 定时器自然结束时未解绑 `AbortSignal` 监听器
- **规则分类**：前端事件监听器生命周期与内存卫生
- **位置**：
  - `src/frontend/src/composables/useBacktestRuntime.ts:52-66`
  - `src/frontend/src/composables/useOverfittingRuntime.ts:34-49`
- **证据等级**：E1（Vitest spy 计数直接复现）
- **根因与触发路径**：两个运行时的轮询循环共享同一个 `pollAbortController.signal`（最多轮询 60～90 次）。`sleep(ms, signal)` 在每次等待时调用 `signal.addEventListener('abort', onAbort, { once: true })`，但当 `setTimeout` 正常到期 `resolve()` 时未调用 `signal.removeEventListener('abort', onAbort)`，导致每次轮询都在同一个长生命周期 `AbortSignal` 上残留闭包监听器（包含已完成的 Promise `reject` 与 `timer` 引用），直至整个任务结束或取消。
- **修复方案**：在 `setTimeout` 回调内 `resolve()` 前显式执行 `signal?.removeEventListener('abort', onAbort)`，并补充 `runtimeAbortListenerCleanup.test.ts` 验证 `addEventListener` 与 `removeEventListener` 次数严格 1:1 对称。

### REV208-16（P1 / High，二次复核确认）— `fund_detail_info.py` 使用不安全 `pickle.load` 读写当前工作目录，且首跑空表必触发 `KeyError: 'FUND_CODE'` 与 `None` 解引用崩溃
- **规则分类**：反序列化安全（CWE-502）/ 空数据边界防护
- **位置**：`src/backend/app/data_fetch/scripts/funds/weekly/fund_detail_info.py:2,71-86,106-112,173-188`
- **证据等级**：E1（直接复现）
- **根因与触发路径**：
  1. 脚本从当前工作目录读取 `"lost_codes.pkl"` 并调用 `pickle.load`（违反安全反序列化规范），且在 `try` 与 `finally` 中两次向当前工作目录写入 `"lost_codes.pkl"`，污染仓库根目录或在只读容器工作目录下触发 `OSError`。
  2. 当首次建表 `FUND_DETAIL_INFO_XQ`（0 行）或 `FUND_BASIC_INFO_EM` 为空导致 `get_data_by_columns` 返回无列空 `DataFrame()` 时，第 82 行 `all_codes["FUND_CODE"]` / `exists_codes["FUND_CODE"]` 直接抛出 `KeyError: 'FUND_CODE'`。
  3. 第 106 行 `self.fetch_ak_data(...)` 在上游异常时返回 `None`，第 108 行 `if df.empty` 直接抛出 `AttributeError`。
- **修复方案**：移除 `pickle`，改用受控临时目录下的 UTF-8 JSON 缓存文件（支持 `lost_codes_path` 注入与 `OSError`/`JSONDecodeError` 容错，集合去重）；为 `all_codes` / `exists_codes` 补齐空表与 `"FUND_CODE" in columns` 守卫，并为 `df` 增加 `df is None` 判空保护。

### REV208-17（P2 / Medium，二次复核确认）— `paper_trading_service.py` 裸 `asyncio.create_task` 未保留强引用，且 `live_trading/manager.py` 跨目录探测在受限父目录下触发导入期 `PermissionError`
- **规则分类**：异步任务生命周期（RUF006）/ 文件系统权限容错
- **位置**：
  - `src/backend/app/services/paper_trading_service.py:1011`
  - `src/backend/app/services/live_trading/manager.py:97-117, 1771-1784`
- **证据等级**：E1（直接复现）
- **根因与触发路径**：
  1. `PaperTradingService.submit_order` 在非 `SQLRepository` 分支调用裸 `asyncio.create_task(self._process_order(...))` 未保存返回 `Task` 引用，存在事件循环弱引用被 GC 提前回收及未捕获异常静默丢失风险（仓库已有 `app.utils.async_tasks.spawn_tracked_task` 标准工具）。
  2. `live_trading/manager.py` 顶层导入时执行 `(_PROJECT_ROOT.parent / "backtrader").is_dir()` 及 `_service_strategy_sdk_import_roots` 探测 `_PROJECT_ROOT.parent.parent / "bt_api_py"`；在 Python 3.12 下 `Path.is_dir()` / `Path.is_file()` 不再吞没 `PermissionError`，当容器或沙箱环境中仓库父目录权限受限时，导入 `app.services.live_trading.manager` 直接崩溃。
- **修复方案**：将 `paper_trading_service.py` 的后台任务切换为 `spawn_tracked_task(..., name=f"paper-order:{order.id}", task_logger=logger)`；在 `live_trading/manager.py` 引入 `_safe_is_dir` / `_safe_is_file` 捕获 `OSError` 安全回退，并补充单测覆盖。

### REV208-18（P3 / Low）— 二次复核审阅结论、提交台账与门禁验收同步收口
- **规则分类**：文档治理
- **位置**：`docs/iterations/README.md`、`docs/iterations/迭代208-OpenCodeReview全仓复审与缺陷修复计划/{AUDIT.md,README.md,TODO.md}`
- **修复方案**：同步更新二次复核修正后的误报边界说明与 `REV208-13`..`REV208-18` 完整修复记录及 Commit SHA 台账，确保全量离线门禁与回归套件 100% 通过。
