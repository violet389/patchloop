# 模型自主复现与跨文件修复

## 使用自己的 Python 仓库

需要 Docker、Git、Python 3.10 以上和提供 OpenAI 兼容接口的本机 llama.cpp 服务。模型只访问 `127.0.0.1:8089`。本次实验使用 Qwen2.5-Coder-7B-Instruct Q4_K_M、8192 上下文和四个 CPU 线程。[运行器配置](.github/workflows/induction.yml)固定了模型和 llama.cpp 的校验和。

```bash
python -m pip install -r requirements.txt
docker build -t pl-repro reproduction
docker build -t patchloop-test .
python model_repair.py examples/paired --issue examples/paired/issue.txt --package public --paired --pytest-gate --out runs/model-demo
```

每次选择新的输出目录。默认模式让模型选择函数和行号，用带枚举的结构化输出限制编辑范围。若怀疑两个入口需要一起改，可以用 `--paired` 模式，按公开描述识别同名入口、配置读写者或继承方法。它根据模型的共同计划分别生成两个完整 Python 函数。定位和校验仍用人工编写的规则，代码生成未调用旧版的 AST 修复模板。

- 仅复制 Python 源码。在项目根目录指定一个可导入的模块或包。非纯 Python 依赖、数据文件、数据库和第三方服务需要额外环境准备。两个镜像都必须包含所需依赖。
- 模型只读代码副本。生成的脚本先过 AST 检查，再在非特权、断网、只读挂载、限制 CPU、内存和时长的容器运行。脚本和项目代码仍然不可信，请在隔离的开发机上使用，不要在宿主机直接执行生成的脚本。
- `probe-*.py.txt` 保存最后的模型测试，`report.json` 记录运行状态、模型用量和候选选择，`candidate.patch` 是原始候选。没有合格补丁时允许弃答。
- `--pytest-gate` 在独立副本运行项目 pytest。要求原有失败得到修复，旧的通过项不回退，测试列表保持一致。只有通过后才输出 `accepted.patch`。若恰好一个文件就能通过全部项目测试，验收输出只含该文件。原始补丁保留用于审查。这一步针对项目公开测试，不把官方基准反馈送回生成器。

## 如何解读基准结果

