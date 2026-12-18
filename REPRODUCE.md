# PatchLoop 复现与结果边界

## 先运行一次完整修复

使用 Python 3.10 或 3.12 的隔离环境。BGE 下载脚本校验固定版本的两个文件。已下载相同模型时可以直接指定原目录。

```bash
python -m pip install -r requirements.txt -r requirements-bench.txt
python code_index.py runs/bge
python patchloop.py examples/billing --issue "Fix invoice." --local-demo --team --plan --index-dir runs/bge --code-tokens 2048 --validation-dir validation/billing --memory runs/history.sqlite
python -m pytest -q
```

首次运行使用空经验库。在 runs 下查看 trace.json、review.md 和验证通过后生成的 candidate.patch。重复运行可观察同一任务的经验复用，所有候选仍须通过测试。真实 Docker 验证需要先执行 `docker build -t patchloop-test .`，再去掉 --local-demo。CI 的 [容器测试](tests/test_production.py) 会运行独立验收与回滚。已安装 Docker 的本地环境可设置 PATCHLOOP_DOCKER_TEST=1。

## 执行路径

1. [代码索引](code_index.py)解析 Python 源文件。Tree-sitter 定义起始行与 AST 对齐，静态调用图只连唯一名称的直接调用和 self、cls 方法。堆栈路径与行号、符号、词项和 BGE 共同排序，再选邻接函数。最多五个完整函数，按 BGE 分词器计算路径和代码长度。通用中文 BGE 对英文代码的适用性还需更多验证。
2. [Planner](planner.py)选择普通算子、扩展算子、候选探测、聚焦或停止。LangGraph 将计划分成定位、编辑、评审、执行和反思。每轮读取工具观察再规划，记录动作与依据。代码中的 ReAct 体现为行动与环境反馈循环。
3. Coder 使用 [候选生成器](engine.py) 和 [扩展变换](structural.py)，[评审图](team.py)并行收集定位与契约提名，Reviewer 只能选择提名或弃权。Tester 只接收临时目录和测试配置。验收文件在单独快照中运行，反馈仅含是否通过及计数。四个角色由程序模块承担，离线实验没有调用四个大模型。
4. [反思模块](reflection.py)区分新增回归、测试丢失、无法泛化及执行异常。公开示例同时符合多个公式时，独立验收失败后先检查其他兼容候选。每轮失败后恢复试验目录中被改动的源文件，核对字节。下一轮重新复制基线。可选 SQLite 经验库按源码、问题与验收内容的摘要隔离，保存失败编辑摘要与成功偏好 30 天，不存验收代码。

## 两类评测分开复现

### 内置回归

`python paired.py runs/bge` 在六个受信教学案例上使用同一轮次上限，禁用模型调用。仅计费案例启用额外验收。平均轮次含失败案例。Token 是每题各轮选入的代码量，未包含模板与模型生成。[逐例结果](paired-results.json)

| 配置 | 通过数 | 平均轮次 | 平均代码 Token |
| --- | ---: | ---: | ---: |
| 完整 | 6/6 | 1.17 | 82.17 |
| 仅词项定位 | 6/6 | 1.17 | 82.17 |
| 保留规划，单候选决策 | 4/6 | 1.83 | 177.17 |
| 不使用反思反馈 | 6/6 | 1.17 | 82.17 |

关闭反思仍排除已尝试的候选。小样本没有显示出混合定位或反思的净收益。修复器并未实现任意代码生成，离线编辑主要覆盖运算符与边界。

### SWE-bench Lite

筛选 [SWE-bench Lite](https://huggingface.co/datasets/SWE-bench/SWE-bench_Lite) 的全部 6 个 psf/requests 样例。固定数据集校验和及每题 base_commit。生成器仅读取题号、基线版本和问题描述。只提取 Requests 自身的 Python 源码，不导入第三方项目。只读文件定位审计在四组预测冻结后另行执行。

```bash
python swe_lite.py --download --model runs/bge
python lite_audit.py
```

四组各有 6 个候选通过语法和 git apply --check。每题均在首轮生成，未触发失败反思。[各组生成量](lite-generation.json)和[文件重合结果](lite-localization.json)可复查。四组均有 2/6 个候选改到了参考补丁涉及的文件。命中文件不说明修复成功。平均完整配置的代码 Token 为 1581，仅词项配置为 1708.67。所有组的大模型 Token 消耗均为 0。

如具备独立编写的可见复现用例，可添加 --repro runs/public，目录结构为 runs/public/题号/test_*.py。需要预先构建包含对应依赖的 patchloop-test 镜像，默认镜像只有 pytest。复现必须在原代码上失败，运行时只将公开失败反馈给下一轮。不得将官方隐藏测试放入该目录。此选项用模拟回调验证了失败重试，未在 Requests 上运行公开套件。

正式评分需要 Linux、Docker、足够的镜像空间和 [SWE-bench 官方工具](https://www.swebench.com/SWE-bench/guides/evaluation/)。在支持该工具的独立环境安装相关依赖，将 runs/lite 复制过去，再执行以下命令。每次使用新的运行编号。

```bash
python -m pip install -r requirements.txt swebench
python swe_lite.py --grade trial01
```

四组预测分别交由官方工具评分，仅在所有组结果完整且配对时写出 runs/lite/graded.json。缺失、运行错误或基础设施错误不会计成修复失败。上述四组旧版消融尚未执行正式评分，当前 resolution_rate 和成功案例平均轮次仍为 null。新版仓库修复器的官方工具子集评测和独立复现命令见[仓库实验](REPOSITORY.md)。
