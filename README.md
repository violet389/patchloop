# PatchLoop

[![Tests](https://github.com/violet389/patchloop/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/violet389/patchloop/actions/workflows/tests.yml)

**从一条 Python 故障描述到一份可审查的补丁。** 先复现故障，再定位函数。每次候选修改都从同一份干净快照开始，测试不通过就丢弃。输入目录保持不变。

[自动化测试](.github/workflows/tests.yml) · [执行引擎](patchloop.py) · [定位与修改](engine.py) · [测试](tests/test_repair.py) · [实验记录](benchmark.json)

## 一分钟复现

Python 3.10+，建议使用独立虚拟环境。内置演示无需模型、密钥或 Docker。

```bash
python -m pip install -r requirements.txt
python patchloop.py examples/shop --local-demo
python patchloop.py examples/cart --local-demo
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

## 执行路径

```mermaid
flowchart LR
    A[Issue + Python files] --> B[Baseline pytest]
    B -->|Fail| C[Rank AST spans]
    C --> D[Propose function edit]
    D --> E[Retest fresh snapshot]
    E -->|Regression or failure| C
    E -->|Green| F[Patch + trace]
    B -->|Green or environment error| G[Report only]
    E -->|Budget exhausted| G
```

- **定位**　根据问题文本、pytest 错误和最近一次失败日志给函数排序，优先考虑名称、文件名和调用点。最多向模型提交 5 个候选函数。
- **生成**　离线后端枚举单个运算符替换。模型后端返回函数编号和完整替换内容。文件路径由程序选取，先检查语法，再跑测试。
- **验收**　要求 pytest 正常退出、通过数不少于基线通过与失败数之和。保留新增失败的测试名。测试无法证明语义正确，补丁仍需人工审查。

## 在其他小型 Python 项目上使用

```bash
docker build -t patchloop-test .
python patchloop.py ./examples/shop --issue "shipping should be free at 100" --attempts 5
```

默认使用容器。镜像仅包含 Python 与 pytest，其他依赖需事先加到镜像。输入应是可直接执行 `python -m pytest` 的小型项目。快照只复制普通 Python 源文件，不包含数据、配置、虚拟环境或 Git 历史。容器禁用网络、只读挂载并限制运行时间、内存和进程。仅使用可信项目，容器不提供对任意恶意代码的安全保证。宿主机的 `--local-demo` 仅用于两个随附样例。

### 接入模型

配置 `AGENT_BASE_URL`（含 API 前缀）、`AGENT_MODEL`、`AGENT_API_KEY` 后执行以下命令。接口应支持 Chat Completions 的 JSON 对象输出和 usage.completion_tokens。请通过进程环境提供密钥，不要写进仓库。开启后会向配置的服务发送问题、候选源代码和测试反馈，请仅使用允许外发的内容。

```bash
python patchloop.py examples/shop --llm --attempts 4 --budget 4096
```

预算按生成 token 统计，不含输入。缺少计量信息时终止。模型接口的单元测试使用替身，不依赖外部服务。

## 对照实验与范围

运行 `python benchmark.py` 对比单次与最多五次尝试。下表来自 [本地记录](benchmark.json)，使用固定顺序的运算符枚举，无大模型调用。

| 样例 | 只尝试一次 | 最多五次 | 实际尝试次数 | 最终通过 |
| --- | --- | --- | ---: | ---: |
| 运费边界 | 未解决 | 解决 | 2 | 3/3 |
| 购物车金额 | 未解决 | 解决 | 2 | 2/2 |

这两个教学样例只验证候选回退和重试。结果受候选顺序影响，不能代表真实仓库修复率。可通过 `--instance ID` 为通过的候选额外生成 prediction.jsonl，供后续独立评测。未在 SWE-bench Lite 跑分。

## 持续集成

每次推送或发起拉取请求时，[GitHub Actions](https://github.com/violet389/patchloop/actions/workflows/tests.yml) 在 Ubuntu 上分别使用 Python 3.10 和 3.12 运行测试。Python 3.12 任务还会构建 Docker 镜像，在断网容器中运行运费案例，并检查是否生成补丁。测试无需模型密钥，工作流只有仓库内容读取权限。
