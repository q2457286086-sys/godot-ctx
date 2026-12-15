# godot-ctx 解析器规格 v1（2026-12-15 双审核裁决后定版）

目标：一行命令在任意 Godot 4 项目上输出 token 剖析表；无网络、无 API key、无遥测；token 数用离线分词器并标注「近似」。分词词表随包分发（package-data），干净机器断网首跑必须成功；词表缺失时明确报错，禁止联网下载回退。

审核记录：v0 经两名独立审核者审核（规格审核 A + 代码审核 B，2026-12-15），裁决要点——属性白名单三层化、预算语义严格化、.tres 分级定表、忽略规则分格式、退出码三级化、噪音分类互斥化。本版已落实裁决并通过回归测试；Gemini/Claude 网页版对照复审待 Mac 会话补。

## 输入与静态解析

- 扫描项目根目录（以 `project.godot` 为锚；无锚点时 stderr 报错并退出码 2），解析 `.tscn` / `.tres` / `.gd` / `project.godot`；跳过 `.git`、`.godot`、二进制资产。`addons/` 计入总量与 by_type（基准同口径），另报 addons 小计行。
- `.tscn` / `.tres` 按 Godot 文本资源格式做段级解析：`ext_resource`、`sub_resource`、`node`、`connection`、`resource`、属性行。输出节点树、信号连接（保留 binds/flags）、脚本引用、导出变量覆盖。属性值按括号平衡做值级解析（数组/字典/字符串可跨行，如 Animation 轨道 keys、ShaderMaterial 的 shader 代码串），禁止纯行级切分；段头识别只认已知段名，行首 `[3, 4]` 式数组续行不误切段。
- 实例化场景：`[node … instance=ExtResource("…")]` 输出实例引用而非展开；实例节点及其子节点的属性覆盖无条件保留；带 index 的可编辑子节点、`[editable]` 段须正确表达。
- node 头属性：`groups=["…"]`、`unique_name_in_owner=true`、`index` 位于 `[node …]` 头行，须从头行解析（`unique_name` 是代理写 `%Name` 引用的关键）。
- 属性保留三层：Tier0 必留——script、导出变量覆盖（与所挂脚本 `@export` 清单交叉比对，含 `@export_range` 等变体）、groups、unique_name、instance 引用、信号连接、资源引用属性（ExtResource/SubResource 解析为目标路径）、collision_layer/mask（附 layer_names 解码）、process_mode、visible、Camera 的 current/enabled、Timer 的 wait_time/one_shot/autostart、内容型字符串（text）、transform 原点摘要（取整位置，全矩阵计噪音）；Tier1 按节点类型——Control 的 anchors_preset/layout_mode、Audio 的 bus、Light 的 light_energy；Tier2 丢弃。`metadata/*` 只列键名、值计入 other_props。白名单可配置（`--keep-prop` 可重复）。
- uid 解析：gd_scene/gd_resource 头与 ext_resource 头的 uid 属性、值中 uid:// 引用均归入 uid 噪音类；`project.godot` 中 uid:// 形式的主场景/autoload 引用靠 `.uid` 侧车文件解析回 res:// 路径。
- 格式变体：format=2（Godot 3）计入总量与 by_type（代理确实会读它，与基准同口径），排除噪音分类与 brief，记 info、退出码保持 0；二进制 `.scn`/`.res` 警告排除计数并记 info。
- TileMap / TileSet 专项：识别 `tile_map_data`、`layer_*/tile_data`（旧式 TileMap）与 TileSet 的 `N:N/N` 瓦片条目，单独归类为 tile_data 噪音。
- 噪音分类互斥（优先序 tile_data > uid > transform > sub_resource > other_props）：sub_resource 为子资源段体扣除 tile 部分后的余量；.tres 的 `[resource]` 主体是内容不是 sub_resource 噪音——tile 条目归 tile_data、大值属性（>50 token）归 other_props、小标量保留不计噪音。分类和 ≤ .tscn+.tres 总量（fixture 断言）。
- `.gd` 只取结构：类名、extends、信号、导出变量（含 @export 变体）、函数签名（含 static func、跨行签名）、`const`/`enum`（含多行 enum 体）、`@rpc`、`@onready` 节点引用；函数体不进 brief。
- `project.godot`：保留 autoload（名=路径）、主场景（uid 解析后）、输入动作名、layer_names 全表、global_group；输入事件的冗长定义压缩为动作名清单。

## .tres 分级摘要

