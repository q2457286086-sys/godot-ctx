# Godot 4 项目 Token 浪费结构实测（验证关卡第一批数字）

测量日期：2026-12-14。测量脚本：[measure_tokens.py](measure_tokens.py)，结构化结果：[results.json](results.json)。
分词：tiktoken `cl100k_base`（GPT-4 系近似分词；不同模型分词略有差异，数字适合做结构对比，不是某一模型的精确账单）。

复现命令：

```bash
cd ~/workspace/godot-ctx/validation
.venv/bin/python measure_tokens.py projects/tps-demo projects/godot-demo-projects/3d/platformer projects/godot-demo-projects/2d/platformer projects/godot-demo-projects/3d/squash_the_creeps --json results.json
```

## 项目清单与来源

| 项目 | 来源 | Commit | 说明 |
|---|---|---|---|
| tps-demo | https://github.com/godotengine/tps-demo | `a82f15448e9b015440d3bbdf5e10801b260c4e9f` | Godot 官方第三人称射击 Demo，3D，含骨骼动画角色 |
| 3d/platformer | https://github.com/godotengine/godot-demo-projects/tree/master/3d/platformer | `64e8cd6dd1495acf1dfa1461d632b9b18abeab0e` | 官方 3D 平台跳跃 Demo |
| 2d/platformer | https://github.com/godotengine/godot-demo-projects/tree/master/2d/platformer | `64e8cd6dd1495acf1dfa1461d632b9b18abeab0e` | 官方 2D 平台跳跃 Demo（TileMap 关卡） |
| squash_the_creeps | https://github.com/godotengine/godot-demo-projects/tree/master/3d/squash_the_creeps | `64e8cd6dd1495acf1dfa1461d632b9b18abeab0e` | 官方入门 3D 小游戏，体量最小 |

测量范围：项目内全部 `.tscn` / `.tres` / `.gd` / `project.godot` 文件（跳过 `.git`、`.godot`）。「原始总 token」= AI 代理把这些文件全部读入上下文的代价。

## 1. tps-demo

- 文件数：106（gd 15，project.godot 1，tres 73，tscn 17）
- 原始总 token：1,749,314

| 类型 | token | 占比 | 瘦身后 token |
|---|---:|---:|---:|
| tscn | 1,712,173 | 97.9% | 28,328 |
| tres | 17,760 | 1.0% | 292 |
| gd | 15,437 | 0.9% | 1,090 |
| project.godot | 3,944 | 0.2% | 3,522 |

Top 10 耗 token 文件：

| 文件 | 类型 | token | 占总量 |
|---|---|---:|---:|
| enemies/red_robot/red_robot.tscn | tscn | 1,600,158 | 91.5% |
| level/geometry/scenes/structure.tscn | tscn | 45,660 | 2.6% |
| player/player.tscn | tscn | 12,235 | 0.7% |
| menu/menu.tscn | tscn | 8,939 | 0.5% |
| level/geometry/scenes/collision/radial_colliders.tscn | tscn | 8,016 | 0.5% |
| player/bullet/bullet.tscn | tscn | 6,613 | 0.4% |
| level/geometry/scenes/props.tscn | tscn | 5,920 | 0.3% |
| level/level.tscn | tscn | 5,697 | 0.3% |
| menu/menu.gd | gd | 5,512 | 0.3% |
| level/geometry/scenes/core.tscn | tscn | 4,968 | 0.3% |

.tscn 噪音粗测（占 .tscn 总量）：

| 类别 | token | 占比 |
|---|---:|---:|
| sub_resource 段 | 1,609,154 | 94.0% |
| uid 行 | 4,713 | 0.3% |
| transform 行 | 45,301 | 2.6% |
| 噪音并集 | 1,659,168 | 96.9% |

瘦身对比：1,749,314 → 33,232，可节省 98.1%。

**离群文件深挖**：`red_robot.tscn` 一个文件 1,600,158 token（11,053 行），其中 sub_resource 段 1,591,714 token（99.5%），以 23 个 Animation 子资源（动画关键帧数据）为主，另有 AnimationNodeAnimation 12 个、Curve 5 个、BoxShape3D 5 个等。其瘦身版仅 1,523 token。剔除该离群文件后，tps-demo 其余文件总 token 为 149,156，瘦身后 31,709，可节省 78.7%——离群文件会夸大比例，引用时须注明。

## 2. 3d/platformer

- 文件数：26（gd 8，project.godot 1，tres 9，tscn 8）
- 原始总 token：94,191

