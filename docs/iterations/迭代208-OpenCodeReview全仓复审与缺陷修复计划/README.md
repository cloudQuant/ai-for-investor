# 迭代208：OpenCodeReview 全仓复审与缺陷修复计划

> 编制日期：2026-12-05（Asia/Tokyo）
> 审阅基线：`dev` @ `3f69405f055de16649c98b2cf89e8e87ea047bdd`
> 状态：**COMPLETED（18 / 18 已完成，含二次深度复核新增 5 项缺陷修复，全部逐条验证并独立提交）**
> 证据口径：**E1 = 本机命令直接复现并保留输出**；**E2 = 源码与上下游调用链静态确认**。

---

## 1. 执行摘要

本轮使用本机安装的 `@alibaba-group/open-code-review@1.14.4`（`/opt/homebrew/bin/ocr`）在 **Host-Agent Delegation（主机代理委托）** 模式下，对当前仓库 `HEAD 3f69405f0` 开展全量审阅、增量复审及二次逐项复核（重点覆盖 `4bdfab992..3f69405f0` 合入的 `bt_api_workspace` / `@bt-api/workspace-ui` 工作区重构、Python 3.11+ 基线收口、365 条静态规则命中及运行期边界异常）。

### 1.1 覆盖率核算（Coverage Accounting）

- **全仓确定性预览**（`ocr scan --preview --format json`）：
  - `total_files`：**7,991**
  - `reviewed_files`：**2,676**（覆盖全部后端应用源码、Alembic 迁移、采集脚本、SDK、前端 Vue 3/TS 应用、CI/运维/诊断/迁移脚本、Docker/系统部署配置及 GitHub Actions 工作流）
  - `skipped_files`：**5,315**（其中 `unsupported_ext=3,066`、`non_runtime_docs_or_archived_template=1,037`、`default_path=896`、`binary=292`、`too_large=24`）
  - **覆盖闭合校验**：`2,676 + 5,315 == 7,991`（可审阅运行期与工程文件覆盖率 **100.0%**）
- **相对迭代 207 基线增量预览**（`ocr delegate preview --from 4bdfab992 --to HEAD --format json`）：
  - `total_files`：**428**，`reviewable_count`：**137**，`excluded_count`：**291**（`+78,106 / -5,627` 行），137 个增量可审阅文件完成 100% 逐行核对。

### 1.2 真伪核验与二次复核结论

经与迭代 206（44 项）、迭代 207（24 项）已闭环项去重，并完成两轮上下游调用链与单测核验：
- **剔除误报 8 类**（详见 [AUDIT.md §2](AUDIT.md)），严格区分受控进程间 IPC / 强引用任务池与真实风险路径；
- **确认成立问题 18 项**（首轮 `REV208-01` ～ `REV208-12` + 二次复核确认 `REV208-13` ～ `REV208-18`），已全部完成修复、回归测试与独立原子提交：

| 级别 | 数量 | 状态 | 核心修复与闭环结果 |
|---|---:|---|---|
| **P0** | **3** | **3 / 3 已闭环** | 恢复 `check_deps_sync.py` 绿灯并补齐 `bt_workspace_compat` 独立环境回退；内置 `@bt-api/workspace-ui` 包消除仓外路径断裂与 `useWorkspaceUiBridge.ts` 隐式 `any`；抽离 4 个 AI 投研面板全部硬编码中文恢复 `--strict --cjk-only` 绿灯 |
| **P1** | **8** | **8 / 8 已闭环** | 修复 `compute_rename` 替换目标字段与 200 字符上限及 AI 单元保护锁；补齐回测取消/过拟合提交/压力测试 `RequireRunBacktest`；加固 `open_unit_runtime_dir` 生产环境禁用与进程隔离；补齐 `MysqlBase`/`AkshareToMySql` SQL 标识符校验与非有限浮点数过滤；修复 SDK `BacktestAnalyzer` 数值与 JSON 边界；修复 `TradingUnitDetailDialog` 多空标签英文误显 `Flat` 与硬编码 `'zh-CN'`；修复 `update_workspace` 草稿单元 500 崩溃与 `trading_config: null` 配置擦除；移除 `fund_detail_info.py` 工作目录 `pickle.load` 并修复空表 `KeyError` |
| **P2** | **5** | **5 / 5 已闭环** | 同步 Windows 启动器 `app.ps1` 与文档至 Python 3.11+；修复 `diagnose_project.py`/`analyze_project.py`/`tests/e2e/run_tests.py` 根路径、移除 `shell=True` 并消除裸 `except:`；为 `ci.yml` 与 `e2e.yml` 补齐最小只读 `permissions:`；修复前端回测/过拟合轮询 `sleep` 未移除 `AbortSignal` 监听器泄漏；将 `paper_trading_service` 裸 `create_task` 接入 `spawn_tracked_task` 并为 `live_trading/manager.py` 跨目录探测补齐 `PermissionError` 容错 |
| **P3** | **2** | **2 / 2 已闭环** | 首轮与二次复核迭代索引、审阅报告、提交台账及门禁验收闭环 |

