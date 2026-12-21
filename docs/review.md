# Reviewing changes

Keep the test suite and the human merge decision independent of the review. Treat all model output as untrusted advice. Never paste suggested shell commands without inspecting them.

## Local review

Use Python 3.11+ and a signed-in Claude Code CLI supporting safe mode. Run from a trusted checkout. Only committed changes between the merge base and the selected head are considered. Inspect the complete diff first. The CLI runs locally and sends selected patch text to the configured model service. Keep private work and credentials out of the diff.

```sh
git diff origin/main...HEAD
python3 .github/scripts/review.py origin/main HEAD
python3 -B -m unittest discover -s .github/scripts
```

The reviewer has no tools, project hooks or project MCP configuration. It runs in a fresh temporary directory with session persistence off. It cannot run tests or inspect surrounding code. Validate findings against the actual checkout, run checks again after edits, and repeat the review for the final commit.

## Manual GitHub handoff

Once this workflow is on the default branch, choose **Actions → Manual change review → Run workflow** on **main**. Enter the open PR number and its full head SHA. Leave **hosted** unchecked for a job summary containing the local command at the requested revisions. This default performs no model review.

Checking **hosted** explicitly opts into a billable [Messages API](https://platform.claude.com/docs/en/api/messages/create) request with the repository's existing `ANTHROPIC_API_KEY`. A missing key stops that request. The workflow checks out only its trusted revision and reads the public PR comparison as data. It rejects forks, private repositories, unexpected heads, closed PRs and targets other than main. Findings appear in the Actions summary, which can be public. No PR comments, approvals, pushes or merges are made.

Both paths filter file types and common credential paths. These filters cannot detect secrets in source files. Inspect the diff before requesting review. The input budget is 100,000 patch characters. Large patches, binary files, lockfiles and files outside the allowlist may be skipped. GitHub may truncate diffs. A successful run does not certify coverage or correctness.
