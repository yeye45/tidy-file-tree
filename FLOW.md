# TidyFileTree 完整流程

宿主 Agent 主持两轮语义判断。S0–S6 表示工具的记录阶段。源码环境中可用 `python tidy_file_tree.py` 代替 `tidy-file-tree`。

---

## 开局：先建立常驻进度页

一旦整理根目录已知，立即以该根启动实时进度服务，作为后台持久任务运行，并在 S0、扫描和清点之前把页面显示给用户：

```bash
tidy-file-tree progress <root> --no-open
```

读取命令输出的本地 URL 并在浏览器打开。若运行环境能直接打开浏览器，则运行 `tidy-file-tree progress <root>`。没有明确根时，沿用用户明确给出的任务范围；若范围也不能确定，只问确定根所需的路径。实时服务不可用时才生成离线快照，并清楚标注为静态快照。服务保持运行直到流程结束。每阶段主动给出具体下一步，自动推进已获授权的工作，只在缺少用户偏好或需确认受保护的不可逆操作时暂停。

系统盘根先按 [Skill 的系统盘边界](SKILL.md) 只读摸底。普通根的状态目录为 `<根>/_organize/`，系统盘状态外置。每轮先沿用已明确的用户选择，缺少的信息再补问。

## S0 前置：问清分类体系

**在派第一个探针之前。**

```bash
python tidy_file_tree.py setup ask /path
python tidy_file_tree.py setup apply /path answers.json
```

开局确认目标、视频用途、游戏分类、工具和成品、目录层级、凭据处理与禁区。

**不问能自己看出来的**——几个目录、多大、什么类型，探针会查。

答完写进 `policy.json` 的 `setup` 段，自动转成 `mapping`，
后面所有阶段读这份。

成人内容照常参与两轮整理。扫描确认发现且用户尚未表达偏好时，用 `tidy-file-tree setup ask <root> --adult-content-found` 补问是否单独归类。等待答复时继续清点和调查，只暂缓依赖该偏好的去向。输入路径和文件名等扫描细节无需传给问卷。

---

## 前置：读规则包

```bash
python core/rules.py show        # 看当前生效什么规则
python core/rules.py check       # 校验格式
```

规则包定义三样东西：

```
protected     哪些目录名不能动（windows / program files / node_modules）
nestedAllow   受保护区内哪些位置仍可整理（Downloads / Cache / Temp）
categories    内容类型 → 关键词 → 建议目录名
mapping       类型 → 你盘上实际叫什么（这项空着，由 policy.json 填）
```

**为什么规则要分离**：判据会改，改错了要能回滚；规则包可独立发布，不必跟着代码版本走。

---

## 第一轮 · S1 探针与 S2 清点

按 [第一轮模板](references/probe-task.md) 派发独立目录任务。主代理以获准范围为分母，核对根文件、所有直接子项、完整单元、下钻任务和未决原因。按照 [字段约定](references/probe-schema.md) 发布到状态目录下的 `probe/`。保留冲突分片以便裁决。不要把旧组或旧的保留建议直接当作本次结论。

```bash
tidy-file-tree coverage /path --json
tidy-file-tree scan /path --json
```

遇到 `MISSING`、`ERROR` 或 `unverified` 先确认是缺少任务、边界未知、分片冲突还是历史记录只有数量。允许先预览已调查部分。无需派出多轮代理重复清点同一目录。

## 第二轮 · S3 关系与 S4 去向

按 [第二轮模板](references/grouping-task.md) 做一次全局判断。宿主负责回收与裁决。以下命令适用于新任务，续跑去掉两处 `--fresh`。

```bash
tidy-file-tree decisions /path --round-two --fresh
tidy-file-tree decisions /path --answers answers.json --fresh
tidy-file-tree ui /path --no-open
```

全集从标准输出读取，保存时使用 UTF-8。新流程可直接按单元回答，通过 `planningGroup` 和 `relation` 表达跨目录关系，省去独立 S3 文件。旧的 `group_*.json` 仍可表达共享去向。`--need-ai` 是兼容的疑难项过滤器。只给类别、未确认、标识过期或冲突的回答不能批准移动。回填前保留原始分片，冲突裁决后重新汇总。保护项、待用户选择和不可拆的多路径单元仍受约束。

从进度页打开「整理方案」，核对去向和待选问题，将已核实的建议加入草稿，再预演其中的移动和改名。离线可用 `tidy-file-tree ui /path --open` 下载动作表。旧 `plan` 命令只处理策略许可的旧探针改名与合并，不能代替这一步。七列旧决策表的 `merge` 与四列动作表一致，移动整个来源，不展开子项。

### Windows 与大目录续跑

