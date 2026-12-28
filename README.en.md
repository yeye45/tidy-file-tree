<div align="center">
  <img src="site/assets/readme-icon-rounded.webp" width="112" height="112" alt="TidyFileTree project icon"><br>
  <img src="site/assets/readme-wordmark.png" width="360" alt="TidyFileTree">
</div>
<p align="center"><a href="README.md">简体中文</a> | English</p>
<p align="center">
  <a href="https://www.python.org/downloads/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="MIT-NC License" src="https://img.shields.io/badge/License-MIT--NC-blue.svg"></a>
  <a href="https://github.com/yeye45/tidy-file-tree/actions/workflows/ci.yml"><img alt="GitHub Actions" src="https://img.shields.io/github/actions/workflow/status/yeye45/tidy-file-tree/ci.yml?label=actions"></a>
  <a href="https://yeye45.github.io/tidy-file-tree/en.html"><img alt="Docs" src="https://img.shields.io/badge/docs-online-blue"></a>
</p>

**See what belongs together before deciding where it goes.**

TidyFileTree is a Skill for AI assistants, with a local CLI and a browser workspace. Ask your assistant to organize downloads, software collections, or media libraries. Review the proposed folders, change individual destinations, and leave unresolved items where they are. **Editing a draft or previewing it leaves your files in place.**