[第一批 60 题](https://github.com/violet389/patchloop/actions/runs/50288564228)与[第二批 20 题](https://github.com/violet389/patchloop/actions/runs/50289996838)均排除 Lite 全集和此前 48 题诊断组。只根据公开元数据与固定哈希抽样，覆盖 Django 52 题、SymPy 24 题、Requests 4 题。第二批加入可见行号约束和历史 collections 兼容层。两个版本样本不同，汇总仅表示本次覆盖情况。不能据此推算全部 500 题的表现，也无法排除预训练数据重叠。

[原始 80 题报告](results/model-blind.json)包括失败与未提交。先生成测试和候选，再冻结 JSONL 和 SHA-256，然后使用 SWE-bench Harness 5.0.2。独立的[测试质量核验](probe_audit.py)在整批预测冻结后才读取参考补丁，检查候选测试能否连续两次在基准版本失败、连续两次在参考修复后通过。断言和异常分别记录。只核验该包中已有 Python 文件上的可应用修改，排除不支持的变更。不以自测通过代替官方判定。

| 初次运行 | 60 题 | 20 题 |
| --- | ---: | ---: |
| 完成模型测试生成的任务 | 60 | 19 |
| 在原始代码稳定触发断言 | 7 | 4 |
| 参考修复核验通过的测试（断言 / 异常） | 7 / 4 | 0 / 0 |
| 提交补丁 | 8 | 3 |
| 官方工具判定解决 | 3 | 0 |

[7 题固定测试补试](https://github.com/violet389/patchloop/actions/runs/50292165492)沿用第一批中能稳定触发断言的脚本。2 份提交均未通过。与首轮分开统计。[3 题定向开发实验](https://github.com/violet389/patchloop/actions/runs/50288915873)使用已看过的问题开发双函数生成，单独记录。没有把这些重试或开发题作为新盲测任务。

### 补丁是否真的需要两个文件

[单文件对照工具](ablate_submission.py)从冻结 diff 提取每个文件的完整改动，不改一行代码，分别交给同一官方工具。

| 案例 | 完整补丁 | 仅第一个模块 | 仅第二个模块 |
| --- | --- | --- | --- |
| [Django 16569](https://github.com/violet389/patchloop/actions/runs/50291100708) | 通过 | formsets.py 通过 | models.py 未通过 |
| [Django 12143](https://github.com/violet389/patchloop/actions/runs/50291964094) | 通过 | options.py 通过 | resolvers.py 未通过 |

两个完整补丁都由模型生成。验收结果表明单文件已足够。特别是 16569 中第二个模块引入了重复条件。报告因此把“提交两个文件”与“必须同时修改两个文件”分开。第三个解决的案例 Django 16612 仅涉及一个文件。

## 复现口径

[抽样和执行入口](blind_batch.py)只读任务 ID、仓库、初始提交和公开问题。生成器看不到参考补丁、测试补丁或判定。要复跑初次版本，请使用提交 c2b3730 的 verified 模式、0307ed7 的 holdout 模式和 537efdb 的 paired 模式。使用当前 main 会包含后续改进。

```bash
python -m pip install -r requirements.txt duckdb==1.5.6
python -c "from pathlib import Path; from lite_full import population; from verified_pairs import tasks; population(Path('runs/data'),True); tasks(Path('runs/verified.parquet'),True)"
python induction_report.py --root runs/induced --out runs/checked-blind.json
```

核对历史结果时，需要配套证据包解压出的 runs/induced 目录。评分记录、逐题基准提交、冻结文件、测试脚本、单文件拆分和哈希须能相互匹配。原始 GitHub Actions 工件保留期 14 天。


## 独立核验与失败记录

第一批的 [11 个有效脚本](https://github.com/violet389/patchloop/actions/runs/50291833495)按题计数。第二批的[4 个稳定失败脚本](https://github.com/violet389/patchloop/actions/runs/50294091652)在参考版本上仍未转为通过。其余脚本可能因使用不支持的依赖、测试本身有误、旧接口的历史差异或复现环境不全而失败。未检查失败断言的语义等价性。测试能区分两个版本，不足以说明它覆盖了全部需求。

第二批中 django__django-13786 下载源码时超时，[单题重试](https://github.com/violet389/patchloop/actions/runs/50294303252)恢复了源码和推理，没有产出补丁。原始 80 题报告保留首次运行的错误，新版区分 checkout_error 和 inference_error。三道开发题的[兼容性复测](https://github.com/violet389/patchloop/actions/runs/50294376926)拦截了删除旧选项读取的提案，三题均弃答。此前由 AST 变换完成的案例不算本轮模型独立修复。

## Lite 全量评测流程

[逐题结果](results/induction.json)中，300 题解决 **18 题（6.00%）**，215 份补丁未通过，67 题弃答，未判定 0 份。上轮 17 个成功案例全部保留。新增 13 份提交中，12 份行级补丁未解决问题，1 份函数级补丁解决 sympy__sympy-20154。6 份双文件提交均未通过。这轮增量只有一个案例，无法据此判断函数级方法整体优于行级方法。

1. 从上一版 300 题的生成清单中选取 80 道弃答题，预先记录在 [lite-open.json](lite-open.json)。[首次生成](https://github.com/violet389/patchloop/actions/runs/50288582456)得到 6 份适用补丁，0 题通过。45 题尝试生成脚本，35 题因当前镜像不支持依赖，仅尝试静态修复。[脚本核验](https://github.com/violet389/patchloop/actions/runs/50295226541)确认 4 份断言与 2 份异常能区分原始版本和参考修复。
2. [第一组](https://github.com/violet389/patchloop/actions/runs/50293377517)与[第二组](https://github.com/violet389/patchloop/actions/runs/50294571955)固定初次非空候选，用可见行号枚举重新尝试剩余任务。第二组复用了已生成的脚本和上次拒绝原因。合计获得 12 份补丁，包含第一步的 6 份。
3. 首轮有 10 份脚本在基准版本两次断言失败。对当中未提交的 9 题尝试[完整函数生成](https://github.com/violet389/patchloop/actions/runs/50295712937)。入选条件是原脚本在修改后连续通过两次。sympy__sympy-20154 入选，模型在四处 yield 表达式中返回字典副本。sympy__sympy-21847 首次请求超时，冻结时没有该项工件，沿用原弃答。
4. [合并器](merge_predictions.py)只读预测和哈希，不读官方判定。上一版的 220 份补丁保持不变。函数级候选优先于行级补充。[本次全量复评](https://github.com/violet389/patchloop/actions/runs/50298056389)共 233 份提交，67 道弃答仍计入分母。评测在开发过程中多次使用此公开集合，不能把这个成绩当作首次盲测、等计算预算比较或官方排行榜提交。

### 重放一次从复现到修复的过程

在 sympy__sympy-20154 中，调用方把 `partitions(6, k=2)` 的结果保存为列表，原实现反复返回同一个可变字典，导致已经收集的分拆结果被后续迭代覆盖。模型生成的测试检查四个分拆结果，函数级补丁在四处输出字典副本。该补丁通过官方 Harness。[独立重放](https://github.com/violet389/patchloop/actions/runs/50299949815)使用[固定脚本和补丁](results/replay-case.json)，原版两次断言失败，修改后两次通过。

以下命令在仓库根目录运行，需要 Git、Docker 和网络下载指定源码。重放使用冻结的模型输出，不需要模型服务。

```bash
python -m pip install -r requirements.txt
docker build -t pl-repro reproduction
python replay_case.py
```

### 从配套证据包复核

将证据包解压到源码根目录。先按上文准备校验和固定的数据集。在仓库根目录执行以下命令。它们不调用模型，也不执行工件中的生成脚本。

```bash
python induction_report.py --root runs/induced --extension 50298056389 --out runs/rechecked.json
python -c "from pathlib import Path; assert Path('runs/rechecked.json').read_bytes() == Path('results/induction.json').read_bytes()"
```

验证包括重新计算 300 份选择记录及分片摘要、重建原始 Harness 判定、核对已保留的提交、对照脚本和补丁哈希，以及拆分两个双文件成功案例。没有把测试通过的候选逆向拼成一个分数。
