<div align="center">
  <img src="site/assets/readme-icon-rounded.webp" width="112" height="112" alt="TidyFileTree project icon"><br>
  <img src="site/assets/readme-wordmark.png" width="360" alt="TidyFileTree">
</div>
<p align="center"><a href="README.md">简体中文</a> | English</p>
<p align="center">
  <a href="https://www.python.org/downloads/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-green.svg"></a>
  <a href="https://github.com/yeye45/tidy-file-tree/actions/workflows/ci.yml"><img alt="GitHub Actions" src="https://img.shields.io/github/actions/workflow/status/yeye45/tidy-file-tree/ci.yml?label=actions"></a>
  <a href="https://yeye45.github.io/tidy-file-tree/en.html"><img alt="Docs" src="https://img.shields.io/badge/docs-online-blue"></a>
</p>

**Organize files by directory structure. Review the plan before moving anything.**

TidyFileTree is an open-source organizer for download folders, software collections, and media libraries. It gathers structural and naming clues to help you or an AI agent identify file groups, inventory units, and suggest destinations. Confirm assignments in a browser board, then review a preview receipt before applying moves or renames. The journal supports undo and recovery after interruption.

[Project site](https://yeye45.github.io/tidy-file-tree/en.html) · [Quick start](#quick-start) · [Try sample data](#try-sample-data) · [Workflow guide](FLOW.md) · [Agent instructions](SKILL.md)

[![TidyFileTree workflow: scan structure, review groups, preview actions, and apply changes](site/assets/readme-workflow-en.webp)](site/assets/readme-workflow-en.webp)

## Quick start

### Load the Skill in your agent

Load [SKILL.md](SKILL.md) with `FLOW.md` and `references/` alongside it. From a checkout, run `python tidy_file_tree.py`. With the wheel installed, run `tidy-file-tree skill-path` to locate the bundled Skill directory for your host. The host dispatches independent folder investigations, then reviews relationships and destinations across the entire scope. Installing the CLI does not start an agent.

### Use the command line

Requires Python 3.9 or later. Windows PowerShell users can also use the wrappers in `scripts/`. When upgrading from an earlier version installed through pip, uninstall that package first.

```bash
git clone https://github.com/yeye45/tidy-file-tree.git
cd tidy-file-tree
python -m pip install .
tidy-file-tree --lang en --help
```

### Try sample data

Open the review board with fictional sample data.

```powershell
$demo = New-Item -ItemType Directory -Path ("tidy-file-tree-demo-" + [guid]::NewGuid())
python tests/make_fixture.py $demo.FullName
tidy-file-tree ui (Join-Path $demo.FullName "root") --lang en --open
```

## Organize your files

1. **Inspect folders.** Run `tidy-file-tree scan "D:\ToSort" --tree` to open the read-only interactive directory tree (with free pan/zoom, collapsible wide branches, and on-demand drill-down) and review folder types and episode drafts.
2. **Set the scope, inventory, and track progress.** Use `tidy-file-tree setup ask <directory>` to confirm your goal (organizing vs. reclaiming disk space), category preferences, and protected paths, then save answers with `tidy-file-tree setup apply <directory> answers.json`. Give your agent [SKILL.md](SKILL.md) to identify independent units and then decide their destinations. Run `tidy-file-tree progress <directory>` to follow both rounds. **Folders** lists units and groups by source. **Technical details** shows the S0–S6 records. Run `tidy-file-tree coverage <directory>` to check for omissions.
3. **Review the plan.** Run `tidy-file-tree decisions <directory>` and `tidy-file-tree ui <directory> --no-open`. Open **Plan** on the live dashboard to see destinations and the AI rationale. Select a folder for examples and searchable details. Review **Your decisions**, adopt verified groups, then select **Preview draft**. Unassigned items stay in place.
4. **Review and confirm.** The preview shows the source, expected destination, and any blockers for each action. If the changes look right, confirm this preview in your current conversation.

**Details and assignments** lets you adjust individual items and compare changes. **Adopt across all groups** includes filtered-out groups and verified decisions to keep items in place. **Adopt filtered** only covers matching groups. Both skip groups with any manual assignment, unresolved evidence, conflicting answers, user choices or review-only items. Undo restores the batch in one step. Drafts leave files untouched. Check the preview for final paths when names collide.

The host agent can include notes, examples and shared questions in its [second-round responses](references/grouping-task.md#方案摘要与共同问题). Compare folder layouts, choose an option or write your own instructions. **Revise instructions** works for one category or the entire plan. Live feedback stays under `review/` in the local task state. Ask your agent to read it with `decisions <directory> --feedback` and replan the affected groups. Offline, give the downloaded feedback file to your agent. Feedback leaves the draft and files unchanged. **Adjust the local draft directly** edits your browser draft instead.

Use **Quick spot check** to review up to eight items at a time. Open a category and choose **Edit folder structure** to redirect, merge or flatten a branch. Drafts stay in your browser. Large drafts use IndexedDB. If saving fails, export before refreshing.

**Risks and issues** links to affected groups by issue type. **Compare previous plan** compares the two latest saved plans and excludes browser drafts. After execution, check the history page for actual operations and main destinations.

Feedback applies to the current plan. Use **Folder preferences** on the live board to save, edit or remove notes for future planning in this root. The agent receives these notes on its next planning request. The current plan stays unchanged. Offline boards omit this list.

For a standalone workflow, open the offline board with `tidy-file-tree ui <directory> --open`, download the action plan, and generate a preview and receipt with the command below.

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --dry-run --preview-html plan.html --receipt plan.tidy-file-tree-receipt.json
```

Open `plan.html` to check the source paths, final destinations, and blockers. Once you've approved the changes, apply them with the same receipt.

```powershell
tidy-file-tree apply "D:\ToSort" --actions tidy-file-tree-actions.tsv --receipt plan.tidy-file-tree-receipt.json
```

You can then browse pre-move folders in the **History Explorer** to see where items went, review the action log, or preview undoing the last batch:

```powershell
# Generate offline history.html (includes both History Explorer and Action Log views)
tidy-file-tree history "D:\ToSort" --open

# Or start a local live History Explorer (supports 1-click Reveal in Explorer & live existence checks)
tidy-file-tree history "D:\ToSort" --serve

# Preview undoing the last batch
tidy-file-tree undo --journal "D:\ToSort\_organize\journal.tsv" --last --dry-run
```

You approve the file operations. The preview receipt checks source identity and final destinations.

## Features

| Feature | Purpose |
| --- | --- |
| Interactive directory tree | Pan, zoom, and progressively drill down in a read-only tree showing folder types and episode drafts |
| Live stage dashboard | `progress` tracks both rounds, coverage, user choices and execution history. Technical details include S0–S6 |
| AI review and browser board | Export questions, import answers, confirm groups and node-level decisions, and inspect protected skips |
| Preview, apply, and journal | Preview path changes and blockers, then verify with a JSON receipt before applying |
| History Explorer and undo | Browse historical pre-move folders like a file manager to trace multi-hop/parent-move destinations; `--serve` adds 1-click Reveal in Explorer, plus full undo and recovery |
| Multi-layer safety guardrails | `NO_TOUCH` / `WORKSPACE` / `FOREIGN` / `SECRET` markers, `--allow-system-drive` system-drive guards, toolchain/env protection, and explicit action tables |
| Chinese and English UI | Switch languages across the board, tree, dashboard, and history views, or pass `--lang en` |

## More detail

See the [workflow guide](FLOW.md), [agent instructions](SKILL.md), [feedback guide](FEEDBACK.md), and [limits and safety notes](#limits-and-safety-notes). Cross-volume examples, receipt details, the actions table format, and advanced recovery notes are in the section below.

<details>
<summary>Advanced operations and safety boundaries</summary>

### AI review, protection markers, and system drives

`tidy-file-tree decisions <directory> --round-two` exports all placement tasks. Add `--fresh` for a new run. `--need-ai` filters for difficult cases. Use `--answers` to import responses. From the browser tree, you can export AI questions with conflicts and sample filenames, then import answers at the corresponding nodes as tree drafts only. Write protection markers (`NO_TOUCH`, `WORKSPACE`, `FOREIGN`, `SECRET`) via `tidy-file-tree markers <directory> --action add ...` or `scripts/markers.ps1`. Targeting a system drive root (such as `C:\`) requires `--allow-system-drive` and isolates state under `%LOCALAPPDATA%`.

Mark someone else's directory as `FOREIGN` to exclude its entire subtree from scanning and organization. Expanding a folder loads 200 subfolders per page by default and checks up to 50,000 entries per level. If you see a truncation warning, scan a smaller subfolder directly.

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
tidy-file-tree apply "D:\Sort" --actions actions.tsv --allow-cross-drive --destination-root "E:\Archive" --receipt cross.json
```

The PowerShell wrapper accepts `-AllowCrossDrive -DestinationRoot`. The tool verifies a staged copy before publishing it and checking the original. Reparse points, hard links, alternate data streams, extended attributes, or permission mismatches stop the move; a same-name destination also blocks it.

### Limits and safety notes

- Filenames and directory structure are the main evidence; image and audio/video content are not analyzed.
- Deletion is not a standalone action. Credential markers, protected areas, links, and reparse points block affected operations.
- The journal is not a backup. If objects changed externally or their state cannot be proven, inspect them manually.
- Windows PowerShell 5.1/7 have integration coverage; macOS/Linux have not been validated on real systems.
- Large scans may take time. Damaged or incomplete files are flagged but not repaired.
- Failure checks cover process interruption and simulated write failures, not real power loss or hardware damage.

</details>

## Tests and feedback

Run tests with `python -B -m unittest discover -s tests -v`. Classification examples are in [baseline](cases/baseline.json).

See the [feedback guide](FEEDBACK.md) before reporting an issue. The redacted summary is generated locally and is not uploaded; you choose what to submit.

## License

[MIT](LICENSE)
