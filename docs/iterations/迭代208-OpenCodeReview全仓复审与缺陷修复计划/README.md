# 迭代208：OpenCodeReview 全仓复审与缺陷修复计划

> 编制日期：2026-12-05（Asia/Tokyo）
> 审阅基线：`dev` @ `3f69405f055de16649c98b2cf89e8e87ea047bdd`
> 状态：**PLANNED（0 / 12，准备逐项修复并逐条独立提交）**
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
- **确认成立问题 12 项**（`REV208-01` ～ `REV208-12`），按优先级分布如下：

| 级别 | 数量 | 核心风险与改进内容 |
|---|---:|---|
| **P0** | **3** | 阻断 CI/构建/独立检出：`bt_api_workspace` 导致 `check_deps_sync.py` 红灯且独立环境导入必崩；前端 `@bt-api/workspace-ui` 指向仓外相对路径导致 `vue-tsc`/13 个 Vitest 套件/`npm ci` 失败及 `useWorkspaceUiBridge.ts` 隐式 `any`；4 个 AI 投研面板遗留 84 处硬编码中文导致 `check_i18n_coverage.py --strict --cjk-only` 阻断门禁红灯 |
| **P1** | **5** | 业务正确性与安全边界：`compute_rename` 替换模式误读 `group_name` 覆盖 `strategy_name`、超长未裁剪且 `rename_unit`/`rename_group` 绕过 AI 研究服务端签名锁；回测取消/过拟合提交/压力测试遗漏 `RequireRunBacktest` 允许只读 `GUEST` 越权触发；`open_unit_runtime_dir` 在生产/无头环境无守卫拉起宿主进程且缺异常兜底；`MysqlBase`/`AkshareToMySql` 动态列名表名缺标识符校验与非有限浮点数漏网；SDK `BacktestAnalyzer` 运算符优先级导致标的恒变 `Unknown` 及负权益复利转复数必崩 |
| **P2** | **3** | 工程一致性与安全加固：Windows 启动器 `scripts/windows/app.ps1` 仍优先候选 Python 3.10 与后端 `>=3.11` 冲突；`diagnose_project.py` 根目录层级算错（指向 `scripts/`）、使用 `shell=True` 且多处工程脚本存在裸 `except:`；`ci.yml` 与 `e2e.yml` 缺少顶层最小权限 `permissions:` 声明 |
| **P3** | **1** | 文档与迭代治理：更新 `docs/iterations/README.md` 索引及迭代 208 验收闭环回执 |

---

## 2. 逐条修复与提交规范

遵循用户明确的迭代执行约束：
1. **先立项后修复**：先落盘并提交本迭代计划（`README.md`、`AUDIT.md`、`TODO.md` 及迭代索引入口）。
2. **一条一修、一条一测、一条一提交**：严格按 `REV208-01` → `REV208-12` 顺序逐条修复，每完成一条立即运行对应回归测试与门禁脚本，验证通过后使用显式文件路径暂存并独立提交一次符合 Conventional Commits 规范的 Git Commit，严禁混入工作区无关未暂存文件（如 `.gitignore`）。

---

## 3. 文档导航

- [AUDIT.md](AUDIT.md)：覆盖率明细、7 类核验排除的误报说明、12 项确认问题的精确 `文件:行`、复现证据与修复方案。
- [TODO.md](TODO.md)：逐条修复与独立提交跟踪清单。
