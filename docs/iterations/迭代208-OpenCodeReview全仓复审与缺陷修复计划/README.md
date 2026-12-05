# 迭代208：OpenCodeReview 全仓复审与缺陷修复计划

> 编制日期：2026-12-05（Asia/Tokyo）
> 审阅基线：`dev` @ `3f69405f055de16649c98b2cf89e8e87ea047bdd`
> 状态：**COMPLETED（12 / 12 已完成，全部逐条验证并独立提交）**
> 证据口径：**E1 = 本机命令直接复现并保留输出**；**E2 = 源码与上下游调用链静态确认**。

---

## 1. 执行摘要

本轮使用本机安装的 `@alibaba-group/open-code-review@1.14.4`（`/opt/homebrew/bin/ocr`）在 **Host-Agent Delegation（主机代理委托）** 模式下，对当前仓库 `HEAD 3f69405f0` 开展全量审阅与增量复审（重点覆盖 `4bdfab992..3f69405f0` 合入的 `bt_api_workspace` / `@bt-api/workspace-ui` 工作区重构、Python 3.11+ 基线收口及迭代 207 之后的兄弟路径）。

### 1.1 覆盖率核算（Coverage Accounting）

- **全仓确定性预览**（`ocr scan --preview --format json`）：
  - `total_files`：**7,991**
  - `reviewed_files`：**2,676**（覆盖全部后端应用源码、Alembic 迁移、采集脚本、SDK、前端 Vue 3/TS 应用、CI/运维/诊断/迁移脚本、Docker/系统部署配置及 GitHub Actions 工作流）
  - `skipped_files`：**5,315**（其中 `unsupported_ext=3,066`、`non_runtime_docs_or_archived_template=1,037`、`default_path=896`、`binary=292`、`too_large=24`）
  - **覆盖闭合校验**：`2,676 + 5,315 == 7,991`（可审阅运行期与工程文件覆盖率 **100.0%**）
- **相对迭代 207 基线增量预览**（`ocr delegate preview --from 4bdfab992 --to HEAD --format json`）：
  - `total_files`：**428**，`reviewable_count`：**137**，`excluded_count`：**291**（`+78,106 / -5,627` 行），137 个增量可审阅文件完成 100% 逐行核对。

### 1.2 真伪核验结论

经与迭代 206（44 项）、迭代 207（24 项）已闭环项去重，并对静态扫描与逐行审阅产出的候选问题逐一追溯上下游调用链及现有单测：
- **剔除误报 7 类**（详见 [AUDIT.md §2](AUDIT.md)），不将已受保护或符合设计契约的代码计入计划；
- **确认成立问题 12 项**（`REV208-01` ～ `REV208-12`），已全部完成修复、回归测试与独立原子提交：

| 级别 | 数量 | 状态 | 核心修复与闭环结果 |
|---|---:|---|---|
| **P0** | **3** | **3 / 3 已闭环** | 恢复 `check_deps_sync.py` 绿灯并补齐 `bt_workspace_compat` 独立环境回退；内置 `@bt-api/workspace-ui` 包消除仓外路径断裂与 `useWorkspaceUiBridge.ts` 隐式 `any`；抽离 4 个 AI 投研面板全部硬编码中文恢复 `--strict --cjk-only` 绿灯 |
| **P1** | **5** | **5 / 5 已闭环** | 修复 `compute_rename` 替换目标字段与 200 字符上限并补齐 AI 投研单元保护锁；为回测取消/过拟合提交/压力测试补齐 `RequireRunBacktest`；加固 `open_unit_runtime_dir` 生产环境禁用与进程隔离；补齐 `MysqlBase`/`AkshareToMySql` 标识符校验、非有限浮点数过滤与期货空表保护；修复 SDK `BacktestAnalyzer` 标的优先级、除零、穿仓复利与 `NaN` JSON 序列化 |
| **P2** | **3** | **3 / 3 已闭环** | 同步 Windows 启动器 `app.ps1` 与文档至 Python 3.11+；修复 `diagnose_project.py`/`analyze_project.py`/`tests/e2e/run_tests.py` 仓库根目录计算、移除 `shell=True` 并消除裸 `except:`；为 `ci.yml` 与 `e2e.yml` 补齐最小只读 `permissions:` |
| **P3** | **1** | **1 / 1 已闭环** | 更新迭代索引、提交台账与门禁验收回执 |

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
| `REV208-12` | 本次收口提交 | `docs(iter208): mark iteration 208 remediation complete (REV208-12)` |

---

## 3. 文档导航

- [AUDIT.md](AUDIT.md)：覆盖率明细、7 类核验排除的误报说明、12 项确认问题的精确 `文件:行`、复现证据与修复方案。
- [TODO.md](TODO.md)：逐条修复与独立提交跟踪清单。
