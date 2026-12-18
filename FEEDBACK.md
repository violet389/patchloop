# 跨文件修复与评测复核

## 从自己的项目开始

以下示例需要 Git、Docker 和安装了 requirements.txt 的 Python。请从仓库根目录执行。每次使用新的输出目录。

```bash
docker build -t patchloop-test .
python repair_pair.py examples/paired --issue examples/paired/issue.txt --out runs/demo-pair
git apply --stat runs/demo-pair/candidate.patch
```

[命令行入口](repair_pair.py)只复制 Python 文件。将示例目录换成自有项目时，公开测试需能在 patchloop-test 镜像内用 pytest 直接运行。项目如果需要额外依赖，请先在该镜像中安装。含跳过用例、测试收集错误、重复或消失的测试 ID 时，流程拒绝据此认定补丁通过。不会写回原项目。

默认只尝试 AST 候选。加上 `--model` 可接入本机 127.0.0.1:8089 的 llama.cpp。参考 [CI 配置](.github/workflows/diagnostic.yml) 中固定的 Qwen2.5-Coder-7B-Instruct Q4_K_M 权重与校验和。模型会看到问题、两个函数、公开测试名及失败状态。请勿把独立验收题放进公开测试目录。

## 比较两个文件的贡献

1. [定位与生成](contracts.py)从描述和源码匹配同名入口、配置键读写者、基类与重写方法。每个文件最多选一个函数。模型按行生成局部编辑，AST 路径尝试可选参数、别名迁移和空值约定。这里的提示、规则和 Django 开发用例根据已读的公开问题设计，覆盖范围有限。
2. [静态检查](changes.py)在原始版本上核对锚点、编译、签名与可应用性。明确的可选参数请求只允许指定末尾参数新增 None 默认值。[组合器](feedback.py)再检查行为变化、未绑定名称和键迁移。检查不能证明任意两个模块在语义上等价。
3. 先跑原始版本，再单独跑每个模块。单独修改可以暂时没有修好任何失败项，但不得破坏原来通过的检查。单个模块如果已全绿，就不附加第二个模块。组合后要求全部通过。失败时模型最多再试一轮，输入包含上一轮的公开检查反馈。合格组合按变动行数、补丁长度和来源标识排序。
4. `evidence.json` 中的 `failures_if_omitted` 给出撤去某一文件后失败的检查。它度量这组开发检查下的必要性。SWE-bench 只对冻结后的完整补丁评分，未对单文件消融单独评分。

## 两条独立的评测路径

### Verified 定向开发

从先前的 48 题诊断集挑出 3 道公开 Django 问题开发和验证。仅向生成器提供问题、基准版本源码及[自行编写的检查](diagnostics/django_probes.py)。数据库检查用 PyMySQL 兼容层或模拟子进程，不连接真实数据库。候选在断网只读容器运行，随后上传冻结预测，再用独立环境中的 swebench 5.0.2 评分。未执行全部 500 题，不能据此推算总体成功率。

| 版本 | 运行 | 目的 |
| --- | --- | --- |
| 7319dba | [第一轮](https://github.com/violet389/patchloop/actions/runs/50283966073) | 检查新旧参数兼容，发现单文件必须先修复一项的限制 |
| c00c2c7 | [第二轮](https://github.com/violet389/patchloop/actions/runs/50284294980) | 允许中间步骤尚无独立收益，比较撤掉各文件的影响 |
| 31257fe | [第三轮](https://github.com/violet389/patchloop/actions/runs/50284810558) | 仅重跑空映射与 None 的生产者和消费者案例 |

每个任务取最后一次开发运行，保留全部历史。重复解决同一题只计一次。在 GitHub Actions 手动启动 Public contract probes and Verified grading，选择 all 可按当前代码重跑三题。CPU 推理和远端镜像可用性会影响复现。

| 任务 | 开发检查通过项（原始 → 组合） | 撤掉第一个文件时失败项 | 撤掉第二个文件时失败项 | 官方判定 |
| --- | --- | --- | --- | --- |
| django__django-14376 | 3/6 → 6/6 | mysql/base.py 2 项 | mysql/client.py 1 项 | resolved |
| django__django-15103 | 4/8 → 8/8 | defaultfilters.py 1 项 | html.py 4 项 | resolved |
| django__django-14315 | 3/5 → 5/5 | base/client.py 1 项 | postgresql/client.py 1 项 | unresolved |

三个最终组合均来自 AST 变换。真实模型生成的候选未入选。MySQL 案例中，直接替换客户端配置键会使旧键读取检查失败，保留旧键回退的组合通过。模板案例中，只改入口仍然无法得到预期输出，允许这一步进入组合后才通过。环境变量案例说明开发检查的覆盖有限，现有结果只能确认组合未通过官方验收，无法据此确定具体失败断言。

### Lite 全量组合评测

[组合选择器](portfolio.py)重新校验两组已冻结的 7B 预测、任务顺序、基准提交和哈希。仅根据补丁本身给空改动、占位代码和过长修改加罚分。同分优先分阶段版本。策略设计时已知两次历史实验的总体表现，选择器没有接收逐题判定或官方测试。这是复用既有推理的开发实验，不能按单轮模型预算解释。

- [分阶段候选](https://github.com/violet389/patchloop/actions/runs/50242779403)和[引导候选](https://github.com/violet389/patchloop/actions/runs/50230601365)各覆盖 300 个相同基准版本。91 题有两份候选，129 题仅一份，80 题均弃答。
- [重新评分](https://github.com/violet389/patchloop/actions/runs/50281745612)的 15 个分片中，3 条记录缺少可靠判定，工作流因此显示失败。[分片 4](https://github.com/violet389/patchloop/actions/runs/50283965666)、[分片 13](https://github.com/violet389/patchloop/actions/runs/50283957532) 和[分片 14](https://github.com/violet389/patchloop/actions/runs/50284335985) 各补评 1 条。复核时验证原始分片、重试子集的哈希和此前所有有效判定。
- 220 条提交全部完成评分。17 题解决，203 题未解决。按 300 题计算为 5.67%。增加的 django__django-15814 和 django__django-16139 都来自分阶段版本曾弃答的题。没有证据表明静态打分本身带来了这两题的增益。Lite 的 6 份多文件补丁均未解决任务。

## 离线核对结果

[报告](results/feedback.json)保留逐题状态、补丁 SHA-256、模型调用统计、开发检查和消融记录。GitHub Actions 工件保留期为 14 天。已有证据包的用户可解压后直接使用 runs 目录，原始数据集另行下载。以下命令不执行模型推理。

```bash
python -m pip install -r requirements.txt duckdb==1.5.6
python -c "from pathlib import Path; from lite_full import population; from verified_pairs import tasks; population(Path('runs/data'),True); tasks(Path('runs/verified.parquet'),True)"
python feedback_report.py --runs runs --out runs/checked.json
python -c "from pathlib import Path; assert Path('runs/checked.json').read_bytes()==Path('results/feedback.json').read_bytes()"
```

从 Actions 恢复时用 `gh run download RUN_ID -D runs/目录名`。依次把分阶段和引导两组冻结预测放在 staged-full 与 guided-full，把全量重评放在 portfolio-full，三次补评分片放在同一个 portfolio-replay，三次 Verified 实验依次放在 diag-1、diag-2、diag-3。保留工件子目录。报告工具按原始 Harness JSON 核对结论，并将双文件 diff 拆成两个单文件 diff，逐个匹配实际执行记录的哈希。