- 第二轮按数量限制抽样，每个目录单元最多遍历 128 个目录、10,000 个条目。分组和候选去向也按固定上限核对，磁盘快慢不影响抽样截止位置。升级前因超时截断的旧任务包可能需要重新导出。
- 上级整理范围已开启 `allow_cache_cleanup` 时，可直接用 `scan <用户目录>/AppData/Local/Temp --json --size` 只读统计已授权的缓存。继承上级保护标记，不能在缓存内建立整理日志。
- 实时进度页从本次服务启动和最后一条进度记录中较晚的时间开始计时。续跑时保留历史时间，超过 5 分钟没有新记录才提示。刷新页面或切换语言不会重置计时。
- Windows 暂时无法核实单个子项的路径时，扫描跳过该项并继续，进度页只报告数量。查看 `scan --json` 的 `unverified-paths`（本层未核实项数）和 `--size` 的 `size-partial`（体积仅统计可读部分）。不要据此认定目录为空或写入永久保护标记。需要处理该项时，待占用解除后重新核实并预演。根目录或保护标记无法核实时停止操作。
- PowerShell 5.1 中盘根写成 `C:/`，避免引号与末尾反斜杠一起传给程序。使用 `decisions <根> --round-two --out <任务包.json>` 直接写 UTF-8。任务包放在整理范围外或状态目录，避免成为新的整理对象。系统盘继续遵守专门授权要求。
- `scan <根> --tree --size` 按已加载的可见文件体积排序，深入或翻页后会更新。单独的 `scan <目录> --size --json` 可递归统计允许查看的文件。工作台在清理模式自动显示「按体积查看」，普通整理可用 `ui <根> --size --open`。目录统计限时，每组最多观察 5,000 项。部分值标为 ≥，未知和空目录分开。逻辑大小会受硬链接、压缩和稀疏文件影响，同盘移动释放 0 字节。
- 旧分片里新受保护或变成链接的路径会从覆盖核对范围中排除，原始分片保留。检查 `coverage <根> --json` 的过时、错误和缺项，不要批量清空探针或清除保护。
- 活跃缓存的观察编号可能在两轮之间失效。检查回填结果，重新导出时省略 `--fresh`，只核对待处理或过期项，保留其他有效回答。不要复制新编号给旧回答。持续变化时先留在原位，提示用户关闭相关应用后再核对。

## S5 执行

### 预演

```bash
python tidy_file_tree.py apply /path --actions plan.tsv --dry-run --receipt plan.tidy-file-tree-receipt.json
```

预演会列出最终路径，包括同卷同名时分配的后缀。所有动作通过预检后，才将源身份、最终落点及动作表校验写入新清单。

### 预检（全部拦在动手之前）

```
路径超出源 root 或显式授权的跨卷目标根 → 拦
命中 PACKAGED 名字表  → 拦
命中 SECRET/FOREIGN/WORKSPACE/NO_TOUCH/ASK → 拦
跨盘（未显式允许）    → 拦
rename 的 dst 含分隔符 → 拦
```

### 核对改动

- 在方案页用「快速抽查」跨目录查看来源，每批最多 8 项。改正单项会更新草稿，提交该组反馈则由主代理重新规划。查看「风险与异常」时按类别进入对应条目，AI 意见冲突交主代理处理。
- 点预计去向里的分类，选择「调整目录结构」。选定分支后输入相对路径，可以改去向或合并到已有目录。默认保留下级目录，勾选合并才会去掉下级层次。先核对受影响的数量和已有草稿数量，再更新。撤销只还原草稿分配。
- 同一份决策文件再次保存后，「对比上一版」按相同单元集合列出分组的去向和状态变化。分组消失只保留计数。执行结果以「执行历史」里的「操作日志」为准。执行摘要按操作计数，撤回和重做另计。
- 实时工作台把编辑草稿保存在当前整理根对应的状态目录 `review/draft.json`。重启服务后重新核对安排，离线草稿只保存在浏览器内。反馈待处理时，批量采纳跳过相关分组，已有的人工安排仍需核对。草稿、反馈和目录偏好都不能代替执行前的预演与确认。

### 执行

```bash
python tidy_file_tree.py apply /path --actions plan.tsv --receipt plan.tidy-file-tree-receipt.json
```

从实时进度页打开「整理方案」，通过「查看和修改去向」逐项调整，或用「高级连线编辑」批量修改。核对后预演草稿中的移动和改名。普通目录由实时页面生成预演。系统盘根目录只保存动作表，回到对话后由宿主按已授权范围生成预演。请用户检查来源和最终落点。用户在当前整理对话里确认后，AI 用同一动作表和预演清单执行。离线工作台支持下载同格式的动作表。执行会先核对整份清单，遇到动作变更或预检拦截时停止，处理后重新预演。跨卷移动需在两次命令中都传 `--allow-cross-drive` 与 `--destination-root`，并使用目标卷上的现有目录。中断从源整理根运行 `recover`。

**动作类型只有三种**（没有删除）：

```
move     移文件/目录到目标
rename   改名
mkdir    建目录
```

### journal

每步写一条，追加，永不改写：

```
seq  run_id  ts  op  before  after  reason  status
```

**撤销也是操作，也写日志**，所以撤销本身可再撤销。

### 撤销

```bash
python tidy_file_tree.py undo --journal journal.tsv --last --dry-run
python tidy_file_tree.py undo --journal journal.tsv --run-id run-xxx
```

四种情况：

