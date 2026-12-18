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
