# Release and branch protection settings

A repository administrator must apply these settings in GitHub. The workflows
do not change repository settings.

## Main branch ruleset

In **Settings → Rules → Rulesets**, create or update an active branch ruleset
targeting `main`. First let **CI Validation** run on a PR so GitHub can offer
the check in the picker.

- Require a pull request before merging.
- Require status checks to pass. Select `gate` and `hassfest Validation` from GitHub Actions and
  require branches to be up to date before merging. The gate checks the
  result of pylint and pytest whenever the diff requires them.
- Block force pushes and restrict deletions.
- Change the administrator bypass from **Always** to **For pull requests only**.
  Remove any other always-on bypass that permits a direct push, including for
  automation. The release workflow needs no bypass.

## Actions

Under **Settings → Actions → General → Workflow permissions**, allow GitHub
Actions to create and approve pull requests. Release Automation uses the
repository token to create a branch and open a PR. It never approves or merges
the PR. The publish job needs permission to create version tags and releases.

For PRs opened by the repository token, a writer may need to select **Approve
workflows to run** in the PR merge box. See [GitHub's workflow trigger
documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow).
Merge through the PR after checks pass so the push to `main` starts CI.
