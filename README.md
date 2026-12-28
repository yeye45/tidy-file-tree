<div align="center">
  <img src="site/assets/readme-icon-rounded.webp" width="112" height="112" alt="TidyFileTree 项目图标"><br>
  <img src="site/assets/readme-wordmark.png" width="360" alt="TidyFileTree">
</div>
<p align="center">简体中文 | <a href="README.en.md">English</a></p>
<p align="center">
  <a href="https://www.python.org/downloads/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="MIT-NC License" src="https://img.shields.io/badge/License-MIT--NC-blue.svg"></a>
  <a href="https://github.com/yeye45/tidy-file-tree/actions/workflows/ci.yml"><img alt="GitHub Actions" src="https://img.shields.io/github/actions/workflow/status/yeye45/tidy-file-tree/ci.yml?label=actions"></a>
  <a href="https://yeye45.github.io/tidy-file-tree/"><img alt="Docs" src="https://img.shields.io/badge/docs-online-blue"></a>
</p>

**先看哪些文件应该放在一起，再决定它们去哪。**

TidyFileTree 是给 AI 助手用的文件整理 Skill，附带本地命令行工具和浏览器工作台。你可以让 AI 整理下载目录、软件合集或媒体库，先看预计去向，再挑出要改的地方。**加入草稿和预演都不会移动文件。**

