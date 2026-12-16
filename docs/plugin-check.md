# Check against the plugin catalog's GitHub rules

The 80 rules come from the GitHub, commit, pull request and docs components of `davila7/claude-code-templates` (`cli-tool/components/`). Where a rule conflicts with the owner's own rules, the owner's rule wins; those rows say so.

Owner rules: one commit in total, one sentence with a `Co-Authored-By` trailer, files staged by explicit path, every change squashed and merged straight onto the default branch (no side branches, no pull requests), pushed only with the owner's yes.

Result: 44 met, 36 not applicable or owner rule wins (17 owner rules, 19 not applicable).

| # | Rule | Result |
|---|------|--------|
| 1 | README name and one-line description | Met |
| 2 | Quick start with requirements | Met (Python 3.9+, any browser) |
| 3 | Usage with a minimal example | Met |
| 4 | Dev setup and test command | Met (Development section, `./verify.sh`) |
| 5 | Contributing and License sections | Met (Contributing section; License section says MIT and links LICENSE) |
| 6 | Optional extras (features, config, docs links, last reviewed) | Met (environment variables, docs links, "Last reviewed") |
| 7 | README checked against the project | Met (every command and link in README checked on 2026-12-13 after the Mac run2; button names match the stage: "Help me make room"; the README numbers name their source) |
| 8 | Docs updated with features | Met (30-second version, still page, Tools in README, START_HERE, script, CHANGELOG) |
| 9 | Commands changed means README changed | Met |
| 10 | README claims reproduce from a clean clone | Met (`./verify.sh` and `python3 -m ariadne verify evidence/replay.json` run in a fresh clone of the pushed commit) |
| 11 | LICENSE file exists | Met (MIT, owner's choice) |
| 12 | CHANGELOG in Keep a Changelog format | Met |
| 13 | User-facing changelog entries | Met |
| 14 | Changelog updated before release | Met (0.1.0) |
| 15 | No .env, editor folders, credentials or local DB tracked | Met (checked with `git ls-files`) |
| 16 | No secrets in tree and history | Met (pattern scan of every tracked file and the single commit, rerun before the push; the one fake token is generated at run time and says "not a real credential") |
| 17 | No home paths, internal hosts or private IPs | Met (no home-folder or machine paths; only 127.0.0.1) |
| 18 | Author emails reviewed | Met (owner's GitHub noreply address; one Co-Authored-By trailer) |
| 19 | No large binaries | Met (100 tracked files, about 1.2 MB in all; the largest is a 192 KB preview picture in `site/fixtures`) |
| 20 | Docs links valid, code blocks tagged | Met |
| 21 | Docs cover every CLI command and option | Met (commands and environment variables in README and START_HERE) |
| 22 | Regression test for each fix | Met (bad model address, 30-second version, still page and recording check, Python 3.9 zip level, page load check: the old line put back fails the cloud dry run; empty Novita account reads as no credit (`test_empty_account_is_no_credit_not_a_bad_key`); escaped values and exact message origins (`tests/test_static.py` Escaping); README numbers against evidence (`tests/test_readme.py`)) |
| 23 | No debug statements or TODOs | Met |
| 24 | Inspect status and diff before staging and committing | Met |
| 25 | Stage only intended files by path | Met |
| 26 | Stage everything automatically | Owner rule wins (stage by path) |
| 27 | Patch staging | Owner rule wins (by path) |
| 28 | Hooks that auto-add or auto-commit | Owner rule wins (one commit) |
| 29 | No scratch files committed | Met (`.gitignore` covers the demo workspace and Mac run output) |
| 30 | Split into several commits | Owner rule wins (one commit) |
| 31 | Each commit one logical, working change | Met (the one commit is the whole working project) |
| 32 | Conventional Commits prefix | Owner rule wins (one plain sentence) |
| 33 | Emoji prefix | Owner rule wins |
| 34 | Default "chore: update code" message | Owner rule wins |
| 35 | Imperative subject | Met |
| 36 | Subject length cap | Met (the single commit's subject is under 72 characters, checked after the squash) |
| 37 | No trailing period, capital first letter | Met (checked after the squash) |
| 38 | Commit body | Owner rule wins (one sentence plus the trailer) |
| 39 | Extra footers | Owner rule wins |
| 40 | Generic co-author trailer plus "Generated with" line | Owner rule wins (his trailer only) |
| 41 | Drop the co-author line | Owner rule wins (trailer required) |
| 42 | Keep existing authorship when taking over | Not applicable (the repository was new; nothing to take over) |
| 43 | Show the commit message, check with `git log -1` | Met (message shown in the report; `git log` checked) |
| 44 | Run tests before committing | Met (unit tests, layout check, Mac dry run on Python 3.15 and 3.9 and `./verify.sh` before the squash; Mac run4 on c2ef999 passed) |
| 45 | Never `--no-verify` | Met |
| 46 | Amend to fix | Owner rule wins (each round is re-squashed into one commit instead) |
| 47 | Never commit on main | Owner rule wins ("merge directly", one commit on the default branch) |
| 48 | Never push to main | Owner rule wins |
| 49 | Push with `git push -u origin <branch>` | Met (default branch `main`, with the owner's yes; owner rule: no side branches) |
| 50 | Agent never pushes | Owner rule wins (he asked for the push) |
| 51 | Push only when the user asked | Met (not pushed until he gives the repository) |
| 52 | Fetch the base first | Met (the remote is fetched before every force push) |
| 53 | `--force-with-lease` after rewriting | Met (every push keeps exactly one commit) |
| 54 | Never force-push | Owner rule wins (one commit needs a force push with lease) |
| 55 | New fix commit per CI failure | Owner rule wins (re-squash) |
| 56 | git-flow merge, tag, delete branches | Not applicable (no release flow; no side branches left) |
| 57 | SemVer release commit and tag | Not applicable (version 0.1.0 in CHANGELOG; no tag asked for) |
| 58 | Audit history and emails before going public | Met (the repository is public at the owner's request; history is one commit, author and committer use the GitHub noreply address, no machine paths in tracked files) |
| 59 | Check for an existing PR | Not applicable (no pull requests) |
| 60 | Everything committed before a PR | Not applicable |
| 61 | Tests before a PR | Met in spirit (tests before the push) |
| 62 | Draft PR | Not applicable |
| 63 | Ready PR | Not applicable |
| 64 | PR without draft | Not applicable |
| 65 | PR template | Not applicable |
| 66 | PR title | Not applicable |
| 67 | PR body sections | Not applicable |
| 68 | PR body opens with the problem | Not applicable |
| 69 | PR links the issue | Not applicable |
| 70 | PR ends with a model line | Not applicable |
| 71 | Credit original contributors | Met (no earlier contributors in this code) |
| 72 | No secrets in titles, bodies, comments | Met (commit message checked) |
| 73 | One change per PR, small | Not applicable (owner asked for one commit) |
| 74 | Labels and reviewers | Not applicable |
| 75 | Agent PR comment callout | Not applicable (no comments posted) |
| 76 | Verify each review finding | Not applicable (no review) |
| 77 | Implement every review recommendation | Not applicable |
| 78 | One CI watcher | Met (two workflows: one runs the README commands and `./verify.sh`; the online demo builds and deploys to Pages) |
| 79 | Merge only when asked | Met (he asked: merge straight, one commit) |
| 80 | Do not touch other PRs | Met |
