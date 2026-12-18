# 自主仓库修复

[代码导航](explorer.py) · [模型决策循环](autonomous.py) · [多文件检查](changes.py) · [独立验收](validation_gate.py) · [全量实验](.github/workflows/autonomous.yml)

## 给本地项目生成可审查的补丁

使用 Python 3.12 和 Git，在项目根目录安装 `python -m pip install -r requirements.txt`。推理使用本机 llama.cpp 的回环地址，不读取付费模型的密钥。公开实验固定了 [Qwen2.5-Coder-1.5B-Instruct 的 GGUF 权重](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/tree/f86cb2c1fa58255f8052cc32aeede1b7482d4361) 和 [llama.cpp b13435](https://github.com/ggml-org/llama.cpp/releases/tag/b13435)。下载路径与 SHA-256 在工作流中。使用自行下载并核验的模型启动服务，另开一个终端运行修复器。

```bash
llama-server --host 127.0.0.1 --port 8089 -m runs/model.gguf -c 4096 -np 1 -t 3 --no-webui
```

```bash
python autonomous.py --root examples/callbacks --issue "Registry.register should accept one callback or a list, ignoring non-callable elements." --steps 6 --budget 1800
```

`runs/agent/trace.json` 保存读取位置、动作、拒绝原因和模型用量。`proposal.patch` 只在候选通过门槛后才有内容。模型可能选择停止或提不出有效改动。命令不写入目标仓库。使用自己控制的回环服务，传输内容包含题面和部分项目代码。

如需真正执行回归，先构建 Docker 镜像并添加 `--verify`。对于独立验收，将额外的 pytest 用例放在项目目录之外，用 `--validation` 指定目录。当前基础镜像仅带 pytest，复杂项目需准备与其依赖相符的镜像。内置示例如下。

```bash
docker build -t patchloop-test .
python autonomous.py --root examples/billing --issue "Correct invoice totals for all supported inputs" --validation validation/billing --steps 8 --budget 2400
```

- `applicable` 表示语法、契约、锚点和补丁可应用性校验通过。
- `regression_passed` 表示复现了原始失败，修复后既有用例全部通过。若指定独立套件，也要求其通过。仍需人工审查补丁行为。
- `abstained` 表示没有返回合格补丁。未提交候选也计入全样本分母。

## 带依赖规划的 Docker 演示

```bash
python autonomous.py --verify --plan --alternatives --steps 9 --root examples/inventory --issue "Ledger.reserve rejects a request for exactly the remaining stock. Reject nonpositive quantities and avoid overselling." --output runs/inventory
python autonomous.py --alternatives --steps 9 --validation validation/billing --root examples/billing --issue "Charge setup once and bill the unit price for every seat." --output runs/billing
```

`--plan` 从当前可见窗口的 AST 中提取最多 6 个可定位的被调用函数，模型选择追踪一个或直接编辑。`--alternatives` 仅用于开启 Docker 的验证模式。模型提出的修改被拒绝后，系统可以使用已有运算符集合构造至多 8 个尚未尝试的局部替换，模型选择一项再交给 Docker 测试。该能力适用于边界条件和算术错误，无法覆盖任意业务逻辑。两个参数都未用于下方的 300 题实验。

## 组合两份不完整的修改

```bash
python autonomous.py --compose --alternatives --validation validation/orders --steps 12 --root examples/orders --issue "An order can use every available unit but cannot exceed stock. The line total should charge the unit price for every unit." --output runs/orders
```

`--compose` 会先运行 Docker 基线。若一份候选只修好一部分公开失败用例，且已修复的用例集合严格扩大，没有新增失败、用例缺失或跳过，才将该候选的编辑保留在内存中。下轮把保留的编辑和新修改一起应用到干净快照，重跑回归。部分通过不能导出补丁。只有所有公开测试和指定的独立验收套件都通过才返回结果。遇到复杂依赖，贪心保留的修改可能限制后续搜索，模型可选择 discard 放弃。

### 实际演示记录

三组演示均使用公开的合成项目和量化代码模型。[模型操作记录](results/docker-demo.json) 保留早期未生成有效补丁的演示和后续迭代。[最终 Docker 运行](https://github.com/violet389/patchloop/actions/runs/50225768802) 的结果如下。

| 项目 | 检查结果 | 修改内容 |
| --- | --- | --- |
| 库存 | 模型从 ledger.py 选择 can_reserve，跟踪到 availability.py，回归通过 | [补丁](results/inventory.diff.txt) |
| 计费 | 公开回归与独立验收通过 | [补丁](results/billing.diff.txt) |
| 订单 | 保留库存修复后进一步修正单价计算，两个文件一起通过回归与独立验收 | [补丁](results/orders.diff.txt) |

这三组最终演示使用模型从局部运算符候选中选择修改。早期订单补丁虽然通过测试，却在 return 后留下旧代码。新增检查会拒绝同一语句块中直接终止语句之后新出现的不可达语句，不覆盖全部控制流。实际补丁可通过 `git apply --check` 在相应示例目录单独校验。

## 工具、观察和重试

1. 先扫描 Python 源文件，按栈帧、文件路径、局部代码、标识符稀有度与标题排序。此路径使用轻量检索，不需要 BGE。旧版 Tree-sitter 和 BGE 实验仍可从 [repository.py](repository.py) 复现。
2. 模型可以按新关键词搜索、按文件编号和行号继续读取、跟随导入别名查询函数或类定义。模型没有 shell、网络和任意路径读取工具。每轮最多保留最近三个文件的窗口，代码片段限 4400 字符。字符限制与推理模型实际 Token 计数分别记录。
3. 只能在已展示范围上编辑。原始行号转换成唯一文本锚点，同一候选允许最多 4 个文件、12 处编辑。拒绝改动测试、签名变化、越界、重叠、重复补丁和仅改变排版的候选。本机命令支持 `stage` 暂存局部修改，滚动窗口后仍可继续编辑，再用 `commit` 一并送审或 `discard` 放弃暂存。该动作不会执行 Git 提交。
4. 开启验证后，测试在无网络、只读挂载的独立容器中运行。公开回归失败会提供有限的失败信息。本机版本会从公开堆栈提取位置，使用行差异把候选版本的报错行映射回原始文件，再打开对应窗口。独立验收失败只反馈拒绝信号。候选工作副本随即丢弃，下轮以原始基线重试。容器隔离不能替代对不可信项目的安全审查。
5. 运行 `python -m pytest tests/test_autonomous.py tests/test_staged.py -q` 检查协议。设置 `PATCHLOOP_DOCKER_TEST=1` 后会实际构建镜像并验证一个两文件案例。该测试用脚本固定模型回复，第一份修改只满足公开用例，被独立验收拦截。第二份跟随导入关系修改两个文件，通过回归与独立验收。

## 复现 300 题实验

首轮固定生成提交 [fa3239f](https://github.com/violet389/patchloop/tree/fa3239fb46a6ceeae649378e52921b9d434f5ac5)，第二轮固定为 [344ed75](https://github.com/violet389/patchloop/tree/344ed75b60b64982daa1fb88dfce76340dff1e7a)。两个全量实验都未启用本机暂存、公开测试反馈和独立验收。第二轮使用可见行号约束、源码原始换行、语法错误反馈和连续拒绝后的备选文件读取。多个因素同时变化，无法单独归因。生成仅使用问题、题号、仓库名、基线提交及库的 Python 源文件。没有使用手写修复模板、参考补丁或测试补丁。每题最多 3 次模型动作、600 个生成 Token，每次最多 384 个。每组先冻结预测再运行 [SWE-bench 官方 Harness](https://www.swebench.com/SWE-bench/guides/evaluation/)。官方测试结果不参与模型重试。

两个提交都按题号顺序分为 15 组，每组 20 题。首轮的评分命令需使用移除旧参数后的 official.py。旧提交只用于重现生成过程。要重现第二轮，请使用 344ed75 的生成脚本。

在 Linux 上使用上面的 llama-server，另安装 `python -m pip install -r requirements-bench.txt`。下列命令复现第 0 组，将 0 替换为 0 到 14 的分组编号可分别运行全部组。每题最多参与一个分组。需要预留 Docker 镜像空间，不能对空预测文件运行评分。

```bash
python lite_full.py --shard 0 --output runs/shard0 --download
python -m venv .venv-eval
.venv-eval/bin/python -m pip install swebench==5.0.2
.venv-eval/bin/python official.py --folder runs/shard0 --run local-shard0-01 --workers 2
```

可以在工作流产物保留期内下载全量运行的 15 组预测与判定。先使用 `python -m pip install -r requirements-bench.txt`，再从项目根目录运行下面的命令。若之前未缓存公开数据集，第一条 Python 命令会下载校验。

```bash
gh run download 50221767866 -p 'frozen-predictions-*' -D runs/official-50221767866
gh run download 50223205611 -p 'autonomous-evidence-*' -D runs/official-50221767866
gh run download 50223368723 -D runs/official-50223368723
gh run download 50226221466 -p 'autonomous-evidence-*' -D runs/timeout-replay
python -c "from pathlib import Path; from swe_lite import dataset; dataset(Path('runs/data'), True)"
python lite_report.py runs/official-50221767866 --run 50221767866 --out runs/first.json
python lite_report.py runs/official-50223368723 --replay runs/timeout-replay --run 50223368723 --out runs/second.json
```

首轮的生成工作流中调用评分工具时携带了 5.0.2 未接受的缓存参数。移除该选项后，[复评任务](https://github.com/violet389/patchloop/actions/runs/50223205611) 只下载首轮已冻结的文件并评分，未重新推理。第二轮重新生成预测并评分。其中 `sympy__sympy-11870` 首次评分超时，[单题复评](https://github.com/violet389/patchloop/actions/runs/50226221466) 沿用同一份预测并将时限延长至 1500 秒，最终判定未解决。合并后，102 份非空预测均有判定。原始工件在 GitHub 上保留 14 天，仓库长期保留逐题统计和摘要。哈希便于核对同一轮工件，重新运行模型可能受不同 CPU 环境影响。

评分脚本核对题号、基线版本、预测文件以及每份补丁的哈希。完成核验后才读取参考补丁的路径，统计定位命中。公开开发样本 13 题和试跑样本 2 题另行标记。其余 285 题仍可能受到基础模型预训练数据影响。第二轮的改动考虑了首轮全量结果，不能视为独立盲测。生成错误、弃答和官方工具未能评分的非空预测分开统计。全量成功率只有在无生成错误且所有非空预测评分完毕时才给出。结果属于自行运行的评测，未向排行榜提交。