[快速开始](#快速开始) · [使用指导](https://yeye45.github.io/tidy-file-tree/help.html) · [试用样本](#试用样本) · [核对整理方案](#核对整理方案) · [清理腾空间](#清理腾空间) · [命令行参考](#命令行参考) · [项目网站](https://yeye45.github.io/tidy-file-tree/)

![工作台示例，7 项建议中有 6 项移动、1 项保持原位，右上角可打开使用指导](site/assets/board-zh.png)

图中的 7 项建议里，6 项将分别放到「学习资料」「视频」「软件安装包」，1 项保持原位。先点「快速抽查」核对几个例子，满意后点「将 7 项加入草稿」。预演时只会列出需要移动的 6 项。

## 快速开始

### 让 AI 帮你整理

在支持本地工具和 Skill 的 AI 助手中加载 [SKILL.md](SKILL.md)。使用源码时保留整个仓库，确保助手能运行 Python 3.9 或更高版本。已安装命令行工具时，用 `tidy-file-tree skill-path` 找到 Skill 目录。

把下面的路径换成自己的，发给助手即可。

> 请用 tidy-file-tree 整理 `D:\ToSort`。课程按主题放，配套字幕和视频放在一起，保留软件安装包。先给我看整理方案。不确定的留在原处，等我核对预演并确认后再移动或改名。

1. **第一轮找出不能拆开的文件。** 助手可并行调查各个目录，识别完整项目、分卷压缩包或一部影片及其字幕。
2. **第二轮决定去向。** 助手跨目录核对关联，建议保留原位、移入已有目录、新建分类或暂缓。你从实时进度页打开「整理方案」，核对这些建议。

模型和子代理由宿主助手调度。Python 收集目录和文件线索，检查遗漏与冲突，提供预演、执行和撤销。单独安装命令行工具不会启动 AI。

### 安装命令行工具

```bash
git clone https://github.com/yeye45/tidy-file-tree.git
cd tidy-file-tree
python -m pip install .
tidy-file-tree --help
```

**更新已有安装**时，在仓库目录运行 `git pull --ff-only`。如果之前用 pip 安装过，再运行 `python -m pip install --upgrade .`。重启实时进度页即可加载新版工作台。已经导出的离线 HTML 需要重新生成，更新前请先导出未保存的修改。

也可以在仓库根目录把下文的 `tidy-file-tree` 换成 `python tidy_file_tree.py`。只想看看目录结构时，运行下面的只读命令。浏览器会打开目录列表，可切换到「目录关系图」或「空间占用」。

```powershell
tidy-file-tree scan "D:\ToSort" --tree
```

### 试用样本

在仓库根目录运行下面的 PowerShell 命令。它会在用户主目录下新建一个独立的演示目录，写入虚构数据，然后打开离线工作台。

```powershell
$demoName = "tidy-file-tree-demo-" + [guid]::NewGuid()
$demo = New-Item -ItemType Directory -Path (Join-Path $HOME $demoName)
python tests/make_fixture.py $demo.FullName
tidy-file-tree ui (Join-Path $demo.FullName "root") --open
```

样本没有预填 AI 判断，初次打开可能还没有可采纳的去向。点「查看和修改去向」，搜索 `unit-0`，点第一项的「修改」，选「保持原位」。再打开这一项，试试「撤销这项安排」。上方截图展示的是 AI 已经给出建议的另一个虚构示例。

## 核对整理方案

| 你想做什么 | 在工作台怎么操作 |
| --- | --- |
| 先看大概 | 「预计去向」按顶层文件夹汇总。点进去看示例，或用「快速抽查」每次看最多 8 项。 |
| 只改某个文件 | 点「查看和修改去向」，搜索或筛选，每页 16 项。选已有目录、填新目录的相对路径，或留在原处。 |
| 想换一种分法 | 点「修改整理要求」或「请 AI 重新考虑这一组」。提交后回到对话，请助手读取反馈并更新受影响的分组。离线时把下载的反馈文件交给助手。 |
| 还没想好 | 「可以稍后决定」里的问题可以跳过。没有安排的项目会留在原处。 |
| 大部分建议都合适 | 点「将 … 项加入草稿」。其中可能包含保留原位的项目，预演只列出草稿中的移动和改名。 |
| 检查方案变化 | 「风险与异常」可定位需要复核的项目。「对比上一版」比较最近两次保存的方案，不含人工草稿。 |

**下次接着整理**时，重新启动同一目录的进度页并打开工作台。实时工作台会在本机保存草稿，重启后会重新核对已保存的安排。缺少可核实来源的选择只在当前页面保留。离线工作台的草稿保存在当前浏览器里。若提示保存失败，请先导出再刷新。

**提交反馈前**，展开「本次反馈范围」，核对来源节点、分组、整理单元和观察依据。一个视频和配套字幕可以是同一个整理单元。依据按页面上的判断说明去重计数，不能用来推算扫描了多少文件。如果只想调整一组，从该组点「请 AI 重新考虑这一组」。

**提交反馈后**，批量采纳会跳过等待 AI 更新的分组，已有草稿保持不变。回到对话请助手更新方案，再核对这些分组。离线页面只在当前标签页会话中记住待更新范围，关闭后请打开助手更新的版本。想让下次整理同一目录时也沿用一条要求，在实时页面把它存为「目录偏好」。

<details>
<summary>需要批量调整目录结构时</summary>

在分类里点「调整目录结构」可合并分支或去掉下级层次。「高级连线编辑」提供批量调整和整理前后对比。

「全范围采纳」会包含筛选结果之外的组及已核实的原位保留建议。「仅采纳筛选结果」只处理匹配的组。两者都会跳过已部分安排、待核实、有冲突、需要你选择或仅供复核的组。一次撤销可还原整批草稿。

</details>

### 预演和执行

1. 从实时工作台发起预演。离线时点「下载方案，交给 AI 预演」。以系统盘根目录为整理范围时，实时工作台也会先保存动作表，请回到对话让助手生成预演。
2. 核对原路径、最终落点和拦截原因。尤其注意重名文件的实际落点。若改过草稿，重新预演。
3. 只在满意后回到对话，明确确认执行这份预演。执行后可在「历史文件管理器」按旧目录结构查找文件现在的位置。[命令行参考](#命令行参考)里也有撤销预演命令。

## 清理腾空间

选择「清理腾空间」后，方案首页会优先显示已统计的较大项目。点「按体积查看」继续排查。下图中的聊天记录占 8.6 GiB，把它移到同一个卷上的另一个文件夹，**释放空间仍为 0 字节**。

![示例中聊天记录可考虑应用内迁移，构建缓存只统计到至少 2.5 GiB](site/assets/readme-space-zh.png)

- `≥` 表示只统计了一部分。目录树里上级已包含子目录，计算总量时不要重复相加。
- 应用内迁移、清缓存和项目工具清理需要单独核实和确认。执行器不提供独立删除动作，采纳整理建议不会自动清缓存。
- 只想看大小时用 `tidy-file-tree scan "D:\ToSort" --tree --size`。普通整理方案也可用 `tidy-file-tree ui "D:\ToSort" --size --open` 补充限时统计。

## 命令行参考

<details>
<summary>查看进度、导出第二轮任务和处理反馈</summary>

用 `tidy-file-tree setup ask "D:\ToSort"` 查看目标、偏好和保护范围问题，准备好答案后用 `tidy-file-tree setup apply "D:\ToSort" setup.json` 保存。运行 `tidy-file-tree progress "D:\ToSort"` 并保持进程运行，浏览器会显示当前进度和下一步。

助手按[第一轮模板](references/probe-task.md)完成调查后，在整理范围外的工作目录运行以下命令。PowerShell 5.1 请用 `--out` 直接写 UTF-8 任务包。

```powershell
tidy-file-tree coverage "D:\ToSort" --json
tidy-file-tree decisions "D:\ToSort" --round-two --fresh --out tasks.json
```

由助手按[第二轮模板](references/grouping-task.md)处理 `tasks.json`，生成 `answers.json` 后再回填。续跑时，导出和回填都去掉 `--fresh`，核对已过期或缺失的回答。

```powershell
tidy-file-tree decisions "D:\ToSort" --answers answers.json --fresh
tidy-file-tree ui "D:\ToSort" --no-open
```

从实时进度页打开方案。用户提交修改要求后，用 `tidy-file-tree decisions "D:\ToSort" --feedback` 查看待处理反馈。指定 `--feedback ID --out revised.json` 可将对应的局部任务包直接写为 UTF-8。用实际反馈 ID 替换 `ID`，再按[局部重排流程](references/grouping-task.md#读取反馈与局部重排)更新。若需独立打开离线工作台，用 `tidy-file-tree ui "D:\ToSort" --open`。各页面可切换中英文，也可传入 `--lang en`。

</details>

<details>
<summary>用下载的动作表预演、执行和查看历史</summary>

在动作表所在目录运行预演。每次预演使用新的清单文件名。

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --dry-run --preview-html plan.html --receipt plan.tidy-file-tree-receipt.json
```

打开 `plan.html` 核对。确认执行后，使用同一份动作表和预演清单。

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --receipt plan.tidy-file-tree-receipt.json
```

用 `history` 查看记录。加 `--serve` 代替 `--open` 可实时检查文件是否仍在，并在资源管理器中定位。最后一条命令仅预演撤销最近一批操作。

```powershell
tidy-file-tree history "D:\ToSort" --open
tidy-file-tree undo --journal "D:\ToSort\_organize\journal.tsv" --last --dry-run
```

</details>

## 限制与安全说明

- 主要依据文件名和目录结构，不分析照片画面或音视频内容。导出的任务包可能含有私人路径，分享前请检查。
- 普通任务的状态保存在 `<整理根目录>\_organize\`。可用 `markers` 管理 `NO_TOUCH`、`WORKSPACE`、`FOREIGN` 和 `SECRET`。把他人目录标为 `FOREIGN` 后，扫描和整理都会跳过整棵子树。
- Windows 系统盘可先用 `tidy-file-tree scan C:/ --tree --depth 3` 只读查看。优先选具体子目录。确需整理系统盘根目录时，经用户明确同意后再加 `--allow-system-drive`，任务状态写入 `%LOCALAPPDATA%`。系统保护仍然生效。
- 保护区、凭据标记、链接和重解析点会拦截相关操作。日志不能替代备份。文件被外部改动或状态无法验证时，请先人工核对。
- 集成测试覆盖 Windows PowerShell 5.1 和 PowerShell 7。macOS、Linux、真实断电和硬件损坏场景尚未实机验证。

## 使用指导

[中文使用指导](https://yeye45.github.io/tidy-file-tree/help.html)提供[首次整理示例](https://yeye45.github.io/tidy-file-tree/help.html#first)和[常见问题](https://yeye45.github.io/tidy-file-tree/help.html#faq)。下载仓库后，在浏览器打开 `site/help.html` 即可离线阅读。实时进度页可以展开「第一次使用？查看三步指导」，工作台顶部有「使用指导」。填写反馈时点「范围怎么算？」可查看解释，关闭帮助后继续填写。

## 深入使用

[完整流程](FLOW.md) · [助手使用规则](SKILL.md) · [反馈指南](FEEDBACK.md)

<details>
<summary>AI 回填、抽样检查、跨卷移动和中断处理</summary>

### AI 回填

`--round-two` 导出全部去向任务，`--need-ai` 仅筛疑难项。扫描树也可导出带冲突和命名样例的问题，导入回答只更新树上的草稿。按需展开时每页默认加载 200 个子目录，每层最多检查 50,000 个条目。遇到截断提示，可改扫较小的子目录。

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
```

核对跨卷预演并确认后，再单独执行下面的命令。

```powershell
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --receipt cross.json
```

也可使用 `scripts/apply.ps1` 的 `-AllowCrossDrive -DestinationRoot`。工具先验证暂存副本，再发布目标并核对原件。遇到重解析点、硬链接、备用数据流、扩展属性、权限不匹配或目标重名时，工具会停止移动。

</details>

## 测试与反馈

用 `python -B -m unittest discover -s tests -v` 运行测试。分类样本见 [baseline](cases/baseline.json)。

反馈前请查看 [反馈指南](FEEDBACK.md)。脱敏摘要在本地生成，不会联网或上传。你可以自行决定提交哪些信息。

## License

本项目采用 [MIT-NC 非商业许可](LICENSE)。允许非商业使用、修改和分发，须保留版权及许可声明。商业使用须事先取得版权所有者的书面许可。

版权所有 © 2026 yeye45。
