# 7B 模型驱动的跨文件修复

[修复器](guided.py) · [协议测试](tests/test_guided.py) · [只读工作流](.github/workflows/guided.yml) · [1.5B 的两轮基线](AUTONOMOUS.md)

## 使用方式

使用 Python 3.12 和 Git。在项目根目录安装依赖，将 [Qwen2.5-Coder-7B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/blob/13fb94bfda8c8cf22497dc57b78f391a9acb426a/qwen2.5-coder-7b-instruct-q4_k_m.gguf) 放在 `runs/model.gguf`。工作流固定了该文件和 [llama.cpp b13435](https://github.com/ggml-org/llama.cpp/releases/tag/b13435) 的 SHA-256。推理连接到用户控制的本机回环接口，请勿将敏感项目发送给不受信任的服务。

```bash
python -m pip install -r requirements.txt
python -m pytest tests/test_guided.py -q
llama-server --host 127.0.0.1 --port 8089 -m runs/model.gguf -c 8192 -np 1 -t 4 --no-webui
```

另开终端，在干净副本上执行。去掉 `--validation` 且不传 `--verify` 时只生成静态检查通过的候选。验证模式需要 Docker 和能运行目标项目的测试镜像。示例镜像仅适配自包含 pytest 项目。

```bash
docker build -t patchloop-test .
python guided.py --steps 6 --budget 1600 --validation validation/orders --root examples/orders --issue 'An order can use every available unit but cannot exceed stock. The line total should charge the unit price for every unit.' --output runs/orders
python guided.py --native --hops 3 --steps 7 --budget 1800 --validation validation/catalog --root examples/catalog --issue 'In catalog.py both export_record and import_record must normalize the SKU by stripping surrounding whitespace and applying Unicode case folding. The wire format is SKU:name. A name may contain any number of colons, spaces, or be empty. Preserve it verbatim. Reject rows lacking the separator with ValueError.' --output runs/catalog
```

输出目录中的 `trace.json` 记录读取来源、拒绝原因、候选摘要、测试结果和模型用量。`proposal.patch` 仅在达到当前模式的检查要求后写入非空内容。请人工检查语义再决定是否应用。工作副本不会回写源仓库。

## 从定位到验收

1. 首个窗口由词项、栈帧和路径排序选择，单独标为 `initial`。模型可以检索标识符，也能从路径匹配、符号定义和 AST 调用目标中选择实现，或直接结束探索。模型没有命令执行权限。
2. 用 `--hops 0..3` 限制模型追加读取的次数。多跳模式根据新窗口重建候选，有可追踪调用或已有搜索反馈时，优先限定到实际位置并保留提前结束选项。编辑阶段不再消耗轮次搜索。
3. 模型按文件名输出修改前后的原文，最多一次提出六处修改。每处必须能在已读窗口唯一定位。系统检查重叠、签名、语法、不可达语句、行为变化及 `git apply --check`。最多修改四个源文件。任一文件不合格则整份拒绝。
4. 验证模式在公开测试没有回归、遗漏或跳过，且修好的失败用例集合严格扩大时，可以暂时锁定已改文件，集中修改剩余模块。每次将全部编辑应用到原始快照复测。独立验收不向模型提供用例内容。部分通过不能导出最终补丁。文件级锁定可能使仍需修改同一文件的任务更难修复。
5. `--functions` 支持返回带签名的函数体。若使用 `--native` 且函数名唯一，模型可直接返回 Python 定义。解析器只处理已读、完整、唯一定位的函数，检查名称、参数和返回类型，仅替换原有实现。拒绝顶层执行语句、新装饰器和越界函数。原生模式可通过题面词语匹配内置类型的方法文档。多文件验证时优先试改被调用实现，重试可扩大范围。验证失败后按固定种子适度增加采样温度。
6. 合成演示使用真实模型。没有手写问题模板或候选运算符列表。离线协议测试使用脚本模拟模型动作，两类证据分开记录。

## SWE-bench Lite 评测边界

[全量工作流](https://github.com/violet389/patchloop/actions/runs/50230601365) 使用 [39895a8](https://github.com/violet389/patchloop/tree/39895a8) 的生成器，15 组，每组 20 题。每题最多三次模型动作、720 个生成 Token。首次排序后模型有一次机会主动选位置、直接搜索或结束探索。随后预留两次修改机会，成功生成可应用补丁即冻结。**本轮全量实验没有使用后续的多跳规划和测试驱动的分步组合。**

生成器只读取公开题面、题号、仓库名、基线提交和生产 Python 源码。没有向模型提供参考补丁、评测测试或历史成绩。只给非空补丁启动 [SWE-bench 官方 Harness](https://www.swebench.com/SWE-bench/guides/evaluation/) 5.0.2，弃答计入全体 300 题分母。初次评分的单题测试时限为 1200 秒。评测过程中不使用官方测试结果再生成预测。模型版本、提示、动作协议、Token 预算和评分时限有变化，无法将差异单独归因给模型。使用了先前开发集和试跑反馈，结果属于公开数据上的自评，未提交排行榜。

在 GitHub 仓库的 Actions 页面手动运行 Guided 7B SWE-bench Lite，`scope=full` 运行全量，`demo` 和 `catalog` 分别跑合成演示。`smoke` 执行订单示例和两题生成检查。需要复刻本轮生成策略时请使用上文的固定提交。工件在 GitHub 保留 14 天。不同 CPU 下推理结果可能有差异。

```bash
python -m pip install duckdb==1.5.6
python -c "from pathlib import Path; from lite_full import population; population(Path('runs/data'), True)"
gh run download 50230601365 -D runs/guided-full
python lite_report.py runs/guided-full --run 50230601365 --out runs/third.json
python compare_lite.py results/second-pass.json runs/third.json
```

[汇总脚本](lite_report.py) 先检查每题版本、提交清单、完整补丁哈希、原始读取来源及判定覆盖，再读取参考文件路径。每题可能触发多种动作，读取类型按题计数。`read_hit` 仅表示至少一个读过的文件与参考修改重合。`multi_file` 统计修改多个文件的候选，只有 `multi_file_resolved` 统计这些候选通过官方测试的数量。[配对比较](compare_lite.py) 检查相同的 300 个基线，分别报告新增解决、未保留的解决和两轮均通过的题号。

## 运行证据与已知限制

[全量逐题报告](results/third-pass.json) 与 [逐题配对比较](results/guided-pairs.json) 显示，300 题中模型发起了 247 次有效搜索、6 次调用目标跳转、3 次其他文件位置读取、3 次定义读取。实际命中参考修改文件的题数由 170 变为 188，新增 25 题，损失 7 题。12 道解决题中 11 道有额外导航，不能据此推断导航的因果收益。138 份非空补丁中 12 份解决、126 份未解决，另有 162 题没有合格补丁。未提交题目的重试记录里，原文匹配不唯一或找不到原文是最常见的失败原因。一题可多次失败。

三份跨文件候选都来自 SymPy，分别为 `sympy__sympy-11897`、`sympy__sympy-13915`、`sympy__sympy-21055`，均未通过官方验收。排除开发和试跑使用的 15 题后，剩余 285 题解决 12 题。以上统计均未合并不同轮次的最佳补丁。

以下是两项单独开发的合成项目，逐次迭代经过多次试跑。完整的[运行轨迹、失败记录和最终补丁](results/guided-demos.json)按运行编号区分版本。

- [订单](https://github.com/violet389/patchloop/actions/runs/50231052260) 在 [f4621a8](https://github.com/violet389/patchloop/tree/f4621a8) 上先搜索定价文件。第一份补丁修复了一个失败用例，保留后再修改库存边界，两处修改共同通过公开测试和独立验收。
- [目录](https://github.com/violet389/patchloop/actions/runs/50240314237) 在 [15c78f5](https://github.com/violet389/patchloop/tree/15c78f5) 上从入口追踪两个被调用函数。模型分别修改读写模块，对商品编码去除两端空白并进行 Unicode 大小写折叠，名称只在第一个冒号处分隔，缺少分隔符会报错。两套测试均通过。
- 目录案例的旧验收程序通过终端摘要解析测试 ID，参数中含有空格、连字符、空格时会误判测试缺失。[修正前的首次候选](https://github.com/violet389/patchloop/actions/runs/50239008171) 和修正后通过的候选哈希相同，以 `f33a99b3` 开头。现已通过 pytest 钩子记录原始 ID，并加入[回归测试](tests/test_nodeids.py)。验收用例未改动。旧运行中的拒绝记录保持原样，不能由该错误反推所有被拒候选均正确。该修正不影响独立运行的 SWE-bench Harness。
