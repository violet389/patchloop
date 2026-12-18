# 真实仓库定位、跨文件补丁和验收

## 从一个可复现的故障开始

需要 Python 3.10 或 3.12、Git 和联网下载公开模型的条件。完成依赖安装和模型下载后，默认在本机离线运行。以下命令在项目根目录执行。

```bash
python -m pip install -r requirements.txt -r requirements-bench.txt
python code_index.py runs/bge
python repository.py --root examples/callbacks --issue "register should handle a list of callbacks"
git -C examples/callbacks apply --check ../../runs/repo/proposal.patch
```

要验证测试能从失败变为通过，可在 Docker 环境执行以下命令。默认镜像只提供 Python 和 pytest，适合自包含的小型项目。代码快照只复制 .py 文件。原项目及测试保持不变。

```bash
docker build -t patchloop-test .
python repository.py --root examples/callbacks --issue "register should handle a list of callbacks" --verify
python -m pytest tests/test_repository.py -q
```

- `applicable` 表示编辑已通过结构、编译和 git apply 检查。未运行测试。
- `regression_passed` 表示已先复现失败，再在无网络、只读挂载的新容器中通过原有测试，原通过与失败用例均须出现在通过列表中。仍需审查需求是否完整，尤其是未覆盖的边界情况。
- `abstained` 表示没有合格补丁。失败候选被丢弃，下一次从基线重新构建。

## 如何选代码和生成补丁

1. Tree-sitter 和 Python AST 共同筛选完整函数。栈帧、源码片段、标题中的限定名、词项稀有度和 BGE 余弦相似度共同影响排序。按照调用边扩展一跳，支持 `from .util import load as fetch` 形式的别名。静态调用图无法可靠解析动态派发、运行时注入或全部跨包引用。
2. 最多选择 5 个函数。默认 4096 个 BGE 分词只计路径和函数源码，不能当作模型使用量。离线规则还会扫描相关模块，尝试修复回调集合、循环状态传递、字节转换、增量解码和传输层异常映射。一些规则依赖特定库的写法。
3. 可选的 `--llm` 只适用于自有或有权发送的仓库。它会将问题、选中的代码、调用关系及简短失败原因发送到配置的模型接口，可能产生费用。默认关闭，基准生成强制离线。最多两次结构化请求，每次输出上限 1200 token。相关测试用模拟响应。
4. 一份候选最多修改 4 个已有模块、12 处锚点。拒绝测试文件、越界路径、重叠或不唯一的替换、签名或类结构变化。唯一的签名例外是内置二进制读取规则允许追加有默认值的关键字专用参数 text 和 mode，原有参数及默认值必须保留。所有编辑以同一个基线为准。静态检查不能保证补丁安全，请在隔离环境中测试并人工审查。

## SWE-bench Lite 复现

```bash
python repository.py --download
python transfer.py --download
python transfer.py --score
python repository.py --download --suite flask --output runs/flask
```

第一步校验数据集 SHA-256 和 GitHub 源码快照版本，只把题面、基线版本与源码用于生成。输出位于 `runs/repo`。Requests 生成路径固定使用原始混合排序，以便重现已提交预测。第二步独立冻结 Flask 和 Seaborn 文件排序。第三步才读取参考修改中的文件路径。Top-K 只要求前 K 个不同文件中至少一个与参考修改重合。无论定位多准，都不能据此判断是否修复。

[定位结果](transfer-results.json) 中 lexical 是词项基线，hybrid 是初始混合排序，focused 引入标题内的类名、方法、命令名和导入别名。在 Flask 和 Seaborn 上首次比较 lexical 和 hybrid 后，查看了两个仓库的问题标题并调整排序。因此 focused 是在同一开发集上的复测。初始两组排序的 SHA-256 为 `a9f88015ec0b8d5cc8c9f7ff6cc38bfd0f776daaa59cf765d282c313014d0457`。

| 排序方案 | 首文件命中 | 前三个文件命中 |
| --- | --- | --- |
| 词项基线 | 3/7 | 4/7 |
| 首轮混合检索 | 1/7 | 5/7 |
| 结合标题和调用关系复测 | 3/7 | 7/7 |

首文件命中与词项基线持平。前三个文件的覆盖提高，但即使定位正确，代码行为也可能不满足需求。Flask 的问题描述、源码以及此前的文件定位评测都已使用过。该组分别验证构造参数校验、读取方式扩展和可选域名列。命令行表格规则保留原有排序与方法筛选，只有存在域名数据时才添加列。

### 官方工具评分

[手动工作流](.github/workflows/lite.yml) 使用标准 Linux 运行器及只读仓库权限。也可在具备 Docker 和足够镜像空间的 Linux 环境中运行以下命令。每次提供新的运行编号。

```bash
python -m venv .venv-eval
.venv-eval/bin/python -m pip install swebench==5.0.2
.venv-eval/bin/python official.py --run requests-trial-01
.venv-eval/bin/python official.py --folder runs/flask --run flask-trial-01
python evidence.py runs/repo runs/repo/official.json
python evidence.py runs/flask runs/flask/official.json
```

[官方评测说明](https://www.swebench.com/SWE-bench/guides/evaluation/) · [汇总校验](official.py)。分别运行 Lite 中 psf/requests 的 6 题和 pallets/flask 的 3 题。题面参与离线规则开发，结果不能外推到 300 题或用作官方榜单成绩。预测摘要、题号和文件哈希必须匹配。运行错误、缺失题或基础设施错误单列为未评分，整组未齐时不计算成功率。与[早期四组消融实验](REPRODUCE.md)分开记录。