| 情况 | 行为 |
|---|---|
| 目标不在 | 跳过并记录，不报错 |
| 移动的原位置已有同名 | 记录冲突，保留现有两边 |
| rename 撤销时原名被占 | 改用 `<原名>_undone<扩展名>` |
| mkdir 撤销时目录非空 | 保留，记 skip |

### 中断恢复

```bash
python tidy_file_tree.py recover /path
```

执行到一半崩了，先恢复再继续。**不恢复就继续修改会留下不一致状态。**

---

## S6 覆盖检查

**每个阶段结束后必跑。**

```bash
python tidy_file_tree.py coverage /path
```

`coverage` 核对调查范围和单元清单。`progress` 将 `s6.scopeComplete`、`s4.pendingUnits`、`s4.userPending`、预演状态和 S5 实际执行结果分开显示。检查新出现的对象、未决问题和拦截项，只有执行日志才能证明动作已落地。用户有意暂缓的内容单独列出。

## 回归验证

```bash
python core/verify.py run cases/ --verbose
python core/verify.py coverage /path
```

**验的是"判断准不准"，不是"函数对不对"。**

函数可以全对，组合起来的判断仍可能错——VOCALOID 那个案例里，`name_stem` 和 `content_shape` 都没问题，是"信名字还是信内容"这个组合决策错了。

### 覆盖统计比通过率有用

```
总组数        22
已匹配        8  (36%)     ← 36% 说明规则包覆盖不足
未匹配        0  (0%)
需人工/AI     3  (14%)

未匹配的组（这些是规则包该补的）:
  某工具A · 某工具B · ...
```

---

## 标记

`_organize/markers.tsv`：

| kind | 语义 | 影响 |
|---|---|---|
| `FOREIGN` | 他人资产 | **从整理视野中完全消失**：不探测、不比较、不作为合并候选 |
| `WORKSPACE` | 未整理完 | 跳过，且不报"未整理" |
| `NO_TOUCH` | 明确不动 | 唯一免验证的例外 |
| `ASK` | 待用户回答 | 跳过，进待问清单 |
| `SECRET` | 凭据或隐私 | 不移动、不复制、不进 journal 路径 |
| `NOTE` | 纯备注 | 不影响动作 |

**skill 无法区分"乱"和"还没整理完"** —— 两者在文件系统上长得一模一样，区别只在人的意图里。

---

## 清理收押区（人工复核清单）

移进 `_待删除/` 不等于删除。执行器没有独立永久删除动作；用户之后手工删除的文件不能承诺可恢复。

### 按证据强度分三组

```
A 组 · 证据确凿      同内容多份、字节级比对通过
B 组 · 用户明示      用户说过"这个不要了"
C 组 · 仅供复核        不属于当前主题或疑似无用，但证据不足以处置
```

**三组必须分开列，分开确认。**

### C 组必须让用户看到具体内容

```
20181110_155135.mp4   2分14秒   QQ 群成员照片树轮播
20190628_101539.mp4   4分56秒   演示「我爱十八班.bat」
20190218_174741.mp4   损坏      无 moov，不可播放
```

**用户看到这些描述才知道那是什么。只给文件名等于没给。**

### 实现约束

```
× 不用 Remove-Item 直接删
✓ 将已确认的隔离移动写入 journal，并报告 A/B/C 清单供用户复核
✓ 永久删除由用户在复核后自行完成；整理执行器不执行该删除
✓ journal 仅记录可回滚的整理动作；它可能清理本次操作创建的空目录
✓ 跨卷移动仅在目标副本验证通过后才移除来源
```

**`executor.py` 没有删除能力，这是刻意的。**

---

## 边界清单

### 明确不做

```
不删除用户原有文件
不预建分类目录等填
不改用户已有文件夹的名字（除了零信息名）
不在证据不足时硬给结论
不把"重复"当"可以自己删"
不为孤件建顶层目录
不合并"看起来像"的东西
```

### 模型限制

按[内容分类与模型限制](SKILL.md#内容分类与模型限制)处理。汇总分片时核对排除依据。仅因模型限制返回的排除建议不得发布为 `skip` 或 `NO_TOUCH`。继续使用获准的证据，仍无法判断的单元保留在待核清单中。

---

## 命令速查

```bash
# 查看
python core/rules.py show              规则包内容
python tidy_file_tree.py scan /path          看浅层结构信号
python tidy_file_tree.py scan /path --size   按需递归统计大小和文件数
python tidy_file_tree.py coverage /path      覆盖检查

# 决策
python tidy_file_tree.py decisions /path --round-two    导出全部去向问题
python tidy_file_tree.py decisions /path --answers ai.json   回填
python tidy_file_tree.py ui /path --open      人看界面

# 执行
python tidy_file_tree.py apply /path --actions plan.tsv --dry-run --receipt plan.tidy-file-tree-receipt.json
python tidy_file_tree.py apply /path --actions plan.tsv --receipt plan.tidy-file-tree-receipt.json
python tidy_file_tree.py undo --journal j.tsv --last
python tidy_file_tree.py recover /path

# 验证
python core/verify.py run cases/
python core/verify.py coverage /path
```
