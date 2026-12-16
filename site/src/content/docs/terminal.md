---
title: Terminal and keyboard
description: Explore Nitro AI Judge with the full-screen keyboard interface, browse cached tasks, or use the interactive shell and native completion.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

Choose `naij tui` to browse with the keyboard. Run `naij` on its own if you prefer a command prompt that remembers your selections. Both come with the [standard installation](/nitro-ai-judge-cli/install/). Only Play needs containers.

## Open a task without submitting anything

```sh
naij tui
```

1. Dismiss the first-run welcome if it covers the list. It links to the project and issue tracker. Set `NAIJ_NO_GREETING=1` to skip it.
2. If **Sign in to Nitro Judge** opens, enter your username, press `Enter`, type your password and press `Enter` again. You can also run `naij login` before opening the interface.
3. In the contest list, press `/` and type part of a name. Use `Up` or `Down` to highlight a match. Press `Enter` to finish filtering, then `Enter` to open the contest.
4. Choose a task with `j` or `k` and press `Enter`. The first task is number 1. Read **Overview**, then press `2` for **Data** to see available files. Press `?` for the shortcuts that work here.

![Three panes show the contest list, numbered tasks and a task statement in Overview.](/nitro-ai-judge-cli/media/tui-overview.png)

[Watch the keyboard walkthrough (GIF)](/nitro-ai-judge-cli/media/tui-keyboard.gif) or follow the steps above. Both captures use fictional offline data. The walkthrough filters a list, opens Data and displays help. [How the captures are made](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/assets/README.md).

**Only one pane visible?** At 100 columns or more, all three panes fit. At 60–99 columns, use `Tab` and `Shift+Tab` to switch between contests, tasks and details. Below 60 columns or 20 rows, enlarge the terminal until the resize message disappears.

## Keyboard map

| In the browser | Action |
| --- | --- |
| `j` / `k` or `Down` / `Up` | Move down or up. |
| `Enter` / `Esc` | Open the highlighted item or go back. |
| `h` / `l` or `Left` / `Right` | Move between panes and task views. |
| `Tab` / `Shift+Tab` | Cycle forward or backward through panes. In Submissions, switch between the list and scrollable details. |
| `1` / `2` / `3` / `4` | Show Overview, Data, Submissions or Play. |
| `/` | Filter the current contest, task or submission list. |
| `r` | Refresh the active view. |
| `?` | Open contextual help. Close it with `?` or `Esc`. |
| `q` or `Ctrl+D` | Quit. |

| Where | Keys and actions |
| --- | --- |
| List filter | `Up` / `Down` highlight matches. `Right` completes the text. `Enter` accepts the filter. `Esc` restores the previous filter and highlight. |
| Overview | `/` searches the statement locally. `F3` / `Shift+F3` jump to the next or previous match. `Enter` returns focus to the statement. `Esc` restores the original view. |
| Task actions | `d` opens the download form. `s` opens the submission form. `p` opens the Play menu. |
| Submissions | `f` or the final-selection button marks or unmarks the entry after confirmation. This view requests and displays only your submissions. |
| Play | `c` cancels the displayed operation. `g` follows or pauses logs. The view keeps the last 2,000 lines. Leaving Play closes the stream. Destructive actions require confirmation. |
| Forms | `Tab` / `Shift+Tab` move between fields. `Space` toggles a choice. `Enter` advances or performs the action. `Esc` cancels. |
| Paths | `~` expands to your home directory. At the end of the field, `Right` accepts an inline filesystem suggestion. `Tab` still moves focus. |
| Confirmation | `y` confirms. `n` or `Esc` cancels. |

**Submitting is a real action.** The **New submission** button also opens the form. Check the task and files before choosing **Submit** or pressing `Enter` in the note field. Use **Cancel** to leave without sending. See [Task data and feedback](/nitro-ai-judge-cli/contest/) for file requirements and [Play](/nitro-ai-judge-cli/play/) for workspace actions.

