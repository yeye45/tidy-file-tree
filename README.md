<div align="center">
  <img src="site/assets/readme-icon-rounded.webp" width="112" height="112" alt="TidyFileTree 项目图标"><br>
  <img src="site/assets/readme-wordmark.png" width="360" alt="TidyFileTree">
</div>
<p align="center">简体中文 | <a href="README.en.md">English</a></p>
<p align="center">
  <a href="https://www.python.org/downloads/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-green.svg"></a>
  <a href="https://github.com/yeye45/tidy-file-tree/actions/workflows/ci.yml"><img alt="GitHub Actions" src="https://img.shields.io/github/actions/workflow/status/yeye45/tidy-file-tree/ci.yml?label=actions"></a>
  <a href="https://yeye45.github.io/tidy-file-tree/"><img alt="Docs" src="https://img.shields.io/badge/docs-online-blue"></a>
</p>

**按目录结构整理文件。先预览，确认后再移动。**

TidyFileTree 是面向下载目录、软件合集和媒体库的开源整理工具。它收集目录结构与命名线索，帮助你或 AI 代理识别文件用途、归组并建议去向。你可以在浏览器工作台确认去向，预演移动或改名，并用执行日志撤销或恢复操作。

[项目网站](https://yeye45.github.io/tidy-file-tree/) · [快速开始](#快速开始) · [试用样本](#试用样本) · [完整流程](FLOW.md) · [使用说明](SKILL.md)

[![TidyFileTree 整理流程：扫描结构、核对分组、预演动作、确认执行](site/assets/readme-workflow-zh.webp)](site/assets/readme-workflow-zh.webp)

## 快速开始

### 在宿主 Agent 中使用 Skill

让宿主加载本仓库的 [SKILL.md](SKILL.md)，保留同目录的 `FLOW.md` 和 `references/`。源码可以直接运行 `python tidy_file_tree.py`。已安装 wheel 时，用 `tidy-file-tree skill-path` 找到完整的 Skill 目录，再按宿主的方式加载。安装命令行工具不会自动启用宿主或创建子代理。

第一轮由宿主并行调查各个目录，识别不可拆的最小单元。第二轮从全局判断哪些单元相关、放在哪里。Python 提供证据、范围核对、预演、执行和撤销。

### 单独使用命令行工具

需要 Python 3.9 或更新版本。Windows PowerShell 用户也可使用 `scripts/` 封装。从旧版升级时，请先卸载原来用 pip 安装的软件包。

```bash
git clone https://github.com/yeye45/tidy-file-tree.git
cd tidy-file-tree
python -m pip install .
tidy-file-tree --help
```

### 试用样本

用虚构样本体验整理方案和明细工作台。

```powershell
$demo = New-Item -ItemType Directory -Path ("tidy-file-tree-demo-" + [guid]::NewGuid())
python tests/make_fixture.py $demo.FullName
tidy-file-tree ui (Join-Path $demo.FullName "root") --open
```

## 整理流程

1. **查看目录。** 运行 `tidy-file-tree scan "D:\ToSort" --tree`，在浏览器查看只读交互式目录树（支持自由缩放、拖动、宽分支折叠、按需逐级下钻展开）、目录类型与剧集草稿。
2. **确定范围、清点与追踪进度。** 用 `tidy-file-tree setup ask <目录>` 查看目标（整理归类 vs 清理腾空间）、分类偏好及保护路径的问题，再用 `tidy-file-tree setup apply <目录> answers.json` 保存答案。让宿主代理按 [SKILL.md](SKILL.md) 先识别最小整理单元，再判断去向。运行 `tidy-file-tree progress <目录>` 查看两轮进度与下一步建议。「目录浏览」可查每个目录的单元数和涉及的分组，「技术详情」可查 S0–S6 阶段记录。用 `tidy-file-tree coverage <目录>` 查漏。
3. **核对方案。** 运行 `tidy-file-tree decisions <目录>` 和 `tidy-file-tree ui <目录> --no-open`。从实时进度页点「整理方案」，查看预计去向和 AI 整理思路。点击目标目录看示例或搜索明细。在「需你决定」中处理待选问题，采纳已核实的建议后点「预演草稿」。未安排的项目留在原位。
4. **核对并确认。** 预演页会列出每项操作的来源、预计落点和拦截原因。核对通过后，在当前整理对话中确认执行这份预演。

「查看明细与连线」支持逐项调整、按去向查看和整理前后对比。「全范围采纳」包括筛选结果之外的组和已核实的原位保留建议。「仅采纳筛选结果」只处理筛选匹配的组。两者都跳过已部分安排、待核实、意见冲突、需要你选择和仅供复核的组。一次撤销可还原整批草稿。草稿不会移动文件，重名时请以正式预演显示的落点为准。

整理思路、示例和共同问题由宿主 Agent [随第二轮回答提供](references/grouping-task.md#方案摘要与共同问题)。在「需你决定」比较目录示例，选一个方案或输入自己的要求。也可以从分类或总览点「修改整理要求」。实时模式把反馈保存在任务状态目录的 `review/` 下，回到整理对话让 Agent [读取反馈并局部重排](references/grouping-task.md#读取反馈与局部重排)。离线模式可下载反馈文件交给 Agent。提交反馈不会改动草稿或文件。点「直接调整本地草稿」则在浏览器内修改本次选择。

大目录可以先点「快速抽查」，每批最多 8 项。点分类里的「调整目录结构」可改去向、合并分支或去掉下级层次。草稿保存在当前浏览器，大草稿使用 IndexedDB。若出现保存失败提示，请先导出再刷新。

「风险与异常」按类别定位问题。「对比上一版」只对比最近两次保存的方案，不含浏览器草稿。执行后从历史页查看实际操作摘要和主要去向。

普通反馈只用于本次规划。实时页面的「目录偏好」可单独保存、编辑或移除当前根目录的长期偏好。下一次规划时 Agent 会读到这些偏好，当前方案保持不变。离线页面不包含这份偏好清单。

独立操作时，也可以用 `tidy-file-tree ui <目录> --open` 打开离线工作台，下载动作表，再用下面的命令生成预演和核对清单。

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --dry-run --preview-html plan.html --receipt plan.tidy-file-tree-receipt.json
```

打开 `plan.html` 核对原路径、最终落点和拦截项，确认后使用同一份清单执行。

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --receipt plan.tidy-file-tree-receipt.json
```

执行后可以打开**历史文件管理器**（按整理前的旧目录结构一层层浏览文件现在去哪了）或操作日志，也可以预演撤销最近一批操作：

```powershell
# 生成离线 history.html（内置「历史文件管理器」与「操作日志」双视图）
tidy-file-tree history "D:\ToSort" --open

# 或启动本地实时历史文件管理器（支持一键在系统资源管理器中定位现位置）
tidy-file-tree history "D:\ToSort" --serve

# 预演撤销最近一批操作
tidy-file-tree undo --journal "D:\ToSort\_organize\journal.tsv" --last --dry-run
```

审批由你完成。预演清单会核对源文件身份和最终落点。

## 功能一览

| 功能 | 用途 |
| --- | --- |
| 交互式目录判断树 | 自由缩放、拖动与逐级下钻展开，用目录和文件名线索识别候选类型与剧集草稿 |
| 实时分阶段进度看板 | `progress` 展示两轮判断进度、覆盖率、待选项与执行记录，技术详情保留 S0–S6 |
| AI 协作与连线工作台 | 导出问题、导入回答，可视化拍板分组与单目录决策，透明展示受保护跳过项 |
| 预演、执行与记录 | 预览路径变化与拦截项，使用同一份 JSON 清单核对后执行 |
| 历史文件管理器与回滚 | 像资源管理器一样浏览整理前的旧目录，追踪多跳/父目录迁移现位置；`--serve` 支持一键在资源管理器定位，并可随时撤销或中断恢复 |
| 多层安全护栏 | `NO_TOUCH` / `WORKSPACE` / `FOREIGN` / `SECRET` 标记、系统盘 `--allow-system-drive` 保护、工具链/环境变量防护与显式动作表 |
| 中英文界面 | 工作台、目录树、进度看板与历史页均支持中英文切换，也可用 `--lang en` 启动 |

## 深入使用

查看 [完整流程](FLOW.md)、[代理规则](SKILL.md)、[反馈指南](FEEDBACK.md) 和 [限制与安全说明](#限制与安全说明)。跨卷示例、receipt 细节、动作表格式及高级恢复说明见下方折叠章节。

<details>
<summary>高级操作与安全边界</summary>

### AI 复核、保护标记与系统盘模式

`tidy-file-tree decisions <目录> --round-two` 导出全部去向任务，用 `--answers` 回填。新任务加 `--fresh`，`--need-ai` 仅筛疑难项。浏览器扫描树也可导出带冲突和命名样例的 AI 问题，再把回答导入对应节点。扫描树的回答只更新草稿。保护标记可通过 `tidy-file-tree markers <目录> --action add ...` 或 `scripts/markers.ps1` 写入 `_organize/markers.tsv`，包括 `NO_TOUCH`、`WORKSPACE`、`FOREIGN` 和 `SECRET`。整理系统盘根目录（如 `C:\`）时需显式传入 `--allow-system-drive`，运行状态会安全隔离写入 `%LOCALAPPDATA%` 而非污染系统盘根目录。

将他人的目录标成 `FOREIGN` 后，扫描和整理会跳过整棵子树。目录树按需展开时默认每页加载 200 个子目录，每层最多检查 50,000 个条目。看到截断提示时，可直接选取更小的子目录重新扫描。

回答时用 `mode` 区分保留（`keep`）、移动到已有目录（`move` 和 `target`）、建议新建分类（`new` 和 `newName`）和暂缓（`uncertain`）。仅填写类别和标签不会产生移动或新建建议。

复核问题的 `sampleScope` 对应 `nameSummary` 中的文件名摘要。导出内容可能含私人文件名，分享前请检查。重新运行时，工具会检查 `observationId` 和当前目标的有效性，再决定是否沿用已保存的回答。

每次生成决策或工作台时，文件计数、内容采样和名称摘要可以在内存中共享完整的目录列表。下次运行会重新读取目录。若规则已圈定候选范围，新增无关目录通常不会让已确认的保留或候选内移动建议失效。没有匹配候选、目标在候选范围外或建议新建目录时，仍需核对完整的候选列表。

### 抽样检查分类建议

从同一份 S4 快照抽样并评分。先运行第一行，人工填写样本，再运行第二行。

```powershell
tidy-file-tree verify sample "D:\ToSort\_organize\decisions.json" --count 100 --seed 0 --out sample.json
tidy-file-tree verify score "D:\ToSort\_organize\decisions.json" sample.json
```

将每组的 `expectedMode` 填为 `keep`、`move`、`new` 或 `uncertain`。移动或新建时还需在 `expectedTarget` 填写相对整理根目录的目标路径，耗时可填入 `reviewSeconds`。`sampleAccuracy` 和 `wrongMoveRate` 只统计有明确标注和可用建议的抽样组，不能据此推算整个目录的准确率。

### 分批执行与中断

给 `apply` 加上 `--json` 可读取执行摘要。批间主动停止时 `stopped` 返回 0，输入流结束时 `eof` 返回非零。自动化流程请同时检查 `status`、`remaining` 和 `blocked`。若执行中断，先查看 `progress` 和操作历史，再为剩余动作重新预演。实际执行的批次计数保存在状态目录的 `apply-state.json` 中。

### 预演清单与 HTML 预览

`--receipt` 在预演时写出源身份和最终落点，正式执行必须使用同一份 JSON。遇到拦截项、源被替换或落点变化时，会在移动开始前停止。清单放在现有工作目录，每次重新预演使用新文件名。加 `--preview-html plan.html` 可生成浏览器预览。

### 动作表

动作表使用制表符分隔的四列 `op`、`src`、`dst`、`reason`。`move` 的 `dst` 是目标目录，`rename` 使用新文件名，`mkdir` 使用绝对路径。拆分目录时，先清点最小单元和确认每组去向，再生成具体的移动动作。

### 跨卷移动

跨卷移动支持 Windows 本地固定 NTFS 卷。目标必须是另一卷上已存在的目录，预演和执行时都要显式授权目标根。

```powershell
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --dry-run --receipt cross.json
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --receipt cross.json
```

也可使用 `scripts/apply.ps1` 的 `-AllowCrossDrive -DestinationRoot`。工具先验证暂存副本，再发布目标并核对原件。重解析点、硬链接、备用数据流、扩展属性或权限不匹配会停止；目标同名对象会拦截。

### 限制与安全说明

- 文件名与目录结构是主要证据；不分析照片画面或音视频内容。
- 删除不是独立动作；凭据标记、保护区、链接和重解析点会阻止相关操作。
- 日志不是备份。对象被外部修改或状态无法证明时，需要人工核对。
- Windows PowerShell 5.1/7 已做集成测试；macOS/Linux 尚未实机验证。
- 大目录扫描可能较慢；工具标记损坏或不完整文件但不修复。
- 故障测试覆盖进程中断和模拟写入失败，未验证真实断电或硬件损坏。

</details>

## 测试与反馈

运行测试：`python -B -m unittest discover -s tests -v`。分类样本见 [baseline](cases/baseline.json)。

反馈前请查看 [反馈指南](FEEDBACK.md)。脱敏摘要在本地生成，不会联网或上传；是否提交由你手动决定。

## License

[MIT](LICENSE)
