---
title: Task data and feedback
description: Find a Nitro AI Judge task, download its files, submit a solution when allowed, and check scores without submitting twice.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

Want to practise without entering a contest? You can read the statement, get the files you have permission to use and compare your output with the sample. **None of those steps submits a solution.** You need [naij and a Nitro login](/nitro-ai-judge-cli/install/), not a container engine.

## Find the first task

```sh
naij contests --all
naij tasks algolymp/algolymp-preojia-ix-x
naij task algolymp/algolymp-preojia-ix-x 1
```

Replace `algolymp/algolymp-preojia-ix-x` with a contest you can access. `tasks` lists the problems. `task` opens one statement. The first task is **1**, not 0. You can give the contest as `ORG/COMP` or `ORG COMP` in these two commands.

`naij contests` lists featured contests by default. `--all` includes non-featured contests; `--all-pages` fetches every page of the chosen list. To fetch just one page, try `naij contests --all --page 2 --page-size 20`.

Save the contest and task so you can omit them below. Check the selection before you work on the files:

```sh
naij use algolymp/algolymp-preojia-ix-x 1
naij show
naij download-data --list
```

`--list` prints available category keys and labels without downloading files. Use it separately from the other download options. If the task is wrong, run `naij use ORG/COMP TASK` with the correct reference and number. [How saved selections work](/nitro-ai-judge-cli/automation/).

## Download only what you need

Use the keys you actually saw. A task may offer `statement`, `train_data`, `test_data`, `sample_output`, `custom_archive` or other valid keys supplied by the server. `naij` remembers these keys for completion.

```sh
naij download-data -c statement -o TASK.md
naij download-data -c train_data -c test_data -d data
naij download-data -c sample_output -d data
```

- Repeat `-c` (`--category`) to choose several categories. Omit it to get all available files, for example `naij download-data -d data`.
- `-d` (`--out-dir`) picks a directory. The default is the current directory. For one category, `-o` (`--output`) gives the file a specific path instead.
- Use a new directory to avoid collisions. Only add `-f` (`--force`) if you intend to overwrite existing files. Downloads use temporary files on disk and replace each destination atomically.
- For a `.zip` file, `naij` tries to extract the contents beside it and remove the archive. If extraction is skipped, read the warning. The archive stays on disk.

To read a statement in a pager, or keep an archive intact, send **one** category to standard output:

```sh
naij download-data -c statement -o - | less
naij download-data -c test_data -o - > test_data.zip
```

`-o -` writes raw bytes without extraction. Diagnostics go to standard error. Direct output to an interactive terminal requires `--force`. The shell's `>` can overwrite a file even without `--force`; choose a new filename.

For practice, stop here. Compare your column names, order and number of rows with the task requirements. To work in JupyterLab, see [Replay a contest](/nitro-ai-judge-cli/replay/). Starting Play does not submit your files.

## Check feedback you already have

```sh
naij submissions -m both
naij submissions --mode partial --page 1 --page-size 10
naij submission 3a009d767bd5 -m partial
```

Replace the example ID with yours. `submissions` lists your entries by default. Use `-a` (`--author`) to filter by author where allowed, `-p` (`--page`) for one page and `-n` (`--page-size`) for its size. `-m` (`--mode`) accepts `partial`, `complete` or `both` (the list default).

`submission` shows **one** entry. Use `-m partial` or `-m complete` to request a specific evaluation. `both` is for lists only. Look at `State` as well as `Partial Score` and, when available, `Complete Score`. For example, `In Queue` is not a score of zero. If the judge returns subtask scores and metrics, compare them to see where your solution lost points.

If a short ID is ambiguous, use the full ID. If direct lookup fails, select the task again or supply its scope explicitly:

```sh
naij submission SUBMISSION_ID --org ORG --comp COMP --task-id TASK_ID -m complete
```

Here `TASK_ID` is the backend `id` from `naij tasks --json`, not the displayed task `number`.

## Send a real solution

:::caution
`submit` sends files to the judge and can use a submission attempt. Check the rules, deadline, remaining attempts and `naij use` first. Do not run this example just to test your setup.
:::

```sh
naij submit -o submission.csv -s solution.py -n baseline -w --wait-timeout 180
```

- `-o` (`--output`) is the required predictions file. `-s` (`--source`) adds the source file. It is optional for direct uploads unless the contest requires it, and mandatory for the [Contestant Cloud proxy](/nitro-ai-judge-cli/automation/).
- `-n` (`--note`) labels this attempt. Here it means a note, not a page size.
- Copy the `Submission ID`. `-w` (`--wait`) waits for feedback. `--wait-timeout` sets the limit in seconds, 180 by default.

If you press `Ctrl+C` while waiting or the wait times out, the remote submission continues. **Resume the wait instead of uploading again.** If the connection dropped before you saw an ID, check `naij submissions` first.

```sh
naij submission SUBMISSION_ID --wait --wait-timeout 300
```

## Choose a final submission

These commands change the judge's final selection. If your contest allows it, replace `SUBMISSION_ID` with the entry you checked. Run **only the action you want**:

- Mark it as final: `naij set-final SUBMISSION_ID`.
- Remove that mark: `naij unset-final SUBMISSION_ID`.

Check `Final` with `naij submission SUBMISSION_ID`. You can omit the ID from `submission`, `set-final` and `unset-final` if you selected your submission in the [interactive shell](/nitro-ai-judge-cli/terminal/). Check `naij use` first to avoid changing the wrong entry.
