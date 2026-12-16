# PatchLoop

[![Tests](https://github.com/violet389/patchloop/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/violet389/patchloop/actions/workflows/tests.yml)

**从一条 Python 故障描述到一份可审查的补丁。** 先复现故障，再定位函数。每次候选修改都从同一份干净快照开始，测试不通过就丢弃。输入目录保持不变。

[自动化测试](.github/workflows/tests.yml) · [执行引擎](patchloop.py) · [定位与修改](engine.py) · [测试](tests/test_repair.py) · [实验记录](benchmark.json)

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
- **生成**　离线后端枚举单个运算符替换。模型后端支持查询函数、生成补丁和主动停止三种 JSON 动作。程序负责选择文件并校验函数编号、参数、函数名、语法和缩进。重复补丁不再次执行。
- **验收**　要求 pytest 正常退出，且基线中通过和失败的每个用例 ID 都必须在修改后通过。仅看数量会漏掉原用例消失的情况。保留新增失败的测试名。测试无法证明语义正确，补丁仍需人工审查。

## 在其他小型 Python 项目上使用

```bash
docker build -t patchloop-test .
python patchloop.py ./examples/shop --issue "shipping should be free at 100" --attempts 5
```

默认使用容器。镜像仅包含 Python 与 pytest，其他依赖需事先加到镜像。输入应是可直接执行 `python -m pytest` 的小型项目。快照只复制普通 Python 源文件，不包含数据、配置、虚拟环境或 Git 历史。容器禁用网络、只读挂载并限制运行时间、内存和进程。仅使用可信项目，容器不提供对任意恶意代码的安全保证。宿主机的 `--local-demo` 仅用于四个随附样例，本地验收仅允许内置计费案例与其配套测试。其他项目请在 Docker 下使用可信的测试目录。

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