[Quick start](#quick-start) · [User guide](https://yeye45.github.io/tidy-file-tree/help.en.html) · [Try the sample](#try-the-sample) · [Review a plan](#review-a-plan) · [Free up space](#free-up-space) · [CLI reference](#cli-reference) · [Website](https://yeye45.github.io/tidy-file-tree/en.html)

![Workspace with six suggested moves, one item to keep in place, and the user guide at the top right](site/assets/board-en.png)

In this example, six items go into Learning, Videos, and Installers. One stays in place. Select **Quick spot check** to check a few examples, then **Add 7 items to draft** if you agree. The preview will list only the six moves.

## Quick start

### Ask your assistant to organize a folder

Load [SKILL.md](SKILL.md) in an AI assistant that supports Skills and local tools. If you use the source checkout, keep the repository together and make sure the assistant can run Python 3.9 or newer. If you installed the CLI, run `tidy-file-tree skill-path` to locate the bundled Skill.

Replace the path below with your own and send this request to your assistant.

> Use tidy-file-tree to organize `D:\ToSort`. Group courses by topic, keep subtitles with their videos, and save the installers. Show me the plan first. Leave uncertain items in place. Wait for me to review and approve the preview before moving or renaming anything.

1. **Identify what must stay together.** The assistant can inspect folders in parallel to identify complete projects, multipart archives, and videos with their subtitles.
2. **Choose destinations across folders.** The assistant checks how the items relate to each other and suggests keeping them in place, moving them to existing folders, creating new categories, or deferring a decision. Open the plan from the live progress page to review the result.

The host assistant manages models and any subagents. Python collects evidence, checks for omissions and conflicts, and handles previews, execution, and undo. Installing the CLI alone does not start an AI model.

### Install the CLI

```bash
git clone https://github.com/yeye45/tidy-file-tree.git
cd tidy-file-tree
python -m pip install .
tidy-file-tree --help
```

**Updating an existing installation?** Run `git pull --ff-only` in the repository. If you used pip to install the CLI, run `python -m pip install --upgrade .` again. Restart the live progress server to load the new workspace. Export any unsaved edits before updating and regenerate existing offline HTML files.

From the repository root you can also substitute `python tidy_file_tree.py` for `tidy-file-tree` in the examples. To explore a folder first, run this read-only scan. The browser opens a folder list with views for the directory tree and storage usage.

```powershell
tidy-file-tree scan "D:\ToSort" --tree --lang en
```

### Try the sample

Run these PowerShell commands from the repository root. They create a separate folder under your home directory, populate it with fictional data, and open the offline workspace.

```powershell
$demoName = "tidy-file-tree-demo-" + [guid]::NewGuid()
$demo = New-Item -ItemType Directory -Path (Join-Path $HOME $demoName)
python tests/make_fixture.py $demo.FullName
tidy-file-tree ui (Join-Path $demo.FullName "root") --lang en --open
```

The sample comes without AI answers, so you may see no suggested destinations yet. Open **Review and edit destinations**, search for `unit-0`, click **Edit** on the first result, and select **Keep in place**. Reopen the item and try **Remove from draft**. The screenshot above shows a separate fictional example after AI review.

## Review a plan

| What you want to do | Where to start |
| --- | --- |
| Get an overview | **Destinations** groups items by top-level folder. Open a folder for examples or choose **Quick spot check** to review up to eight items at a time. |
| Change one item | **Review and edit destinations** lets you search and filter 16 items per page. Pick an existing folder, enter a new relative path, or keep the item in place. |
| Change the organizing rules | Choose **Revise instructions** or **Ask AI to reconsider this group**. After submitting, return to chat and ask the assistant to read the feedback and update the affected groups. If offline, give it the downloaded feedback file. |
| Decide later | Skip any question under **Optional decisions**. Unassigned items stay where they are. |
| Accept the suggestions | Choose **Add … items to draft**. The count can include items that stay in place. Only moves and renames appear in the preview. |
| Check what changed | **Risks and issues** identifies items to review. **Compare previous plan** compares the two latest saved plans, excluding manual drafts. |

**To resume later**, restart the progress page for the same folder and open the workspace. The live workspace saves your draft on this computer and rechecks saved assignments when you return. Choices without verified sources last only until you leave the page. Offline drafts stay in the current browser. If saving fails, export your changes before refreshing.

**Before submitting feedback**, check the source nodes, groups, planning units, and evidence in the scope summary. A video and its subtitles can form a single unit. The evidence count tells you how many distinct explanations appear on the board. To limit your request to one group, select **Ask AI to reconsider this group** from that group.

**After you submit feedback**, bulk acceptance skips groups awaiting an AI update. Your existing draft stays intact. Ask the assistant to update the plan in chat, then review the affected groups. Offline pages remember pending groups only for the current tab session. If you close the tab, open the updated plan from the assistant. To reuse an instruction next time, save it under **Folder preferences** in the live workspace for this root.

<details>
<summary>Adjust multiple folders at once</summary>

Open a category to merge branches or flatten a level. The **Advanced connection editor** supports bulk edits and a before-and-after comparison.

Accepting suggestions across the entire scope includes groups outside the current filter and verified suggestions to keep items in place. Accepting only filtered results limits the change to matching groups. Both skip partially assigned groups, conflicts, and groups awaiting verification, a choice, or review. One undo restores the entire draft batch.

</details>

### Preview and apply

1. Request a preview in the live workspace. If offline, choose **Download plan for AI preview**. For a Windows system drive root, the live workspace also saves an actions table first. Return to chat and ask your assistant to preview it.
2. Check original paths, final destinations, and blocked actions. Pay particular attention to name collisions. Generate a new preview after editing the draft.
3. Once satisfied, explicitly approve that preview in chat. After execution, use **History Explorer** to find a file by its old folder. The [CLI reference](#cli-reference) also shows how to preview an undo.

## Free up space

When you choose to free up space, the plan highlights the largest measured items. Select **Largest groups** to investigate further. The chat history below occupies 8.6 GiB. Moving it to another folder on the same volume **frees 0 bytes**.

![Storage example showing an in-app transfer suggestion for chat history and a partially measured build cache of at least 2.5 GiB](site/assets/readme-space-en.png)

- `≥` means the measurement is partial. Parent folder sizes already include their children, so avoid adding them together.
- In-app transfers, cache removal, and project cleanup tools need separate review and confirmation. The executor has no standalone delete action. Accepting a plan does not clear caches.
- To inspect sizes, run `tidy-file-tree scan "D:\ToSort" --tree --size --lang en`. To add time-limited measurements to an ordinary plan, use `tidy-file-tree ui "D:\ToSort" --size --lang en --open`.

## CLI reference

<details>
<summary>Track progress, export round two, and process feedback</summary>

Use `tidy-file-tree setup ask "D:\ToSort"` to review goals, preferences, and protected paths. Save your answers with `tidy-file-tree setup apply "D:\ToSort" setup.json`. Keep `tidy-file-tree progress "D:\ToSort" --lang en` running for live status and next steps.

After the assistant finishes the [first round](references/probe-task.md), run these commands from a working directory outside the folder being organized. Use `--out` to write UTF-8 directly in PowerShell 5.1.

```powershell
tidy-file-tree coverage "D:\ToSort" --json
tidy-file-tree decisions "D:\ToSort" --round-two --fresh --out tasks.json
```

Have the assistant process `tasks.json` using the [second-round instructions](references/grouping-task.md). Once it produces `answers.json`, import the answers. When resuming, omit `--fresh` from both export and import and check for stale or missing answers.

```powershell
tidy-file-tree decisions "D:\ToSort" --answers answers.json --fresh
tidy-file-tree ui "D:\ToSort" --lang en --no-open
```

Open the plan from the live progress page. After submitting a change request, use `tidy-file-tree decisions "D:\ToSort" --feedback` to list pending feedback. Use `--feedback ID --out revised.json` with the actual feedback ID to export the affected tasks as UTF-8, then follow the [replanning instructions](references/grouping-task.md#读取反馈与局部重排). For a standalone offline workspace, use `tidy-file-tree ui "D:\ToSort" --lang en --open`. You can switch between Chinese and English in the browser.

</details>

<details>
<summary>Preview a downloaded actions table, apply it, and view history</summary>

Run the preview from the directory containing the downloaded table. Choose a new receipt filename for each preview.

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --dry-run --preview-html plan.html --receipt plan.tidy-file-tree-receipt.json
```

Open `plan.html` and check it. Once you have approved the preview, use the same table and receipt to apply it.

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --receipt plan.tidy-file-tree-receipt.json
```

Use `history` to review the log. Replace `--open` with `--serve` for live file checks and the option to reveal files in Explorer. The last command only previews undoing the latest batch.

```powershell
tidy-file-tree history "D:\ToSort" --lang en --open
tidy-file-tree undo --journal "D:\ToSort\_organize\journal.tsv" --last --dry-run
```

</details>

## Limits and safety notes

- The main evidence comes from filenames and directory structure. The tool does not analyze images, audio, or video content. Check exported tasks for private paths before sharing.
- Ordinary runs store state in `<root>\_organize\`. Use `markers` to manage `NO_TOUCH`, `WORKSPACE`, `FOREIGN`, and `SECRET`. Mark someone else's folder as `FOREIGN` to exclude its entire subtree from scans and organization.
- On Windows, start with `tidy-file-tree scan C:/ --tree --depth 3 --lang en` for a read-only look. Prefer a specific subfolder. Organizing the system drive root requires explicit user consent and `--allow-system-drive`. State is stored under `%LOCALAPPDATA%` and system protections stay active.
- Protected areas, credential markers, links, and reparse points block affected operations. The journal cannot replace backups. Check externally modified files or unverifiable state manually.
- Integration tests cover Windows PowerShell 5.1 and PowerShell 7. Testing has yet to cover macOS and Linux on physical machines, hardware failures, or actual power loss.

## User guide

The [user guide](https://yeye45.github.io/tidy-file-tree/help.en.html) includes a [sample request](https://yeye45.github.io/tidy-file-tree/help.en.html#first) and [answers to common questions](https://yeye45.github.io/tidy-file-tree/help.en.html#faq). Open `site/help.en.html` in a browser to read it offline. The progress page has a three-step guide. On the board, select **User guide** or **How is scope counted?** while writing feedback. Closing help preserves the text you entered.

## More detail

[Workflow guide](FLOW.md) · [Agent instructions](SKILL.md) · [Feedback guide](FEEDBACK.md)

<details>
<summary>AI answers, sampling, cross-volume moves, and interruptions</summary>

### AI answers

`--round-two` exports all placement tasks. `--need-ai` selects only difficult cases. The browser tree can export questions with conflicts and example names. Importing responses updates only the tree draft. Expanding a folder loads 200 subfolders per page by default and checks up to 50,000 entries per level. If you see a truncation warning, scan a smaller subfolder directly.

Set `mode` to `keep`, `move` with an existing `target`, `new` with a `newName` under the root, or `uncertain` to defer. A category and label alone cannot request a move or a new folder.

Each question with a `sampleScope` key points to filename examples in `nameSummary`. Check for private filenames before sharing the export. On subsequent runs, the tool checks `observationId` and validates the destination before reusing a saved answer.

File counts, sampling, and name summaries can share complete directory listings in memory during one decision or board build. The next run reads the directories again. When rules identify candidate folders, adding an unrelated folder usually preserves a confirmed keep or a move to one of those candidates. Reviews with no matches, a custom destination, or a proposed new folder still depend on the full destination list.

### Check a sample of classification suggestions

Use the same S4 snapshot for both commands. Run the first command, label the sample by hand, then run the second command.

```powershell
tidy-file-tree verify sample "D:\ToSort\_organize\decisions.json" --count 100 --seed 0 --out sample.json
tidy-file-tree verify score "D:\ToSort\_organize\decisions.json" sample.json
```

Set `expectedMode` to `keep`, `move`, `new`, or `uncertain`. For moves and new folders, set `expectedTarget` to the destination relative to the root. You can record the time spent in `reviewSeconds`. `sampleAccuracy` and `wrongMoveRate` cover sampled groups with a definite label and an available suggestion. They do not estimate accuracy across the full directory.

### Batch execution and interruptions

Add `--json` to `apply` for a structured summary. Stopping at a batch prompt (`stopped`) returns 0. End of input (`eof`) returns a nonzero code. For automation, check `status`, `remaining`, and `blocked` together. After an interruption, check `progress` and the operation history, then preview the remaining actions again. The state directory stores batch counts in `apply-state.json`.

### Preview receipts and HTML preview

`--receipt` records source identity and final destinations during preview. Apply must use the same JSON receipt. Blockers, changed sources, or changed destinations stop the run before file moves begin. Store receipts in an existing working directory and use a new filename for each preview. Add `--preview-html plan.html` to create a browser preview.

### Actions table

The table has four tab-separated columns, `op`, `src`, `dst`, and `reason`. For `move`, `dst` is a destination folder. For `rename`, it is a new filename. For `mkdir`, it is an absolute path. To split a directory, inventory the units and confirm their destinations before generating individual moves.

### Cross-volume moves

Cross-volume moves support local fixed NTFS volumes on Windows. The destination must exist on a different volume. Explicitly authorize its root in both commands.

```powershell
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --dry-run --receipt cross.json
```

Check and approve the cross-volume preview before running this command separately.

```powershell
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --receipt cross.json
```

The PowerShell wrapper accepts `-AllowCrossDrive -DestinationRoot`. The tool verifies a staged copy before publishing it and checking the original. Reparse points, hard links, alternate data streams, extended attributes, or permission mismatches stop the move. A same-name destination also blocks it.

</details>

## Tests and feedback

Run tests with `python -B -m unittest discover -s tests -v`. Classification examples are in [baseline](cases/baseline.json).

See the [feedback guide](FEEDBACK.md) before reporting an issue. The redacted summary stays local. You choose what to submit.

## License

The [MIT-NC license](LICENSE) permits non-commercial use, modification and distribution with the copyright and license notices retained. Commercial use requires prior written permission from the copyright holder.

Copyright © 2026 yeye45.
