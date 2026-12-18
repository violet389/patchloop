# PatchLoop · Python 回归修复与误修拦截 Agent

[![Tests](https://github.com/violet389/patchloop/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/violet389/patchloop/actions/workflows/tests.yml)　[交互演示文件](demo.html) · [计费验收记录](results/billing.json) · [28 例对照](results/formulas.json) · [真实仓库案例](INDUCTION.md) · [历史实验与完整说明](HISTORY.md)

**如果四份补丁都通过了原来的测试，怎么判断哪份才符合需求？** PatchLoop 为有失败用例的小型 Python 项目生成候选补丁，在候选之间寻找能暴露差异的输入，向使用者确认预期，再通过独立测试核对修改。输出补丁、回归断言和决策记录，原项目保持不变。

## 一分钟复现

开通费只收一次，每个席位另收单价。现有用例只检查 `invoice(5, 2, 5) == 15`。错误实现得到 12。把第一处加号换成乘号就能通过，但也会把开通费重复计算。

1. 下载 [demo.html](https://github.com/violet389/patchloop/raw/refs/heads/main/demo.html) 并用浏览器打开。页面使用预先运行的 pytest 结果，可离线操作。
2. 第一次选 **5 元**，第二次填 **9**。这个候选碰巧符合第二组数字，却在独立验收中 **0/5**，页面暂停导出。
3. 第一次改选 **10 元**，第二次填 **9**。正确公式通过 **5/5**，可以下载补丁与回归测试。

![计费规则的候选、确认与验收](billing-demo.png)

### 运行真实修复流程

在仓库根目录运行以下命令。前两条使用 Python 3.10+ 标准库，无需联网、模型或 Docker。输出目录须为新目录。

```bash
python clarify.py examples/billing/billing.py --case 5,2,5=15 --out runs/invoice
python formula_suite.py
python -m pip install -r requirements.txt
python billing_demo.py
python -m pytest -q tests/test_clarify.py
```

首条命令依次输入 `10` 和 `9`，会得到 `trace.json`、`candidate.patch` 和 `test_confirmed.py`。回车表示暂不决定，只保留记录。可用多个 `--case` 传入更多已知样例。通用命令只输出待评审候选，不宣称通过未提供的业务测试。

[计费验收脚本](billing_demo.py) 需要 Git 和 pytest。它为每个候选新建临时目录，应用补丁，分别运行原测试、确认断言和 [5 项独立验收](validation/billing/test_contract.py)，重新生成交互页。仅执行仓库内置的可信示例。针对同一输入，四份候选的独立通过数为 1、5、0、1。

## 哪一步减少了误修？

[对照脚本](formula_suite.py) 固定 28 个合成整数计算缺陷，包括无法通过单次修改完成的任务。每题从 1 到 5 的正整数网格取第一条失败用例。程序只看这条例子，并可向测试脚本中的业务函数询问最多三个新输入的期望值。最终用 6 到 12 的另一组整数逐项检查，共定义 10,780 个输入。所有任务都保留在分母中。

| 策略 | 通过全部留出输入 | 错误候选被放行 | 暂停或无解 |
| --- | ---: | ---: | ---: |
| 第一份符合已知样例的候选 | 15/28 | 13 | 0 |
| 用分歧输入追问 | 23/28 | 3 | 2 |
| 再用新输入核对 | 23/28 | 0 | 5 |

在这组自建开发任务中，多问一次拦下了三份错误候选。五个未导出的任务包括一个存在等价写法的表达式、一个需要两处修改的公式和三个超出候选范围的规则。结果依赖正确的业务回答，测试设计参与了开发。该实验衡量**有额外业务反馈时的窄范围修复**，未调用大模型，无法据此推断任意代码的修复率。

## 实现与限制

- [交互式澄清](clarify.py) 复用 [结构化编辑](structural.py) 和 [AST 整数表达式解释器](probe.py)。不导入用户模块。限定单个顶层函数、1 至 4 个整数参数和单条算术返回表达式。候选来自一次局部编辑。
- [分歧输入](clarify.py) 在有限网格上尽量减小回答后剩余的最大候选数。剩一份时再选取与已知输入距离较远的样例，不展示预测值。无法区分、答案矛盾或预算耗尽时暂停。有限输入不能证明程序等价。
- [LangGraph 修复引擎](patchloop.py) 是另一条执行路径。它将定位、候选生成、评审与回归串起来，可接入模型和隔离测试。可运行 `python patchloop.py examples/billing --issue "Fix invoice." --local-demo --team --probe --validation-dir validation/billing` 复现两轮验收。[多 Agent 评审](team.py) · [验收与回退](validation_gate.py) · [执行历史](probe-verified.md)

## 真实仓库与能力边界

[SymPy 分拆函数](results/replay-case.json) 曾反复返回同一可变字典，导致已保存的结果被后续迭代覆盖。模型生成了复现断言与返回字典副本的修改。[容器重放](https://github.com/violet389/patchloop/actions/runs/50299949815) 中原版两次失败、修改后两次通过，该补丁也通过 SWE-bench 官方 Harness。

历史通用修复实验在 SWE-bench Lite 上解决 **18/300**，在另抽的 Verified 任务中解决 **3/80**。这两项成绩没有因本次改版发生变化。复杂跨文件任务仍是局限。[逐题证据](results/induction.json) · [评测条件](INDUCTION.md) · [早期版本与全部命令](HISTORY.md)
