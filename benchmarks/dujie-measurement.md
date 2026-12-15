# 《渡劫》项目 token 实测（2026-12-15）

测量对象：作者自有 Godot 4 项目《渡劫》（抽袋贪婪博弈，开发中）。测量在作者 Mac 上只读执行，未修改工程文件。分词：tiktoken `cl100k_base` 近似（与四项目基准同口径）。两条独立命令（`godot-ctx profile --json` 与 `benchmarks/measure_tokens.py`）总量一致：8,414 tokens。仓库 commit：`5d4b1739ee550fae8a1947566397d8707d418d9b`。

## 结果

| 指标 | 数值 |
|---|---:|
| 总量（.tscn/.tres/.gd/project.godot） | 8,414 tokens |
| 文件数 | 6（.gd 4、project.godot 1、.tscn 1） |
| .gd 占比 | 8,186（97.3%） |
| project.godot | 145（1.7%） |
| .tscn 占比 | 83（1.0%） |
| 瘦身后（粗测基线） | 372 tokens |
| 瘦身可节省 | 95.6% |

Top 文件：

| 文件 | token | 占比 |
|---|---:|---:|
| scripts/main.gd | 4,458 | 53.0% |
| scripts/landscape.gd | 1,766 | 21.0% |
| scripts/rules.gd | 1,605 | 19.1% |
| scripts/synth.gd | 357 | 4.2% |
| project.godot | 145 | 1.7% |
| scenes/main.tscn | 83 | 1.0% |

噪音分类（profile）：sub_resource 0、tile_data 0、transform 0、uid 0、other_props 8。退出码 0，无 warning。

## 解读（与四项目基准对照）

《渡劫》当前形态与四个公开演示项目相反：代码占 97.3%、场景仅 1.0%。原因是工程尚在原型期——单个主场景只有 1 个节点，玩法逻辑全在 4 个脚本里（main.gd 单文件 36 个签名）。这组数字说明两点：

1. 剖析结论依赖工程形态：场景重的工程（官方演示）浪费在 .tscn，脚本重的工程浪费在「整读大脚本」——main.gd 一个文件占总量 53%，`brief` 的脚本签名摘要正是对症手段（瘦身后 .gd 从 8,186 降到 327）。
2. 随着《渡劫》场景、动画与资源增长，.tscn 占比预计向基准区间（62.5–97.9%）移动；届时复测可验证剖析器在真实增长工程上的表现。

方法与局限同 `token-measurement.md`：近似分词、瘦身为粗测基线（场景压成节点树+信号、脚本只留签名），数字适合结构对比，不当作某一模型的精确账单。
