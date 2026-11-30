# CryptoLib · Lean 4 密码学形式化库

CryptoLib 是一个可扩充的 Lean 4 密码学库骨架。它用 Lean 声明定义模型、假设和安全命题，用 Lean 定理证明这些对象之间的关系，并从已编译的模块提取声明和文件的依赖。从数学结果可以查到使用它的安全结论，从安全目标可以查已有证明的依赖，或在 Lean 里应用桥接定理生成待证前提。

## 对象与依赖的含义

**定义形式化假设**为 Lean 中一个命题或一族命题。在定理中将它写成参数，例如 `h : SwapCoupling game`。Lean 检查的是在该参数存在时结论成立。**定义桥接定理**为以已有数学结果或明确假设为依据、推出密码学模型性质或安全命题的 Lean 定理。

**定义依赖图**为节点和有向边的集合。节点是给定版本内的 Lean 模块或声明，边记录一个对象直接引用另一个对象。所有边都从依赖方指向被依赖方。

| 边 | 含义 |
| --- | --- |
| `import` | 模块直接导入另一模块。 |
| `declaredIn` | 声明属于某个模块。模块记录附带相对于库源码根目录的文件路径提示。 |
| `type` | 声明的类型在展开语法、补齐隐式参数后引用某个常量。 |
| `value` | 定义正文或证明项引用某个常量。 |

**定义快照**为在指定 Lean 版本、根模块集合和索引范围下提取的一份图。每个快照有独立编号，可附 Lake 清单以保存依赖版本。声明用 Lean 全名标识。不同快照出现同一全名时，类型或证明仍可能变化。

`impact` 沿边的反方向查找使用某个对象的对象。`deps` 沿边的方向追溯已登记的依赖。`crypto_reduce` 在 Lean 里尝试把已导入的 `@[crypto_bridge]` 定理应用于当前目标，采用第一条成功匹配的定理，由 Lean 生成待证前提。需要选择特定归约时，可用 Lean 的 `apply 定理名`。依赖图的可达性描述代码引用，数学蕴涵由实际的 Lean 定理给出。

## 库的组织

| 位置 | 职责 |
| --- | --- |
| `CryptoLib/Math/` | 与具体密码学模型无关的数学引理。已有上游定理通过 `import` 引用。 |
| `CryptoLib/Models/` | 随机实验、对手接口、假设和安全性质的定义。 |
| `CryptoLib/Bridges/` | 连接数学引理、模型及安全结论的桥接定理。 |
| `CryptoLib/Registry.lean` | 定义 `@[crypto_assumption]`、`@[crypto_bridge]` 和 `@[crypto_claim]` 三类标记。已有外部声明可用本地定理引用并登记。 |
| `CryptoLib/Tactics/` | 从安全目标生成待证前提的 Lean 策略。 |
| `Tools/` | 从 Lean 编译产物提取关系，写入 SQLite 并通过命令查询。 |
| `Tools/web/` | 浏览快照、声明图和模块图的交互式前端。 |
| `catalog/upstreams.toml` | 固定 GitHub 仓库版本，登记外部库的模块前缀和可用的构建配置。 |
| `profiles/` | 分开管理外部库的 Lake 配置和适配代码。 |

下图展示从引用上游代码到生成图快照的流程。

```mermaid
flowchart LR
  Upstream["GitHub 上游库与固定版本"] --> Adapter["Lake 构建配置与适配定理"]
  Math["数学引理"] --> Bridge["桥接定理"]
  Model["密码学模型与假设"] --> Bridge
  Adapter --> Bridge
  Bridge --> Claim["安全结论"]
  Claim --> Export["Lean 编译产物与依赖提取"]
  Export --> Graph["图快照与双向查询"]
```

## 本地演示

### 在浏览器中查看依赖图

在项目根目录运行以下命令。首次使用 `--demo` 会构建项目自带的 Lean 模块并将基础快照和演示快照写入图数据库。浏览器地址为 `http://127.0.0.1:8765/`。

```powershell
python -B Tools/serve_graph.py --demo
```

已有图数据库可以直接打开。若端口已占用，可传入 `--port`。前端通过只读接口查询索引。

```powershell
python -B Tools/serve_graph.py --db .graph/dependencies.sqlite3
```

可以搜索 Lean 全名或简称、切换声明图和模块图、调整上下游方向与跳数，以及点击节点查看工作区当前源码。拖动图的空白处可以平移，双击节点可将其设为起点。浏览器中的箭头指向使用方，DOT 导出沿用这一方向。界面每个方向最多显示 12 个相邻或间接节点，可通过搜索切换起点继续浏览。

### GitHub Pages

