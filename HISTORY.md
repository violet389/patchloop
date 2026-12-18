# PatchLoop

## 模型自主复现与修复

[使用说明与评测方法](INDUCTION.md) · [逐题报告](results/induction.json) · [Lite 全量复评](https://github.com/violet389/patchloop/actions/runs/50298056389) · [SymPy 复现脚本和补丁](results/replay-case.json)

PatchLoop 让 Qwen2.5-Coder-7B 自己编写 Python 复现脚本，在隔离容器中运行，再根据失败信息改写函数。跨文件模式先制定共同计划，再分别生成两个函数。工具负责定位、限制编辑范围、检查兼容性和尝试移除多余改动。

- **SWE-bench Lite 从 17/300 提升到 18/300（6.00%）**。沿用 220 份原补丁，在原弃答题中新增 13 份，全部用官方 Harness 重新判定。67 道弃答计入分母。该集合经过多轮开发，未提交排行榜。
- **SWE-bench Verified 新抽样 80 题，解决 3 题**。两批次分别为 3/60 与 0/20。冻结预测后，11 道题的模型测试可稳定区分原始代码与参考修复。两份双文件补丁通过，但分别撤去第二个文件后仍通过，尚未证明两处改动都必要。

有 Docker 和 Git 时，可在根目录重放 [SymPy 修复](https://github.com/violet389/patchloop/actions/runs/50299949815)，无需模型或 API 密钥。

```bash
python -m pip install -r requirements.txt
docker build -t pl-repro reproduction
python replay_case.py
```

## 历史版本 · 双文件开发题与全量复评

[运行示例](FEEDBACK.md) · [修复入口](repair_pair.py) · [候选组合与回归检查](feedback.py) · [逐题结果与消融记录](results/feedback.json)

在 3 道公开 Django 开发题中，**2 道双文件补丁通过 SWE-bench Verified 官方 Harness**。按每题最后一次运行计数。Qwen2.5-Coder-7B 和 AST 变换分别提供候选。每个入选组合都通过了开发检查，单独撤去任一文件都会出现失败项。下表中的 ast-compat 表示保留旧配置读取行为的 AST 变换。开发检查根据公开问题手写，只有完整补丁提交官方工具。未跑全量 Verified，未提交排行榜。

| 公开任务与运行记录 | 跨文件行为 | 入选候选来源 | 官方工具判定 |
| --- | --- | --- | --- |
| [django__django-14376](https://github.com/violet389/patchloop/actions/runs/50284294980) | 连接端改用新配置名，命令行端优先读取新键并保留旧键回退 | ast+ast-compat | 通过 |
| [django__django-15103](https://github.com/violet389/patchloop/actions/runs/50284294980) | 底层函数和模板过滤器同步支持省略 ID，保留显式值与转义 | ast+ast | 通过 |
| [django__django-14315](https://github.com/violet389/patchloop/actions/runs/50284810558) | 在基类和 PostgreSQL 客户端区分空映射与未指定环境 | ast+ast | 未通过 |

**SWE-bench Lite 从 15/300 增至 17/300（5.67%）**。另一路实验从两次既有 7B 推理中按静态风险选出 220 份补丁，冻结后重跑官方 Harness。203 份未通过，80 题弃答，所有提交都拿到判定。新增两题来自补齐上轮弃答。Lite 中 6 份多文件补丁仍未通过。[原始分片与 3 条补评说明](FEEDBACK.md#lite-全量组合评测)

[分阶段修复器](staged.py) · [评测协议与复现命令](STAGED.md) · [Lite 逐题报告](results/fourth-pass.json) · [Verified 双文件诊断](results/verified-pairs.json)

## 上一版分阶段修复实测

[分阶段 Lite 全量运行](https://github.com/violet389/patchloop/actions/runs/50242779403) 使用 Qwen2.5-Coder-7B-Instruct 和 SWE-bench Harness 5.0.2。模型可以沿调用关系追加读取、重写已读函数，依据主补丁修改另一位置。第二阶段静态检查失败时撤回该步骤。生成阶段不使用官方测试反馈。

| Lite 指标 | 上一轮 7B | 本轮 7B |
| --- | ---: | ---: |
| 处理题数 | 300 | 300 |
| 模型主动补查 | 259 | 284 |
| 主动跨文件读取 | 172 | 259 |
| 读到目标文件 | 188 | 188 |
| 合格补丁且完成评分 | 138 | 173 |
| 修改命中目标文件 | 82 | 99 |
| 解决题数 | 12 | **15** |
| 全样本解决率 | 4.0% | **5.0%** |

[逐题对照](results/staged-pairs.json)显示新增解决 7 题，同时有 4 题未保留，净增 3 题。实际提交的 4 份双文件补丁均未通过。[Lite 筛选标准](https://www.swebench.com/lite)排除了参考补丁涉及多个文件的实例。另测 Verified 中 48 道参考补丁修改两个已有 Python 文件的任务，两种配置均解决 1 题，均为单文件修复。这两组早期实验均未产生通过验收的双文件补丁。结果为自行运行，未提交排行榜。

## 早期版本与合成演示

[7B 修复器](guided.py) · [复现指南](GUIDED.md) · [全量逐题报告](results/third-pass.json) · [配对比较](results/guided-pairs.json) · [跨文件演示](results/guided-demos.json)

给定 Python 项目和缺陷描述，PatchLoop 可以查找源文件、沿调用关系定位实现、在多个窗口暂存修改，并在隔离副本中复测。默认不改源仓库。模型连接到本机 llama.cpp，SWE-bench 实验对比了 Qwen2.5-Coder-Instruct 的 1.5B 和 7B 量化版本。

## 前两种模型配置的历史对照

[15 组生成与官方工具评分](https://github.com/violet389/patchloop/actions/runs/50230601365) · [本轮固定生成版本](https://github.com/violet389/patchloop/tree/39895a8)

| 指标 | 1.5B 第二轮 | 7B 第三轮 |
| --- | ---: | ---: |
| 完成模型推理 | 300 | 300 |
| 模型主动补查的题数 | 0 | 259 |
| 模型主动跨文件读取的题数 | 0 | 172 |
| 读到参考补丁涉及的文件 | 170 | 188 |
| 有可应用补丁且获得评分 | 102 | 138 |
| 修改过参考补丁涉及的文件 | 45 | 82 |
| 跨文件候选 / 其中解决 | 0 / 0 | 3 / 0 |
| 解决题数 | 3 | **12** |
| 全量解决率（含弃答） | 1.0% | **4.0%** |

保留上轮 3 题，新解决 Django 6 题、Sphinx 2 题、SymPy 1 题。本轮 126 份补丁未通过，162 题没有合格补丁。没有待评分的非空补丁。两轮初始检索 Top-1、Top-3 都是 150 和 201 题。模型、提示、编辑协议、预算和评分超时设置有变化。结果为使用 SWE-bench Harness 5.0.2 自行评测，未提交榜单，未做独立盲测。

全量实验采用单次导航和原文定位。后续的多跳探索、原生 Python 函数生成、部分修复组合在合成项目上单独验证。[订单](https://github.com/violet389/patchloop/actions/runs/50231052260) 和 [商品目录](https://github.com/violet389/patchloop/actions/runs/50240314237) 均由 7B 模型生成双文件补丁，通过 Docker 回归和独立验收。真实基准中三份跨文件补丁均未解决对应问题。

## 1.5B 两轮基线

[基线复现](AUTONOMOUS.md) · [原版执行循环](autonomous.py)

[首轮生成](https://github.com/violet389/patchloop/actions/runs/50221767866) · [首轮复评](https://github.com/violet389/patchloop/actions/runs/50223205611) · [第二轮生成和评分](https://github.com/violet389/patchloop/actions/runs/50223368723)

| 指标 | [首轮](results/first-pass.json) | [第二轮](results/second-pass.json) |
| --- | ---: | ---: |
| 完成索引与模型推理 | 300 | 300 |
| 首文件命中 / 前三文件命中 | 150 / 201 | 150 / 201 |
| 实际读取过参考修改涉及的文件 | 150 | 170 |
| 换文件补查 | 0 | 200 |
| 合格非空预测 | 8 | 102 |
| 修改文件与参考文件重合 | 6 | 45 |
| 无合格补丁 | 292 | 198 |
| 官方工具给出判定 | 8 | 102 |
| 官方工具判定解决 | 0 | 3 |
| 全样本解决率（含弃答） | 0% | 1.0% |

两轮均使用 SWE-bench Harness 5.0.2 在 GitHub Actions 上评分。只对非空候选启动官方容器。其中 `sympy__sympy-11870` 首次运行在 420 秒时超时。[单题复评](https://github.com/violet389/patchloop/actions/runs/50226221466) 将时限延长至 1500 秒，对同一份补丁判定未解决。第二轮 102 份非空预测全部完成评分，解决 3 题，未解决 99 题。另有 198 题没有合格补丁。结果未提交排行榜。

第二轮通过可见行号约束、改进源码展示、语法反馈和连续失败后换文件补查，提高了补丁生成覆盖率。两个版本的定位初始排序相同。第二轮的 200 次补查由程序触发，未观察到模型主动发起搜索或跨文件导航。全部合格候选都只修改了一个文件。两轮均关闭手写修复模板、运算符替换和独立验收反馈。第二轮参考过首轮结果，不能当作独立盲测。

通过的任务包括 Django 管理命令的程序名传递、startapp 目录末尾分隔符处理和 pytest 默认日志格式调整。复核时可在逐题报告检索 `django__django-13658`、`django__django-14382` 和 `pytest-dev__pytest-5227`。

## 组合多文件修复

[真实模型和 Docker 演示](https://github.com/violet389/patchloop/actions/runs/50225768802) · [订单补丁](results/orders.diff.txt) · [独立验收](validation/orders/test_acceptance.py)

本机模式可单独启用依赖规划、测试反馈、局部运算符候选和部分修复组合。库存示例中模型选择追踪 can_reserve，定位到另一个文件。订单示例先保留减少失败的库存修复，再修正计价，最后一起通过公开回归和独立验收。示例使用小型合成数据与模型选择的运算符修改，未计入上表。

## 早期定位与修复实验

[从定位到回滚的复现指南](REPRODUCE.md) · [Tree-sitter / AST 索引](code_index.py) · [失败反思](reflection.py) · [六例配对实验](paired-results.json) · [SWE-bench Lite 生成数据](lite-generation.json)

新路径用 Tree-sitter 与 AST 交叉检查 Python 定义，结合堆栈、调用图和 BGE 向量，在给定 Token 预算内挑选完整函数。每轮根据观察结果选择策略。计费案例展示了公开回归通过但独立验收失败后的还原、重规划和复测。仓库模式支持多文件编辑、失败回退与独立的 Docker 回归检查。

### 早期离线规则开发子集

[定位与补丁复现](REPOSITORY.md) · [跨仓库文件定位](transfer-results.json) · [只读评分工作流](.github/workflows/lite.yml)

使用 SWE-bench 官方 Harness 5.0.2 在 GitHub Actions 上运行了两个开发子集，共 9 题。题面参与离线规则设计，未调用在线大模型。以下统计仅覆盖所列任务，不能当作 Lite 全量成绩或盲测结果。

| 子集 | 已评分 | 已解决 | 证据 |
| --- | --- | --- | --- |
| Requests | 6 | 1 | [官方运行](https://github.com/violet389/patchloop/actions/runs/50216374892) · [汇总](official-requests.json) · [逐题](cases-requests.json) |
| Flask | 3 | 2 | [官方运行](https://github.com/violet389/patchloop/actions/runs/50218270142) · [汇总](official-flask.json) · [逐题](cases-flask.json) |

Flask 的二进制配置加载和路由域名列通过，构造参数校验未通过。Requests 6 题的候选均涉及至少一个参考修改文件，但只有增量解码案例通过。跨文件异常映射候选修改了两个模块的四处代码，仍未通过。现有规则适合可识别的局部模式，对陌生缺陷和复杂行为的覆盖仍有限。

[![Tests](https://github.com/violet389/patchloop/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/violet389/patchloop/actions/workflows/tests.yml)

**从一条 Python 故障描述到一份可审查的补丁。** 先复现故障，再定位函数。每次候选修改都从同一份干净快照开始，测试不通过就丢弃。输入目录保持不变。

[自动化测试](.github/workflows/tests.yml) · [执行引擎](patchloop.py) · [定位与修改](engine.py) · [测试](tests/test_repair.py) · [实验记录](benchmark.json)

**上一轮失败后，下一轮怎么选工具？**　[工具选择与复测](#根据失败调整搜索) · [两轮回归记录](plan-shop.md) · [五组离线对照](plan-results.json)

**参考修复有没有进入候选列表？**　[40 道 QuixBugs 静态对照](#候选补丁覆盖率) · [逐题排名](quix-results.json) · [完整装箱案例](batches-review.md)

**如果现有用例无法区分两份补丁？**　[分歧报告](probe-question.md) · [加验收后复测](probe-verified.md) · [六组离线结果](probe-results.json)

**两个提案冲突时由谁决定？**　[多 Agent 子图](team.py) · [五组对照](team-results.json) · [评审与验收记录](team-review.md) · [模型协议测试](tests/test_team.py)

**测试通过的补丁也会算错账**　[计费案例](examples/billing) · [验收对照](validation-results.json) · [四轮修复报告](billing-review.md)

**先看一次失败如何被发现**　[库存修复的六轮实测](inventory-review.md) · [跨文件定位](context_map.py) · [GLM 真实请求记录](live-results.json)

**工作流细节**　[上下文与反馈策略](strategy.py) · [多文件库存案例](examples/inventory) · [记忆对照实验](memory-results.json) · [策略测试](tests/test_policy.py)

## 一分钟复现

Python 3.10+，建议使用独立虚拟环境。内置演示无需模型、密钥或 Docker。

```bash
python -m pip install -r requirements.txt
python patchloop.py examples/shop --local-demo
python patchloop.py examples/cart --local-demo
python patchloop.py examples/inventory --local-demo --attempts 10
python -m pytest -q
```

**案例**　订单满 100 元免运费，但恰好 100 元时收了 8 元。基线测试复现错误。第一次尝试把大于号改成小于号，两条原本通过的测试失败。丢弃后，第二次尝试通过全部三条测试。

```diff
 def shipping(total):
     """Orders of at least 100 ship free."""
-    if total > 100:
+    if total >= 100:
         return 0
     return 8
```

在 `runs/<id>/trace.json` 中检查每次尝试的候选差异、回归用例、失败日志和耗时。只有通过测试的候选才写入 `candidate.patch`。补丁路径相对于输入项目根目录，可先用 `git apply --check` 检查。

## 根据失败调整搜索

**65 秒里有几个完整的 30 秒周期？** 正确值是 2。普通算符替换只能把乘法换成加法。规划器发现这个候选与公开断言冲突，于是在运行测试前排除它、扩大搜索范围，改用整数除法。第一轮通过全部三项测试。[查看修复记录](plan-duration.md)

```bash
python patchloop.py examples/duration --local-demo --team --plan
python patchloop.py examples/shop --local-demo --team --plan --issue "Fix shipping."
python evaluate_plan.py
```

`--plan` 需要 `--team`，由规划器接管原有的 `--probe` 和 `--expand` 选择。每轮先定位函数，再根据可用工具、最近三轮的修改摘要和失败信号选择策略，最后由两个角色提名、评审选出一个补丁。规划器不能直接改文件或执行命令。

| 动作 | 作用 |
| --- | --- |
| `operators` | 先尝试常用运算符 |
| `probe` | 用公开整数断言排序。全部可检查且全部不符时排除这批修改并扩大范围 |
| `expand` | 将参数、边界、除法等额外修改排在常规候选前面 |
| `focus:N` | 把本轮第 N 个函数移到搜索首位，重新生成列表 |
| `stop` | 主动停止，不导出补丁 |

[对照脚本](evaluate_plan.py)在相同问题、相同测试和最多三轮的条件下比较固定多 Agent 流程和离线规划流程。每次从干净快照开始，未使用成功记忆、独立验收或外部模型。

| 自编示例 | 固定流程 | 启用规划 |
| --- | --- | --- |
| 时间段换算 | 候选耗尽 | 1 轮通过 |
| 免运费边界 | 2 轮通过 | 第 1 轮新增两项失败，聚焦原函数后第 2 轮通过 |
| 装箱 | 没有候选 | 1 轮通过 |
| 购物车金额 | 2 轮通过 | 1 轮通过 |
| 订阅计费 | 第 2 轮通过公开测试 | 发现两个可行公式，暂停导出 |

计费案例体现了只看通过数的局限。即使规划器选择其他策略，程序仍会检查当前菜单中与公开断言一致的公式是否产生分歧。额外验收的源码与原始日志不进入规划提示。以上是小型开发样例，不能代表真实仓库修复率。

**DeepSeek 接入**　按 [官方文档](https://api-docs.deepseek.com/zh-cn/) 在本地配置 `DEEPSEEK_API_KEY`，设置 `AGENT_PROVIDER=deepseek` 后使用 `python patchloop.py examples/shop --team --plan --llm --attempts 2 --budget 800`。真实运行需要先构建下文的 Docker 测试镜像，可能收费。该配置固定使用官方地址和 `deepseek-flash` 的非思考模式。每轮最多 1 次规划和 3 次评审相关请求，规划生成上限为剩余预算的四分之一且最多 128 token，实际用量与其他角色共享总预算。模型可见问题、候选代码和公开测试反馈。只使用允许外发的内容。

本次 DeepSeek 协议验证使用模拟 HTTP 响应，覆盖两轮重规划、共享预算、越界编号和用量缺失。没有调用线上模型。[规划器](planner.py) · [模型协议与真实 pytest 测试](tests/test_plan.py) · [逐轮报告](plan-shop.md)

## 候选补丁覆盖率

有些错误在生成候选时就被漏掉了。例如 17 件货，每箱 5 件，能装满 3 箱。原函数用 `%` 算出剩余 2 件，原始候选集也没有整数除法。开启 `--expand` 后，需求分析角色可依据 “integer division” 提名唯一的 `//` 修改。本地实测从通过 1/4 项变为 4/4 项，第一轮导出补丁。[示例代码](examples/batches) · [运行记录](batches-review.md)

```bash
python patchloop.py examples/batches --local-demo --team --expand
python quixbench.py --download
```

第二条命令下载固定版本的 [QuixBugs](https://github.com/jkoppel/QuixBugs/tree/4257f44b0ff1181dedaedee6a447e133219fcebf) 并校验 SHA-256。也可用 `--archive path/to/QuixBugs.zip` 提供该版本的 GitHub ZIP。评测只读取文本，不运行下载的程序。无需模型密钥。

| 40 个 Python 程序 | 前 1 个 | 前 5 个 | 前 10 个 | 前 24 个 |
| --- | ---: | ---: | ---: | ---: |
| 原始候选 | 1 | 2 | 3 | 3 |
| 扩展候选 | 1 | 4 | 5 | 5 |

**怎么测**　每题从缺陷文件和模块名生成候选，两组都使用评审前的首轮列表，上限 24 个。每份补丁在临时文件上接受与修复流程相同的语法和签名检查，失败的候选仍占名额。生成两组列表后才读取参考实现，比较整个模块的 AST。忽略模块顶层独立字符串，避免文件末尾题目说明干扰。函数内字符串仍参与比较。

**怎么理解**　新增命中是 `bitcount` 的位运算和 `gcd` 的实参交换。这两题也用于开发时检查规则，所以这组数据适合做回归分析。前 24 个中有 5 题出现参考实现，排在首位的仍只有 1 题。这里没有运行公开题的测试，无法衡量最终修复率。行为等价而写法不同的补丁也可能被漏计。

**如何扩展**　保留原始候选顺序，每个函数最多追加 128 个单点修改，覆盖除法与位运算、布尔与 0/1 边界、参数引用和两个简单实参的交换。新增参数引用只取自当前函数签名。跳过嵌套作用域的参数替换，基于 UTF-8 字节位置保留原缩进与注释。额外候选可能类型不匹配，仍须经过测试。与 `--llm` 同用时需要 `--team`，模型只能在给定列表中选择。

[候选生成](structural.py) · [评测脚本](quixbench.py) · [40 题逐项结果](quix-results.json) · [端到端与静态测试](tests/test_structural.py)

## 两个独立提案，一次受限评审

```bash
python patchloop.py examples/billing --team --local-demo --validation-dir validation/billing
python evaluate_team.py
```

```mermaid
flowchart LR
  A[AST 定位与候选去重] --> B[故障定位 Agent]
  A --> C[需求分析 Agent]
  B --> D[评审 Agent]
  C --> D
  D -->|候选编号| E[校验与 pytest]
  D -->|弃权| F[停止]
  E -->|失败反馈| A
  E -->|通过全部检查| G[导出补丁]
```

每轮按当前函数排序构造最多 24 个未尝试过的单点修改。LangGraph 并行运行两个提案角色，在两个结果都到达后再评审。角色没有命令执行或写文件权限。评审只可选已提名的编号或弃权。真正应用修改和验收仍由主流程完成。

| 角色 | 离线决策 | 可选模型模式的独立上下文 |
| --- | --- | --- |
| 故障定位 | 优先使用按失败日志和调用关系排序的首个候选 | 问题、候选、公开失败日志与最近反馈 |
| 需求分析 | 检查英文等号边界、正数约束、乘法和变量匹配，无依据则弃权 | 问题和候选，不接收测试日志或另一方结论 |
| 评审 | 优先使用精确记忆，再选有需求依据的提案，否则回退到定位提案 | 仅查看已提名候选、问题和公开反馈 |

用 `--team --llm` 启用三个角色的模型决策，需要 Docker 和下文的模型配置。每次只允许返回一个候选编号或 -1。未启用规划时每轮最多 3 次请求，单次生成上限为剩余预算的三分之一向下取整，最多 120 token。输入字节上限逐次检查，报告累计输入。非法编号、计量缺失或服务异常会停止本轮修复。此协议通过模拟响应验证，下面的对照使用纯离线决策。单独的 `--llm` 路径仍可生成完整函数。

### 候选尝试次数

[实验脚本](evaluate_team.py)使用相同源码、相同测试和最多 10 轮，不启用记忆。计费样例还使用独立验收。每轮最多执行一份补丁。

| 样例 | 原始枚举 | 协作排序 |
| --- | ---: | ---: |
| 运费门槛 | 2 | 1 |
| 购物车金额 | 2 | 1 |
| 库存预留 | 6 | 1 |
| 订阅计费 | 4 | 1 |
| 同一计费代码，只提供 “Fix invoice.” | 4 | 4 |

两种模式最终都通过了这五组检查。前四组共从 14 轮减少到 4 轮。收益来自需求规则改变了候选顺序。模糊描述下需求角色弃权，第二轮仍出现通过原测试但未通过独立验收的候选。[逐轮报告](team-review.md)保留了这次失败。样例很小，轮次不能代替真实仓库修复率、调用费用或端到端耗时。

## 需求模糊时，怎样找到值得追问的输入

用 `--team --probe` 开启静态分析。保留同一条模糊需求 `Fix invoice.`，比较有无独立验收时的行为。

```bash
python patchloop.py examples/billing --local-demo --team --probe --issue "Fix invoice."
python patchloop.py examples/billing --local-demo --team --probe --issue "Fix invoice." --validation-dir validation/billing
python evaluate_probe.py
```

第一条命令有意以非零状态退出，返回 `needs_clarification`。两种候选在开通费 5 元、2 个席位、单价 5 元时都输出 15。静态分析找到了另一个输入。

| 开通费 | 席位 | 单价 | 候选 A　开通费 × 席位 + 单价 | 候选 B　开通费 + 席位 × 单价 |
| ---: | ---: | ---: | ---: | ---: |
| 5 | 2 | 5 | 15 | 15 |
| 1 | 2 | 2 | 4 | 5 |

这时应核对业务约定。独立验收会排除候选 A，最终导出候选 B。单凭两份预测的差异无法判定哪个正确。

| 固定输入与验收条件 | 原协作流程 | 加入静态分析 |
| --- | --- | --- |
| 订阅计费，提供 5 条独立验收 | 4 轮，通过 5/5 | 2 轮，通过 5/5 |
| 订阅计费，仅使用原有用例 | 2 轮，允许导出错误公式 | 1 轮，发现分歧并暂停导出 |
| 购物车金额，仅使用原有用例 | 2 轮，通过 | 1 轮，通过 |

[实现](probe.py)只从公开源码快照提取直接导入函数的整数字面量等式断言，独立验收目录不会传入分析器。它在同一函数内按符合断言的数量调整候选顺序，保留原始编号。仅对 1 至 4 个位置参数、单一返回表达式的有限整数加减乘、整除和取模做预测，不导入项目或调用候选。最多读取 32 个测试文件，每个文件不超过 64 KiB，每个函数最多取 32 条断言。对同时符合断言的候选，最多尝试 64 组输入来查找不同输出。

不支持的表达式保留原有排序。有限搜索可能漏掉差异，也不能证明两个实现等价。最终仍运行 pytest。没有独立验收且所选候选出现可复现分歧时，只留下报告与轨迹，不写成功记忆或导出补丁。有独立验收时，结果仍取决于验收覆盖范围。对照使用内置的离线样例，不涉及真实模型调用。

## 当第一份通过测试的补丁仍然算错账

订阅费用等于一次性开通费加上席位数乘单价。已有用例只有一笔订单，开通费与单价恰好都是 5 元，购买 2 个席位。两种不同的公式都会算出 15 元。换成开通费 10 元、单价 4 元、3 个席位，结果分别是 **34 元和 22 元**。

| 搜索条件 | 首次接受 | 导出的表达式 | 公开测试 | 独立验收 |
| --- | ---: | --- | ---: | ---: |
| 仅按原测试选择 | 第 2 轮 | `setup * seats + unit_price` | 1/1 | 1/5 |
| 加入验收后重试 | 第 4 轮 | `setup + seats * unit_price` | 1/1 | 5/5 |

```bash
python patchloop.py examples/billing --local-demo --validation-dir validation/billing
python evaluate_validation.py
```

[对照脚本](evaluate_validation.py)对同一份源码和同样的离线候选顺序运行两次。第一组在原测试通过时停止。第二组核实它在第 2 轮遇到相同补丁，再用[独立的计费用例](validation/billing/test_contract.py)检查零席位、零单价和费用不等的情况。第一行的独立得分取自这次相同补丁的验收记录。

### 验收如何影响 Agent 的决策

1. 用 `--validation-dir` 指定原项目之外的 pytest 目录。单独冻结 Python 文件，先在原始版本上记录验收用例 ID。空集、收集异常或跳过用例会阻止导出。
2. 每次先跑原项目的测试。通过后，在临时副本加入验收目录，启动单独的 pytest 进程。即使原项目起初已经全部通过，验收失败也会进入修复流程。
3. 验收不通过时返回 `validation_failed`，只向模型提供失败信号。验收源码、断言、用例名和原始日志都不进入提示词或运行记录。只有通过两套检查的修改才能写入补丁和成功缓存，缓存键包含验收文件摘要。
4. 验收结果会影响后续决策，因此这一组是开发验证集。它用于展示如何发现误修，不能据此推断真实仓库修复率。测试和候选共享同一运行进程时，候选能读取测试，隔离边界只覆盖生成上下文。

[验收逻辑](validation_gate.py) · [失败与隔离测试](tests/test_validation.py) · [逐轮报告](billing-review.md)

### 多文件案例与修复记忆

仓库有 10 件商品，已预留 6 件。向订单系统申请剩余 4 件时，等量预留被错误拒绝。库存台账调用独立的可用量函数，必须同时防止超卖、拒绝非正数的预留请求，并保留撤销和幂等重试行为。尝试修改比较运算符时，有些候选修好了原问题，却引入了其他回归。

```bash
python patchloop.py examples/inventory --local-demo --attempts 10 --memory repairs.sqlite
python patchloop.py examples/inventory --local-demo --attempts 1 --memory repairs.sqlite
python evaluate_memory.py
```

实验脚本每次创建空数据库。下面是 [一次本地运行的记录](memory-results.json)，首次与复用阶段使用相同的离线运算符枚举和测试。

| 样例 | 首次候选次数 | 再次执行候选次数 | 每次验收所需用例 |
| --- | ---: | ---: | ---: |
| 运费边界 | 2 | 1 | 3 |
| 购物车 | 2 | 1 | 2 |
| 库存预留 | 6 | 1 | 6 |

记忆默认关闭。SQLite 只保留任务摘要、成功修改的摘要及时间戳，30 天后在下次访问时清理。问题描述、Python 源码、测试文件或策略版本变更会改变任务摘要。命中只影响候选排序，依然要重新跑基线和补丁测试。这是精确匹配的经验缓存，不能推断新任务的修复率。候选次序可能随运行环境或失败日志变化。

## 为什么要跟踪跨文件调用

库存案例的报错出现在 `Ledger.reserve`，边界判断却写在 `availability.can_reserve`。只按失败日志中的词频取前几个函数，容易漏掉真正要改的函数。定位器保留前两个词法候选，再补充它们直接调用的函数和调用方，最终最多选择五个完整函数。

```text
ledger.py                              availability.py
Ledger.reserve(request, quantity)  ──→  can_reserve(on_hand, reserved, quantity)
    处理重复请求                            校验剩余库存与申请数量
```

只对唯一匹配的直接函数名建边，跳过同名歧义。别名、动态派发与运行时绑定可能无法识别。提示词中只附上实际进入输入窗口的函数编号对，超出预算先丢弃关系提示。[测试](tests/test_context_map.py)覆盖跨模块调用、同名冲突、干扰函数与裁剪。

## 执行路径

```mermaid
flowchart LR
    A[Issue + Python files] --> B[Baseline pytest]
    B -->|Fail| C[Rank AST spans]
    C --> D[Propose function edit]
    D -->|Patch| E[Retest fresh snapshot]
    D -->|Lookup symbol| C
    D -->|Stop| G[Report only]
    E -->|Regression or failure| H[Classify failure]
    H -->|Retry with observation| C
    E -->|Green| F[Patch + trace]
    B -->|Green or environment error| G[Report only]
    E -->|Budget exhausted| G
```

- **定位**　根据问题文本、pytest 错误和最近一次失败日志给函数排序，优先考虑名称、文件名和调用点。最多向模型提交 5 个候选函数。
- **生成**　离线后端默认枚举单个运算符替换，可用 `--expand` 增加候选。模型后端支持查询函数、生成补丁和主动停止三种 JSON 动作。程序负责选择文件并校验函数编号、参数、函数名、语法和缩进。重复补丁不再次执行。
- **验收**　要求 pytest 正常退出，且基线中通过和失败的每个用例 ID 都必须在修改后通过。仅看数量会漏掉原用例消失的情况。保留新增失败的测试名。测试无法证明语义正确，补丁仍需人工审查。

## 在其他小型 Python 项目上使用

```bash
docker build -t patchloop-test .
python patchloop.py ./examples/shop --issue "shipping should be free at 100" --attempts 5
```

默认使用容器。镜像仅包含 Python 与 pytest，其他依赖需事先加到镜像。输入应是可直接执行 `python -m pytest` 的小型项目。快照只复制普通 Python 源文件，不包含数据、配置、虚拟环境或 Git 历史。容器禁用网络、只读挂载并限制运行时间、内存和进程。仅使用可信项目，容器不提供对任意恶意代码的安全保证。宿主机的 `--local-demo` 仅用于六个随附样例，本地验收仅允许内置计费案例与其配套测试。其他项目请在 Docker 下使用可信的测试目录。

也可用 `docker compose build runner` 构建同名镜像，执行 `docker compose run --rm runner` 检查 pytest 版本。修复仍由宿主机 CLI 调度，每次创建独立的断网测试容器。

### 接入模型

配置 `AGENT_BASE_URL`（含 API 前缀）、`AGENT_MODEL`、`AGENT_API_KEY` 后执行以下命令。接口应支持 Chat Completions 的 JSON 对象输出和 usage.completion_tokens。请通过进程环境提供密钥，不要写进仓库。开启后会向配置的服务发送问题、候选源代码和测试反馈，请仅使用允许外发的内容。

```bash
python patchloop.py examples/shop --llm --attempts 4 --budget 4096
```

### 只验证模型提案

在配置好模型环境变量后，执行 `python live_eval.py inventory` 或 `python live_eval.py shop`。每次至多请求一次，生成上限 700 token。脚本校验公开样例文件摘要，使用固定失败用例名和项目的实际提示词，校验函数修改后比较目标模块的完整 AST。它不执行模型输出。

[实测记录](live-results.json)中，GLM-4.7-Flash 的库存请求返回 HTTP 429。GLM-4.5-Flash 分别给出了库存和运费的候选，两份 AST 均与手写参考修复相同。不同实现也可能通过测试，所以此项只衡量与指定参考答案的一致性。下方的离线修复实验独立运行 pytest。

### 运行预算与诊断

| 参数 | 默认值 | 行为 |
| --- | ---: | --- |
| `--attempts` | 5 | 最多 12 轮，模型查找符号、无效动作与重复修改也计入轮次 |
| `--budget` | 4096 | 模型累计生成 token 上限，每轮上限 1200，缺少计量则停止 |
| `--context-bytes` | 16000 | 限制系统提示词和输入内容的 UTF-8 字节数，保留完整函数，按空间附上最近 3 轮的摘要 |
| `--max-seconds` | 180 | 动作之间检查的软时限，正在执行的测试或模型请求有独立超时 |

每次运行还生成 `runs/<id>/review.md`，汇总各轮通过、失败、回归与缺失的用例数、耗时和输入大小，不包含源码或原始日志。可直接查看[库存示例](inventory-review.md)。

提示词版本、输入字节、候选目标、工具结果、耗时和诊断记录在 trace.json。输入限制按字节估算，未包含供应商协议封装。无法容纳候选函数时报告 context_exhausted。模型可以请求按函数名重新排序或主动放弃，没有选择路径、执行 Shell 或合并补丁的工具。生成的函数仍属于不可信代码，AST 校验不能替代隔离与人工审查。

反馈由程序根据测试结果生成，例如区分原错误仍存在、新回归、测试缺失、语法错误和执行超时。模型分支以模拟响应测试，离线演示不依赖模型服务。运行目录包含代码差异和日志，仅保存在本地，分享前需检查内容。

## 对照实验与范围

运行 `python benchmark.py` 对比单次与最多五次尝试。下表来自 [本地记录](benchmark.json)，使用固定顺序的运算符枚举，无大模型调用。

| 样例 | 只尝试一次 | 最多五次 | 实际尝试次数 | 最终通过 |
| --- | --- | --- | ---: | ---: |
| 运费边界 | 未解决 | 解决 | 2 | 3/3 |
| 购物车金额 | 未解决 | 解决 | 2 | 2/2 |

这两个教学样例只验证候选回退和重试。结果受候选顺序影响，不能代表真实仓库修复率。可通过 `--instance ID` 为通过的候选额外生成 prediction.jsonl，供后续独立评测。未在 SWE-bench Lite 跑分。

## 工程参考

参考 [mini-SWE-agent](https://github.com/SWE-agent/mini-swe-agent) 的步数限制和轨迹记录，以及 [Deep Agents](https://github.com/langchain-ai/deepagents) 的上下文管理思路。这里限定为 Python 函数级修复，使用可复查的结构化动作和失败分类。

## 持续集成

每次推送或发起拉取请求时，[GitHub Actions](https://github.com/violet389/patchloop/actions/workflows/tests.yml) 在 Ubuntu 上分别使用 Python 3.10 和 3.12 运行测试。Python 3.12 任务还会构建 Docker 镜像，在断网容器中运行运费案例，并检查是否生成补丁。测试无需模型密钥，工作流只有仓库内容读取权限。