| 类型 | token | 占比 | 瘦身后 token |
|---|---:|---:|---:|
| tscn | 79,143 | 84.0% | 4,286 |
| tres | 6,605 | 7.0% | 36 |
| gd | 4,960 | 5.3% | 479 |
| project.godot | 3,483 | 3.7% | 3,131 |

Top 10 耗 token 文件：

| 文件 | 类型 | token | 占总量 |
|---|---|---:|---:|
| stage/stage.tscn | tscn | 34,544 | 36.7% |
| enemy/enemy.tscn | tscn | 29,622 | 31.4% |
| game.tscn | tscn | 6,494 | 6.9% |
| stage/tiles.tres | tres | 5,809 | 6.2% |
| project.godot | project.godot | 3,483 | 3.7% |
| coin/coin.tscn | tscn | 2,747 | 2.9% |
| player/player.tscn | tscn | 2,735 | 2.9% |
| player/bullet/bullet.tscn | tscn | 1,752 | 1.9% |
| player/player.gd | gd | 1,744 | 1.9% |
| touch_screen_ui/virtual_joystick/virtual_joystick.gd | gd | 1,496 | 1.6% |

.tscn 噪音粗测（占 .tscn 总量）：

| 类别 | token | 占比 |
|---|---:|---:|
| sub_resource 段 | 32,492 | 41.1% |
| uid 行 | 1,383 | 1.7% |
| transform 行 | 5,580 | 7.1% |
| 噪音并集 | 39,455 | 49.9% |

瘦身对比：94,191 → 7,932，可节省 91.6%。

## 3. 2d/platformer

- 文件数：30（gd 10，project.godot 1，tres 5，tscn 14）
- 原始总 token：56,125

| 类型 | token | 占比 | 瘦身后 token |
|---|---:|---:|---:|
| tscn | 36,046 | 64.2% | 10,497 |
| tres | 14,016 | 25.0% | 20 |
| project.godot | 3,720 | 6.6% | 3,223 |
| gd | 2,343 | 4.2% | 334 |

Top 10 耗 token 文件：

| 文件 | 类型 | token | 占总量 |
|---|---|---:|---:|
| level/level.tscn | tscn | 19,676 | 35.1% |
| level/tileset.tres | tres | 12,146 | 21.6% |
| project.godot | project.godot | 3,720 | 6.6% |
| enemy/enemy.tscn | tscn | 3,123 | 5.6% |
| player/player.tscn | tscn | 2,638 | 4.7% |
| level/platforms/platform.tscn | tscn | 1,853 | 3.3% |
| level/background/parallax_background.tscn | tscn | 1,841 | 3.3% |
| level/coin.tscn | tscn | 1,743 | 3.1% |
| player/bullet.tscn | tscn | 1,310 | 2.3% |
| gui/coins_counter.tscn | tscn | 1,188 | 2.1% |

.tscn 噪音粗测（占 .tscn 总量）：

| 类别 | token | 占比 |
|---|---:|---:|
| sub_resource 段 | 7,481 | 20.8% |
| uid 行 | 2,794 | 7.8% |
| transform 行 | 0 | 0.0% |
| 噪音并集 | 10,275 | 28.5% |

瘦身对比：56,125 → 14,074，可节省 74.9%。

注：该项目 .tscn 噪音并集占比最低（28.5%），因为 TileMap 的瓦片数据以普通属性行（`tile_map_data` 等 PackedByteArray）存在，未被三类噪音分类覆盖；这类数据同样可剥离，故 28.5% 是保守下限。浪费的另一半在 .tres：`tileset.tres` 一个文件占总量 21.6%。

## 4. squash_the_creeps

- 文件数：15（gd 4，project.godot 1，tres 6，tscn 4）
- 原始总 token：8,947

| 类型 | token | 占比 | 瘦身后 token |
|---|---:|---:|---:|
| tscn | 5,592 | 62.5% | 1,382 |
| project.godot | 1,421 | 15.9% | 1,175 |
| gd | 1,364 | 15.2% | 178 |
| tres | 570 | 6.4% | 24 |

Top 10 耗 token 文件：

| 文件 | 类型 | token | 占总量 |
|---|---|---:|---:|
| Main.tscn | tscn | 2,829 | 31.6% |
| project.godot | project.godot | 1,421 | 15.9% |
| Mob.tscn | tscn | 1,359 | 15.2% |
| Player.tscn | tscn | 1,315 | 14.7% |
| Player.gd | gd | 636 | 7.1% |
| Main.gd | gd | 389 | 4.3% |
| Mob.gd | gd | 305 | 3.4% |
| art/eye.tres | tres | 126 | 1.4% |
| art/mob_eye.tres | tres | 126 | 1.4% |
| MusicPlayer.tscn | tscn | 89 | 1.0% |