You can also click to select items, change tabs or focus fields, and use the mouse wheel to scroll. Hold `Shift` while dragging to select terminal text. No mouse is required.

## Read a cached statement

The full-screen interface shows cached contests, tasks and submissions before connecting. It saves statements as you open them. If a request fails, cached content stays visible with a recovery message at the bottom.

To avoid network requests and sign-in entirely, use the saved selection from the command line:

```sh
naij cache status
naij ls --offline
naij show --offline
```

`ls` lists the next level. `show` opens the most specific selected item. Cached output is marked; its freshness is unknown. If an item is missing, reconnect and open it once. To drop stale entries, use `naij cache clear tasks`. Replace `tasks` with `contests`, `submissions` or `all` as needed. Omitting the category clears all cached data, not your credentials or selection.

If your session expires, the interface tries to refresh the access token and site cookie once, then retries the request once. If that fails, sign in again when prompted. A `403` after refresh means access is denied. Check your permissions rather than repeatedly signing in. [Troubleshooting](/nitro-ai-judge-cli/troubleshooting/).

## Work at the interactive prompt

Start `naij` without a subcommand. Enter the following lines **inside** its shell, replacing the contest reference with yours:

```text
use algolymp/algolymp-preojia-ix-x
ls
use 1
show
pwd
..
q
```

`ls` lists tasks here, `show` displays the first task, and `..` returns to the contest. Your selection persists after you quit. Regular commands work without the `naij` prefix. Explicit arguments override saved choices for that command only. See [Selections and JSON](/nitro-ai-judge-cli/automation/).

- Type a completed contest, task or submission reference on its own to select it. A bare number selects an item by position in the current list. Check `pwd` after selecting a submission: a matching short ID takes precedence over its position.
- `cd` means `use`. `cd ..`, `..`, `back` and `unselect` move up one level. `pwd` prints the full selection. `l` means `ls`.
- `help`, `h` and `?` show help. Add a command for details, for example `h download-data`. These aliases belong to the interactive shell, not the top-level CLI.
- `Tab` completes the current word. Try it twice for ambiguous matches. GNU Readline supports forward and backward cycling with `Tab` / `Shift+Tab`.
- `Up` / `Down` or `Ctrl+P` / `Ctrl+N` recall history. `Ctrl+R` searches it. `Ctrl+L` clears the display.
- With GNU Readline or libedit, use `Home` / `End` or `Ctrl+A` / `Ctrl+E` for line boundaries, `Ctrl+Left` / `Ctrl+Right` for words and `Ctrl+W`, `Ctrl+U` or `Ctrl+K` to delete a word or part of the line.
- `Ctrl+C` cancels a line. Invalid input returns you to the prompt. `Ctrl+D`, `q`, `quit` or `exit` leaves the shell.

## Enable completion in your usual shell

Run **one** of these lines in your normal terminal, not inside `naij`. Each loads the generated script for the current session.

**zsh**, after `compinit`:

```sh
source <(naij completion zsh)
```

**Bash**:

```sh
source <(naij completion bash)
```

**fish**:

```sh
naij completion fish | source
```

**PowerShell**:

```powershell
naij completion powershell | Out-String | Invoke-Expression
```

To inspect a script first, run just the generator, for example `naij completion bash`. It registers `naij` and the deprecated `nitro-cli` name, calling `naij` internally.

After `naij `, native completion offers commands. At a blank interactive prompt, completion offers only the next level of your selection. Completion ignores case, understands `/`, and suggests relevant references, option values and paths. Type `-` for valid options instead of items.

The first relevant `Tab` can fetch a missing list: all contests, tasks in the supplied or selected contest, or your partial and complete submissions for the task. A cached list, even an empty one, prevents another request. Network and authentication failures are silent. Sign in or reconnect and try `Tab` again. Clear a stale cache category only if needed.
