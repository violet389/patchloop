# 跨文件修复评测协议

主结果采用新生成器对全部 300 个 Lite 实例独立推理，每题最多一次提交。模型只能看到题面和基线源码，不读取以往的预测、评分或参考答案。使用原有 7B 量化模型和官方 Harness 5.0.2，最多两次追加导航、一个定位计划和两阶段编辑，每阶段最多两次尝试，合计最多生成 1120 Token。没有合格预测也计入全量分母。

第二阶段可选。模型看到首个修改后再尝试补充关联实现。静态检查包括作用域、函数签名、语法、编辑范围与补丁应用。若第二阶段失败，则撤回该阶段，保留单独通过静态检查的第一份候选。生成环节不执行官方测试，不将通过静态检查视为已解决。每组先冻结全部预测，再启动该组的官方评分。

另行记录一种固定的增量部署策略，用于已有候选缓存的场景。上轮若有非空预测则原样沿用，否则采用本轮新生成的补丁。选择规则不读取判定，按相同版本与补丁哈希复用已有评分。该派生指标与新生成器独立成绩分开呈现，不将两个版本的通过题直接取并集。

## Lite 全量报告

[固定生成版本 54970be](https://github.com/violet389/patchloop/tree/54970be) 在 [15 个分组](https://github.com/violet389/patchloop/actions/runs/50242779403)运行，每组 20 题。使用 Qwen2.5-Coder-7B-Instruct Q4_K_M 和 llama.cpp b13435。各组计算相互独立，单题官方测试时限为 1200 秒。题目和前轮开发经验影响了设计，结果属于公开自评，未提交排行榜。

[逐题报告](results/fourth-pass.json)中 15 题解决，158 题未解决，127 题弃答，没有生成故障或未评分的非空预测。按全部题目计算，解决率由 4% 升至 5%。两轮均解决 8 题，新增 7 题，未保留 4 题。总输入和生成 Token 分别为 1,060,358 和 67,989。提示、导航、编辑方式和预算同时改变，不能把提升单独归因于某一项。

| 环节 | 题数 | 实际结果 |
| --- | ---: | --- |
| 两次追加读取 | 258 | 同文件的不同位置也可被读取 |
| 跨文件读取 | 259 | 命中目标文件的总题数持平，新增命中与丢失命中各 16 题 |
| 原生 Python 函数生成 | 138 | 58 份最终补丁保留这种修改，其中 6 份解决 |
| 计划组合 | 44 | 第一阶段通过静态检查后才继续 |
| 尝试第二阶段 | 22 | 8 份组合成功，14 份回滚到主补丁 |
| 组合补丁通过官方测试 | 1 | 同一文件内的两处修改，4 份跨文件候选均未通过 |

`pytest-dev__pytest-5227` 的两处修改均落在 `src/_pytest/logging.py`。其中一处把按级别选择的格式改为固定默认值，可能影响自定义格式和级别样式。该候选通过官方用例，仍需人工复核，归档中保留原始预测。

[按已冻结规则计算的缓存结果](results/cache-estimate.json)沿用上轮 138 份候选，用新预测填补 82 道原弃答题，其余 80 题仍弃答。按相同版本和补丁的评分复算，共解决 16 题，其中旧预测解决 12 题，新预测补充 4 题。没有为该组合重新运行容器，不把 16 题计作本轮成绩。

## 独立的文件定位与双文件评测

[Lite 官方筛选规则](https://www.swebench.com/lite)排除了跨文件参考补丁。校验本地快照也发现每个参考补丁均只涉及一个文件。为验证跨文件能力，按文件头从 [Verified 固定版本](https://huggingface.co/datasets/SWE-bench/SWE-bench_Verified/tree/78f471bf655a3137b2e8a75af1501690ec009ec3) 选出修改两个已有同路径 Python 文件的全部 48 题，仅保存[题号](verified-ids.json)。模型知道任务需要关注跨模块协作，不接收参考路径、补丁或测试。这个诊断子集无法代表 Verified 的全部 500 题。

[单独进行的文件定位对照](https://github.com/violet389/patchloop/actions/runs/50252548362)在原 Lite 300 题上重新检索，冻结排序后再读取参考文件名。按 AST 校验符号归属后，首文件命中从 150 降至 144，前三从 201 升至 206，前六从 228 升至 231。[详细结果](results/symbol-route.json)显示首位改善 15 题、退化 21 题。因此双文件实验保留原首位，补充符号候选。报告中 paths 和 top 指标保留原始检索，reads 记录实际阅读。

| Verified 双文件任务 | [关联探索](results/verified-pairs.json) | [多处编辑](results/verified-sites.json) |
| --- | ---: | ---: |
| 读到两个参考文件 | 9 | 11 |
| 产生可应用补丁 | 17 | 19 |
| 实际修改两个文件 | 4 | 0 |
| 修改两个参考文件 | 2 | 0 |
| 解决题数 | 1 | 1 |
| 实际双文件补丁通过 | 0 | 0 |

[关联探索](https://github.com/violet389/patchloop/actions/runs/50254761659) 使用原生函数生成及片段回退。[后续多处编辑对照](https://github.com/violet389/patchloop/actions/runs/50258994258)针对首轮发现的局限，每个模块最多修改六行原始位置，使用更宽的源代码窗口。第二轮的 19 次补充修改均未通过静态门槛，涉及无有效改动、语法、未定义名称或格式错误。两轮只有 `django__django-12155` 通过，均为单文件修改。多处编辑保留为可选模式，两轮不合并计分。

## 复现命令

在项目根目录使用 Python 3.12 和 Git。权重校验与本机模型服务启动方式见 [GUIDED.md](GUIDED.md)。本机命令返回尚待审核的补丁，原项目保持不变。模型通过本机回环接口接收题面和源码。官方评分在 Linux Docker 中独立进行。

```bash
python -m pip install -r requirements.txt duckdb==1.5.6
python -m pytest tests/test_staged_lite.py -q
python staged.py --root examples/catalog --issue "Normalize identifiers on import and export while preserving colons in names" --output runs/check
python staged.py --sites --root examples/catalog --issue "Normalize identifiers on import and export while preserving colons in names" --output runs/check-sites
python lite_full.py --shard 0 --limit 2 --download --staged
```

[Lite 工作流](.github/workflows/staged.yml)选择 full，[Verified 工作流](.github/workflows/verified.yml)分别关闭和开启 sites。复算结果时使用最新汇总脚本。GitHub 工件保留 14 天。如使用配套证据包，将其解压到 runs 目录并跳过 gh 下载，仍需校验数据集。

```bash
python -c "from pathlib import Path; from lite_full import population; from verified_pairs import dataset; population(Path('runs/data'),True); dataset(Path('runs/verified.parquet'),True)"
gh run download 50230601365 -D runs/guided-full
gh run download 50242779403 -D runs/staged-full
gh run download 50252548362 -D runs/symbol-check
gh run download 50254761659 -D runs/verified-full
gh run download 50258994258 -D runs/verified-sites
python lite_report.py runs/staged-full --run 50242779403 --out runs/fourth.json
python compare_lite.py results/third-pass.json runs/fourth.json
python cached_lite.py runs/guided-full runs/staged-full
python route_report.py runs/symbol-check
python verified_report.py runs/verified-full --run 50254761659 --out runs/first-linked.json
python verified_report.py runs/verified-sites --run 50258994258 --sites --out runs/second-linked.json
```
