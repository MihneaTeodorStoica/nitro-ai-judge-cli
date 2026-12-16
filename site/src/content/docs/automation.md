---
title: Selections and JSON
description: Use naij from scripts, distinguish task numbers from IDs, parse versioned JSON, and configure a trusted API or submission proxy.
head:
  - tag: meta
    attrs: {property: 'og:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
  - tag: meta
    attrs: {name: 'twitter:image', content: 'https://mihneateodorstoica.github.io/nitro-ai-judge-cli/media/social.png'}
---

Use a saved selection when you work on one task all afternoon. In a script, name the contest and task so a change in the [interactive shell](/nitro-ai-judge-cli/terminal/) cannot redirect the next command. Start with [installation and login](/nitro-ai-judge-cli/install/).

## Choose what a command acts on

Replace the example contest with one you can access. These two forms read the same task:

```sh
naij task algolymp/algolymp-preojia-ix-x 1
naij task algolymp algolymp-preojia-ix-x 1
```

Explicit arguments take priority for that invocation. They don't change the saved selection. For `use`, write the contest as `ORG/COMP`, with the slash:

```sh
naij use algolymp/algolymp-preojia-ix-x
naij ls
naij use 1
naij use
naij show
```

`naij use` alone prints the selection. You can also save both levels with `naij use algolymp/algolymp-preojia-ix-x 1`. Changing the contest clears the task and submission; changing the task clears the submission. `naij use --clear` removes the selection.

| Saved selection | `naij ls` lists | `naij show` displays |
| --- | --- | --- |
| None | Featured contests | Select a contest first |
| Contest | Its tasks | Contest |
| Task | Your submissions | Task |
| Submission selected in the shell | Submissions for that task | Selected submission |

With a contest selected, `naij tasks` and `naij play` can use it. With a task selected, `naij task`, `naij download-data -d data` and `naij submissions -m both` can omit both arguments. Even `submit` and final-selection commands can inherit targets. Check `naij use` before any [real submission](/nitro-ai-judge-cli/contest/). If the selection is stale, run `naij use ORG/COMP TASK` again with a current number.

## Get machine-readable results

Place `--json` on a supported command, not before it:

```sh
naij tasks algolymp/algolymp-preojia-ix-x --json
naij use --json
naij ls --offline --json
naij submissions algolymp/algolymp-preojia-ix-x 1 -m both --json
```

The offline example needs a cached list for the current selection. Each successful command writes **one JSON document** to standard output. Here is a minimal, fictional task list:

```json
{
  "schema_version": 1,
  "kind": "tasks",
  "cached": false,
  "data": [{"id": 73, "number": 1}]
}
```

- Check `schema_version` and `kind` before reading `data`. `ls` and `show` report the resolved kind, such as `tasks` or `submission`, not the command name.
- `cached: true` identifies an offline result. Don't treat it as a live score.
- `data` is an array for lists and an object for details or the current selection. A selection has `contest`, `task` and `submission`; an unselected level is `null`.
- The first task has `number: 1`. Its backend `id` can be a different integer or a string. Use `id` for `submission --task-id`. Submissions include their `mode`: `partial` or `complete`. Keep the mode with the ID when comparing scores.
- Ignore unfamiliar backend fields. See the [CLI JSON Schema](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/json-output.schema.json) for the required fields in each kind.

### Read task numbers in Python

This example runs `naij` from your `PATH`. It leaves diagnostics on standard error and checks the exit status before parsing. It prints each task's display number next to its backend ID.

```python
import json
import subprocess

result = subprocess.run(
    ["naij", "tasks", "algolymp/algolymp-preojia-ix-x", "--json"],
    stdout=subprocess.PIPE,
    check=True,
)
report = json.loads(result.stdout)
if report["schema_version"] != 1 or report["kind"] != "tasks":
    raise ValueError((report["schema_version"], report["kind"]))
for task in report["data"]:
    print(task["number"], task["id"])
```

### Commands with JSON output

- Judge: `contests`, `tasks`, `task`, `submissions`, `submission`. To wait for an existing result, use `naij submission SUBMISSION_ID --wait --wait-timeout 300 --json`.
- Local selection: `use` without a selection or `--clear`, plus `ls` and `show` with or without `--offline`.
- Diagnostics: `doctor`.
- [Play](/nitro-ai-judge-cli/play/): `play status`, `play ps`, `play ls`, `play operations` and `play manager status`. These queries need a configured, reachable manager. Read the structured workspace, image and service fields rather than parsing a status line.

```sh
naij play ls --json
naij play status algolymp/algolymp-preojia-ix-x --json
naij play operations --limit 10 --offset 0 --status failed --json
```

Operation history is a paginated object. Read `data.operations`, then pass `data.next_offset` as `--offset` until it is `null`. Keep the same filters: `--competition`, `--action` and `--status`. Use `naij play operations --help` for allowed values. The [Play manager OpenAPI contract](https://github.com/MihneaTeodorStoica/nitro-ai-judge-cli/blob/main/docs/play-manager.openapi.json) describes the manager, not the CLI envelope.

### Handle failures before parsing

Warnings and progress go to standard error. A failed JSON query returns a nonzero status without partial JSON. A feedback timeout returns `2`; an interrupted wait returns `130`. Resume with the same submission ID, not another upload. **Exception:** `naij doctor --json` can return a complete report with status `1` when a check fails. Inspect `data.exit_status` and `data.guidance` if a report is present.

`submit` and `download-data` don't produce this JSON envelope. Direct uploads stream multipart data in chunks that can be sent again when needed. Downloads use disk space. The 32 MiB in-memory limit applies to JSON and HTML responses, not raw download streams.

## Set the API and state directory

Global options precede the command. Use only a trusted endpoint: a login or authenticated command can send credentials there. These equivalent examples assume a trusted local service on port 8080:

```sh
naij --api-url http://127.0.0.1:8080 tasks algolymp/algolymp-preojia-ix-x
NAIJ_API_BASE_URL=http://127.0.0.1:8080 naij tasks algolymp/algolymp-preojia-ix-x
```

The first nonempty value wins, from left to right:

| Setting | Priority |
| --- | --- |
| API URL | `--api-url` → `NAIJ_API_BASE_URL` → `NITRO_API_BASE_URL` → `PROXY_URL` → `https://judge.nitro-ai.org/api` |
| Submission proxy | `--submission-proxy` → `NAIJ_SUBMISSION_PROXY` → `NITRO_SUBMISSION_PROXY` → automatic if `PROXY_URL` supplied the API URL → off |
| State directory | `--state-dir` → `NAIJ_STATE_DIR` → `NITRO_STATE_DIR` → `~/.naij` |

The `NITRO_*` names are legacy fallbacks. For proxy flags in the environment, `1`, `true`, `yes` and `on` mean enabled. Changing the state directory changes which login, selection and cache the CLI reads. It does not isolate a container engine. Use `naij doctor --json` to check the effective settings and their sources. See [State and safety](/nitro-ai-judge-cli/safety/).

## Use a Contestant Cloud submission proxy

Only enable this for a contest that uses a proxy. The switch chooses the submission method; it does not supply an endpoint. If `PROXY_URL` supplies the API URL, proxy mode is automatic unless a higher-priority setting overrides it. If you set `--api-url` instead, add `--submission-proxy` or set `NAIJ_SUBMISSION_PROXY=1`.

If the proxy requires notebook authentication, replace `PROXY` and `NOTEBOOK_BASE` with the trusted pair for your workspace. Use HTTPS or the same loopback host for local Play. Managed URLs must share a contest and origin. This sign-in is separate from opening the notebook in your browser:

```sh
naij --api-url PROXY --submission-proxy login --jupyter-url NOTEBOOK_BASE
```

:::caution
The next examples send a **real submission**. Run only one, and only if permitted. First verify the saved task and that both files exist in the notebook workspace. For a notebook-backed proxy, paths are relative to that workspace, not the directory on your laptop.
:::

```sh
PROXY_URL=PROXY naij submit -o submission.csv -s solution.py
naij --api-url PROXY --submission-proxy submit -o submission.csv -s solution.py
```

The proxy requires both `--output` and `--source`. If the receipt is incomplete, check `naij submissions` before retrying. If the task requires pre-judging, use its competition notebook or configured proxy rather than a direct upload.