.tscn 噪音粗测（占 .tscn 总量）：

| 类别 | token | 占比 |
|---|---:|---:|
| sub_resource 段 | 1,405 | 25.1% |
| uid 行 | 423 | 7.6% |
| transform 行 | 1,602 | 28.6% |
| 噪音并集 | 3,430 | 61.3% |

瘦身对比：8,947 → 2,759，可节省 69.2%。

## 跨项目小结

| 指标 | tps-demo | 3d/platformer | 2d/platformer | squash_the_creeps |
|---|---:|---:|---:|---:|
| 原始总 token | 1,749,314 | 94,191 | 56,125 | 8,947 |
| .tscn 占比 | 97.9% | 84.0% | 64.2% | 62.5% |
| Top 3 文件占总量 | 94.8% | 75.0% | 63.3% | 62.7% |
| .tscn 噪音并集占比 | 96.9% | 49.9% | 28.5% | 61.3% |
| 瘦身可节省 | 98.1%（剔除离群文件后 78.7%） | 91.6% | 74.9% | 69.2% |

1. **浪费压倒性集中在 .tscn**：四个项目 .tscn 占总量 62.5%–97.9%；.gd 脚本只占 0.9%–15.2%。代理读代码不贵，读场景贵。
2. **浪费集中在极少数文件**：每个项目 Top 3 文件占总量 62.7%–94.8%。「先剖析、只读需要的」比「全量读」有数量级差异。
3. **.tscn 内部的头号噪音是 sub_resource**（3D 项目 25.1%–94.0%）：动画关键帧、网格、形状、材质参数内嵌在场景文本里，代理理解场景结构用不上。transform 行在小项目里也能占到 28.6%。uid 行占比小（0.3%–7.8%），不是主要矛盾。
4. **2D 项目的浪费形态不同**：TileMap 瓦片数据与 TileSet（.tres）是大头（2d/platformer 的 tileset.tres 占 21.6%），且瓦片数据以属性行存在、不进三类噪音分类——剖析器需单独识别 PackedByteArray 类数据行。
5. **典型可节省比例区间 69%–92%**（剔除 tps-demo 离群文件口径）；含动画内嵌场景的项目可达 98%。最小的入门项目也有 69.2%，说明这不是大项目独有的问题。
6. **project.godot 是小项目里的第二大头**（squash_the_creeps 占 15.9%），其中 [input] 段的事件定义冗长；瘦身版保留了整段 input，仍有压缩空间。

## 方法说明与局限

- **近似分词**：全部数字用 tiktoken `cl100k_base` 估算。Claude/Gemini 等模型的分词器不同，绝对值会有偏差；跨文件、跨类型的结构比例相对稳定。
- **噪音分类是行级粗测**：sub_resource 按段切分、uid/transform 按行匹配，三类可重叠，故另算并集。未覆盖的噪音包括 TileMap 的 `tile_map_data`、AnimationPlayer 的轨道属性行、大量默认属性行——噪音占比是下限。
- **瘦身脚本粗糙之处**（数字真实、规则简单，正式版需改进）：
  - .tscn 瘦身丢弃全部节点属性行（除 `script =`），会连带丢掉导出变量覆盖、碰撞层等对理解有用的信息；正式版需属性白名单（如 collision_layer、groups、process_mode 等）。
  - .tres 瘦身几乎只留脚本引用，对 TileSet 物理层、材质参数等「属性即内容」的资源过度剥离；正式版需按资源类型分级摘要。
  - .gd 瘦身只取签名首行：跨行函数签名被截断，`const`/`enum`/成员变量声明未保留，注释与文档字符串全丢。
  - project.godot 瘦身保留 [input] 整段，输入事件的冗长定义未压缩。
- **未测维度**：未测 .import、.uid 等附属文件（代理通常不读）；未测「代理实际任务中需要读多少」的任务级 A/B（验证关卡下一步）；样本为官方 Demo，真实商业项目（含大量内嵌动画/网格）的浪费只会更高，但需在《渡劫》与社区项目上复测。
- **离群提示**：tps-demo 的 98.1% 被单个动画场景主导；对外引用建议用 69%–92% 区间并注明口径。