仓库的 Pages 发布源设为 **GitHub Actions** 后，推送到 `main` 会触发 `.github/workflows/pages.yml`。流水线使用仓库指定的 Lean 工具链重建自带演示，再发布前端、图快照和演示源码。浏览器在静态快照内完成查询，无需启动 Python 服务。 [GitHub Pages 发布源配置](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

在本机重建发布产物时，指定一个尚未创建或为空的目录。

```powershell
python -B Tools/build_pages.py --output .graph/pages
```

### 命令行查询

从本项目根目录在 PowerShell 中运行。演示需要 Lean 4.33.1 和 Python 3.11 或更新版本，Lake 的默认构建只使用 Lean 工具链已有的库。

```powershell
lake build
New-Item -ItemType Directory -Path .graph -Force | Out-Null
lake env lean --run Tools/Export.lean .graph/demo.ndjson local-v4.33.1 CryptoLib CryptoLib.Demo
python -B Tools/graph.py load demo .graph/demo.ndjson --manifest lake-manifest.json
python -B Tools/graph.py impact demo CryptoLib.Math.perm_swap_pair --claims-only
python -B Tools/graph.py deps demo CryptoLib.BinaryExperiment.mask_exactSecrecy
python -B Tools/graph.py deps demo CryptoLib.Demo --kind module --depth 1 --format dot
python -B Tools/graph.py members demo CryptoLib.Demo
```

演示定义一个实验为输入秘密比特和均匀随机比特、输出一个可见比特的函数。固定秘密比特后，列出两个随机输入对应的两个输出。两个列表互为排列时，每种输出的出现次数相等，因此每种输出的概率相同。数学引理 `perm_swap_pair` 证明交换两项得到排列，桥接定理 `secrecy_of_swapCoupling` 用它证明交换条件蕴涵输出分布相同。演示结论 `mask_exactSecrecy` 先用 `crypto_reduce` 得到交换条件，再由 Lean 核查两个等式。

在登记新模块前后，可以比较从同一数学声明可达的安全结论集合。以下将桥接模块作为较早的索引范围，再与包含演示结论的快照比较。比较要求构建配置名、Lean 提交和模块前缀相同，并报告各自的根模块。

```powershell
lake env lean --run Tools/Export.lean .graph/before.ndjson local-v4.33.1 CryptoLib CryptoLib.Bridges.BinaryExperiment
python -B Tools/graph.py load before .graph/before.ndjson --manifest lake-manifest.json
python -B Tools/graph.py compare-impact before demo CryptoLib.Math.perm_swap_pair
```

比较结果给出新增、移除和保留的可达结论。要比较命题本身，应查看其 Lean 类型和证明。通过 `#print axioms CryptoLib.BinaryExperiment.mask_exactSecrecy` 可以独立审计该证明的公理依赖。

## 引用已有 Lean 库

目录中保存 GitHub 引用和固定提交。Mathlib 已有独立 Lake 配置，适配文件引用 `Fintype.card_congr`，将两个有限事件的见证之间的双射变成事件计数相等。VCVio、ArkLib 和符号密码学库已登记供后续在各自兼容的工具链上接入。 [Mathlib 固定版本](https://github.com/leanprover-community/mathlib4/commit/0df444a360eaa60ab8c11dca51a86af692955474) · [VCVio](https://github.com/Verified-zkEVM/VCVio) · [ArkLib](https://github.com/Verified-zkEVM/ArkLib) · [SymbolicCryptographyLean](https://github.com/ravst/SymbolicCryptographyLean)

需要使用 Mathlib 配置的构建端可以在 `profiles/mathlib` 中执行以下命令。Lake 按固定版本解析 Git 依赖。构建端生成的 NDJSON 可以由其他机器直接导入图索引，查询端只需要图数据。此架构阶段验证了默认本地配置，外部配置中的适配定理尚未在本机编译。 [Lake 依赖配置](https://lean-lang.org/doc/reference/latest/Build-Tools-and-Distribution/Lake/) · [固定版本的 `Fintype.card_congr`](https://github.com/leanprover-community/mathlib4/blob/0df444a360eaa60ab8c11dca51a86af692955474/Mathlib/Data/Fintype/Card.lean#L63)

```powershell
# 从 profiles/mathlib 运行
lake update
lake exe cache get
lake build
New-Item -ItemType Directory -Path ../../.graph -Force | Out-Null
lake env lean --run ../../Tools/Export.lean ../../.graph/mathlib.ndjson mathlib-v4.33.1 'CryptoMathlib,Mathlib' CryptoMathlib
python -B ../../Tools/graph.py --db ../../.graph/dependencies.sqlite3 load mathlib ../../.graph/mathlib.ndjson --manifest lake-manifest.json
```

## 扩充和索引约定

1. 按数学、模型和桥接定理组织新模块。安全问题的参数、实验、对手能力和适用范围写在 Lean 类型中，假设自然地作为定理前提。
2. 将新的 GitHub 库和准确提交登记到目录。兼容的远端库可以共用构建配置。工具链不兼容的库各自导出快照。要建立跨库的数学联系，先让相关声明进入同一个可检查的 Lean 环境，再写适配定理。
3. 构建新增模块，按需在导出命令末尾传入多个根模块。索引范围是逗号分隔的模块前缀，`*` 表示所有已加载模块中的声明。图索引端用新的快照编号导入，旧快照仍可查询。保留构建时使用的 `lake-manifest.json`。

导出接口采用 UTF-8 NDJSON，每行是一条 JSON 记录。版本 1 依次包含 `header`、若干 `module` 或 `declaration`、一个 `end`。`header` 记录工具链、构建配置、根模块与范围，模块记录直接导入，声明记录其归属、类型引用和正文引用。`end` 记录节点数。导入器在单一事务中检查节点、边端点和结束计数。快照的摘要对应收到的导出文件。

快照包含根模块的完整导入关系。位于范围以外但被引用的声明作为边界节点保留，字段 `indexed` 为假，其内部依赖需要扩大索引范围才能继续查。当前一次查询在一个快照内进行。`--depth` 限制搜索距离，`--limit` 限制返回的路径数，DOT 输出给出这些路径。新增定理只有在被证明引用或被桥接定理使用后，才会出现从它通往安全结论的路径。