---

## 2. 原子提交台账（Commit Ledger）

| 编号 | Commit SHA | 提交说明 |
|---|---|---|
| 基线立项 | `b8ef6b69e` | `docs(iter208): add OpenCodeReview audit and remediation plan` |
| `REV208-01` | `fd998a68d` | `fix(workspace): restore deps sync and standalone bt_api_workspace fallback (REV208-01)` |
| `REV208-02` | `4078932c6` | `fix(frontend): vendor in-repo workspace-ui package and type i18n bridge (REV208-02)` |
| `REV208-03` | `4207b356e` | `fix(i18n): localize hardcoded CJK strings in AI research panels (REV208-03)` |
| `REV208-04` | `252bcc7eb` | `fix(workspace): fix unit rename replace target, length cap and AI guard (REV208-04)` |
| `REV208-05` | `4defcc007` | `fix(rbac): enforce RequireRunBacktest on backtest cancel, overfitting and stress test (REV208-05)` |
| `REV208-06` | `4978d73cc` | `fix(workspace): disable runtime dir open in production and isolate subprocess (REV208-06)` |
| `REV208-07` | `a79ace7c5` | `fix(data-fetch): validate SQL identifiers, reject non-finite floats and guard empty futures DF (REV208-07)` |
| `REV208-08` | `904b7803a` | `fix(sdk): guard BacktestAnalyzer symbol precedence, zero cash, blowup and NaN JSON (REV208-08)` |
| `REV208-09` | `ea372a160` | `fix(windows): align launcher and docs minimum Python version to 3.11+ (REV208-09)` |
| `REV208-10` | `c28637c85` | `fix(scripts): fix diagnose/analyze/e2e root path, remove shell=True and bare excepts (REV208-10)` |
| `REV208-11` | `cd918da98` | `ci(security): declare least-privilege read-only permissions on ci and e2e workflows (REV208-11)` |
| `REV208-12` | `42f8b448a` | `docs(iter208): mark iteration 208 remediation complete (REV208-12)` |
| `REV208-13` | `b73430d7e` | `fix(workspace-ui): fix short position label and respect active locale in time formatting (REV208-13)` |
| `REV208-14` | `3da5895e8` | `fix(workspace): guard draft-unit runtime sync and reject null trading_config on update (REV208-14)` |
| `REV208-15` | `9e1b7a04c` | `fix(frontend): remove polling sleep abort listeners on timer completion (REV208-15)` |
| `REV208-16` | `2687c4151` (`2ec0e627e`) | `fix(data-fetch): replace fund_detail_info CWD pickle with temp JSON and guard empty DF (REV208-16)` |
| `REV208-17` | `84fdbe077` | `fix(backend): track paper-order async tasks and guard live manager path probes (REV208-17)` |
| `REV208-18` | 本次收口提交 | `docs(iter208): record second-pass audit verification and REV208-13..17 fixes (REV208-18)` |

---

## 3. 文档导航

- [AUDIT.md](AUDIT.md)：覆盖率明细、8 类核验排除的误报说明、18 项确认问题的精确 `文件:行`、复现证据与修复方案。
- [TODO.md](TODO.md)：逐条修复与独立提交跟踪清单。