- TileSet：tile_size、sources 数与纹理路径、瓦片条目数、physics 层。
- 材质：albedo_color/albedo_texture、metallic、roughness、transparency；ShaderMaterial 只留 shader 路径+参数名，内嵌代码串只报 token 数。
- AnimationLibrary/Animation：动画名+时长，丢 keys。
- 通用兜底：类型名+小标量属性（≤20 token），大值报「~N tokens of data」；未知类型永不空白。

## 命令

- `profile`：总 token、按类型占比、Top 10 文件（平局按路径字典序）、噪音分类（tile_data / sub_resource / transform / uid / other_props）、addons 小计、MCP 工具定义开销估算（见下），输出表格 + 可选 JSON（带 schema 版本字段与全量 per_file 数组）。
- `brief`：紧凑项目摘要（场景树、信号、autoload、脚本签名、.tres 分级摘要），附压缩前后 token 对比；`--budget N` 严格切片：总输出（含 header/footer）≤ N token（内置分词器计）；排序 L0 必保核心（project.godot 摘要、主场景、autoload 脚本）→ 被引用次数降序（ext_resource/instance/script/preload 引用图）→ 价值密度 `(1+引用数)/brief_token数` 降序 → 路径字典序；块内允许行级截断并标「+N lines omitted」，footer 列出被省略文件；budget≤0 输出空。
- `ignore`：只做文件级忽略（文件内噪音归 brief 管）。阈值类型感知：.tscn/.tres > 阈值（默认 2000，可 `--threshold` 配置）进清单；`project.godot` 永不入清单；.gd 不硬忽略（大脚本单独提示改用 brief）；addons 用一条 `addons/**` 规则。分格式输出（`--format plain|agents|claude|cursor|all`）：纯路径清单、AGENTS.md 片段、CLAUDE.md 片段、.cursorignore 式规则（附硬排除语义警告，与软指令语义不同）。
- MCP 开销估算：扫描 `.mcp.json` 与 `.codex/config.toml` 的服务器配置，按公开报告锚点（25 工具≈6.5k、50+ 工具>40k，即 260–800 tok/工具）给出缓存前上下文占用区间，标注「估算、非账单」。

## 退出码

- 0：成功（含预期处置：二进制排除、format=2 处置，记 info）。
- 1：畸形/部分输出（截断值、未闭合字符串、畸形段头、悬空 ExtResource/SubResource 引用、二进制内容冒充文本场景），警告定位到文件与行。
- 2：无 `project.godot` 锚点 / 用法错误（三命令一致，stderr 输出）。

## 验收

- 测试集 = validation 的 4 个公开项目（tps-demo、3d/platformer、2d/platformer、squash_the_creeps）。验收分两层：第一层总量、by_type、Top10 与 `benchmarks/results.json` 精确一致，且全量逐文件与 `benchmarks/per-file.json`（独立测量脚本 `--full` 产出）精确一致；第二层噪音分类互斥性、brief 预算严格性、导出覆盖保留、.tres 摘要非空、畸形处置用自有 fixture 验收，期望值由手算或独立脚本给出，不用实现自身输出充当期望。
- 分词一致性：BPE 词表随包分发；已知字符串 token 数断言防词表/pat_str 漂移；路径归一化为相对 posix 路径。
- 《渡劫》项目同法实测，数字进 benchmarks。
- CI：pytest + ruff lint + 夹具冒烟 + 安装后断网首跑冒烟（干净环境装包、断网跑 fixture）；畸形 fixture 集至少含截断值、未闭合字符串、畸形段头、二进制冒充、空 project.godot。
- 性能：测试集 4 项目全部剖析 < 10 秒（CI 环境注明）；文本吞吐下限 1 MB/s（ubuntu-latest 计时不含安装）。

## v0.1 不做

- MCP server、编辑器插件、GUI、自动改场景、多引擎支持、遥测、为每个 agent 单独适配。
- 不做「治疗」承诺：v0.1 只做诊断（剖析 + 忽略建议），压缩质量以 A/B 实测为准，不显著也如实写。

## 待迭代问题（v0.2 候选）

1. CollisionShape 形状尺寸摘要、AnimationPlayer 动画名清单、实例根类型跨文件解析。
2. 段切分感知值状态（多行字符串内行首段头样式行不误切段）。
3. Int 型 ext_resource id（旧 format=3 `ExtResource( 1 )`）兼容。
4. transform 类键名集扩展（2D position/rotation/scale 的噪音归属与原点摘要对应关系）。
