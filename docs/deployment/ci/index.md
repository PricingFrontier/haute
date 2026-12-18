# CI/CD

`haute init` generates the workflow files your CI provider runs. The setup steps are on your provider's page: [GitHub Actions](github-actions.md), [GitLab CI/CD](gitlab.md) or [Azure DevOps](azure-devops.md).

This page covers what is the same on all three: what the generated workflows check, who can start a production deploy, where the jobs run, and how to keep the generated files up to date.

---

## Validation and release controls

Before a deploy that is not a dry run hands the package to the target, Haute validates the graph it is deploying and scores your test quotes. Two more commands, `haute smoke` and `haute impact`, check an endpoint that is already running. These are building blocks for a release process, not a managed safety system:

| Building block | What it does |
|---|---|
| **Dry-run validation** | Parses the pipeline, checks all model files exist, scores test quotes. It fetches a model or an optimiser result the pipeline takes from MLflow, so the generated check is given the MLflow credentials and no other secret |
| **Staging deployment** | `haute deploy --endpoint-suffix` adds the suffix to the endpoint's name, so staging has a name of its own. On Databricks, Haute creates or updates the endpoint of that name. On Azure Container Apps the suffix goes after `container_app_name`, and Haute updates that staging container app, which IT created. On the other container targets Haute creates no endpoint: your platform team runs the staging service |
| **Smoke testing** | `haute smoke` scores configured test quotes against an existing Databricks or HTTP endpoint. For HTTP endpoints it reads the address from `[ci.staging] endpoint_url` in `haute.toml` and does not accept `--endpoint-suffix` (see [Docker](../targets/docker.md#step-4-give-smoke-and-impact-their-endpoints)). An Azure Container Apps project sets no address: each container app's is read from Azure. An HTTP endpoint must run the image built from the commit being checked: the step stops, sending no quote, when the service names another commit |
| **Impact analysis** | `haute impact` compares existing staging and production endpoints on a set of quotes (details below) |
| **Approval gate** | Name an environment for the production deploy and give it reviewers in your CI provider ([Who can start production](#who-can-start-production)). `min_approvers` in `haute.toml` is a note only: nothing enforces it |
| **Rollback** | On Databricks and Azure Container Apps, revert the change on main and release the run the revert starts ([Never an older release](#never-an-older-release)). On the other targets, use your platform's model or image revision and its rollback procedure |

**What `haute impact` compares.** The Parquet portfolio sample named by `[safety] impact_dataset`, or the test quotes when none is named, as `haute init` leaves it. A sample must be committed to the repository for CI to read it, and `haute init` gitignores the project root's `files/`.

**What fails the run.** The report is advisory: the changes it shows never fail the run. An endpoint that cannot be reached does fail it, and so does one that answers with a different number of rows than the quotes it was sent.

**One staging job.** The staging deploy, the smoke test and the impact analysis run as one staging job, on every provider. Running the job again deploys and checks again from the start: a check never runs on its own against what another attempt deployed. On AWS ECS and GCP Cloud Run the job holds the deploy alone.

**What production may take.** On Databricks and Azure Container Apps, production releases what one run's staging job checked: the exact model version or image its smoke test and impact analysis passed, even if staging has been deployed again since.

- The staging deploy records what it put on staging: the model version, or the container app's image.
- The smoke test, then the impact analysis, each check that staging serves exactly that, before they score and again after. If a deploy changed staging while a check ran, that check records nothing and fails.
- Once the job has passed, it publishes the impact analysis's record with the report, as the run's `checked-release` artifact.
- The production step releases what that record names, and nothing else: it builds nothing, and never falls back to what staging serves.

### Never an older release

Two runs can wait for approval at the same time, and each can be approved on its own: approving the later one does not cancel the earlier one. So the production step first reads which commit production runs now, and refuses a run that would take production back:

- **A run of a later commit, or of the same commit, is released.** A second run of one commit builds its own image or logs its own model version, and either may be released.
- **A run of an earlier commit is refused, and nothing changes.** The step says which commit production runs. To go back to an earlier release, revert the change on `main`: the revert starts a new run, and you release that run.
- **A run whose commit is on another history is refused too,** as happens after `main`'s history is rewritten. The message names the tag to remove from production's model version or container app, if that rewrite was meant.

The comparison reads production's own record of its commit: on Databricks, the `haute_commit` tag of the model version the endpoint serves; on Azure Container Apps, the container app's `haute-commit` tag. The generated production job checks out the repository's whole history so that it can compare the two commits.

The other targets run the same staging job without these records, and their production step builds.

**How a run is tied to the report you approve**, on Databricks and Azure Container Apps. On GitHub and Azure DevOps a run checks one release: a staging job that has published its record refuses to run again, and you start a new run instead. On GitHub you start production with the Deploy run to release. On GitLab, whoever starts production gives the release code at the top of the report they read, and a staging job run again since then has made another code, which is refused.

**How long a run can be released**, on Databricks and Azure Container Apps. For as long as your provider keeps the run's artifacts, which its retention settings decide. Once `checked-release` has gone, make a new run: nothing is rebuilt from what staging serves.

The workflow files `haute init` generates are ordinary files that your team owns. They run Haute commands in sequence. They do **not** themselves provision infrastructure or create a staging environment. Whether they run, whether production requires approval, and how a failed stage is handled are set in your CI provider and your repository's policies. Review the generated workflows, and decide [who can start production](#who-can-start-production), before relying on them for a release process. The CI setup guides ([GitHub Actions](github-actions.md), [GitLab](gitlab.md), [Azure DevOps](azure-devops.md)) cover the generated jobs' behaviour and the platform configuration they need.

### Who can start production

An **environment** is a named deployment stage in your CI provider, which can be given reviewers. As generated, who can start the production deploy depends on your provider.

**On GitHub**

- The production deploy runs under no environment.
- Anyone with write access to the repository can click **Run workflow**.
- Branch protection does not change that: it gates merges, not a manual run.
- Nobody else is asked to approve the deploy. This works on every plan, a free one included.

**On GitLab**

- The production deploy runs under no environment.
- Anyone allowed to merge to `main` can start the production job: who may merge to `main` is who may start it. On Databricks and Azure Container Apps they start it from the job's page, with the release code ([GitLab CI/CD](gitlab.md#8-you-promote-to-production-manual)).
- Nobody else is asked to approve the deploy. This works on every plan, a free one included.

**On Azure DevOps**

- The production deployment always runs under an environment, `production` unless you name another.
- The approval checks on that environment gate it.

To make a reviewer approve each production deploy, name an environment in `haute.toml`:

```toml
[ci.production]
environment = "production"
```

Then:

1. Run [`haute ci update`](#keeping-the-generated-files-up-to-date).
2. Commit the workflows.
3. Give the environment its reviewers in your CI provider:

    | Provider | What to set | Plan it needs |
    |---|---|---|
    | GitHub | **required reviewers** on the environment | For a private repository, GitHub Enterprise |
    | GitLab | A **protected environment** with required approvals | GitLab Premium |
    | Azure DevOps | An **Approvals** check | |

The production job then waits for one of the reviewers. On a plan without these features, leave `environment` unset, since an environment without reviewers gates nothing.

**Who these checks hold off.** The release checks in [Validation and release controls](#validation-and-release-controls) stop the generated workflows from releasing anything but the release that was approved. They do not hold off someone who can change the workflows: whoever can edit the production workflow on a branch and start it there, or change the pipeline file on `main`, can remove a check or write a record by hand. Haute treats those people as trusted. Where they are not, keep production's credentials where only `main` reaches them, which the workflow files cannot change:

| Provider | Where production's credentials go |
|---|---|
| GitHub | A GitHub environment with a deployment branch rule |
| GitLab | A protected environment, with protected variables |
| Azure DevOps | A service connection and an environment with a branch control check |

### Where the jobs run

The generated jobs run on your CI provider's hosted Ubuntu machines (on GitLab, on whichever runners take untagged jobs). To run them on machines of your own, name them in `haute.toml` and run `haute ci update`:

```toml
[ci]
runner = "pricing-linux"
```

What `runner` names depends on the provider:

| Provider | `runner` is |
|---|---|
| GitHub | A self-hosted runner's label |
| GitLab | A runner's tag |
| Azure DevOps | An agent pool |

You need machines of your own when the registry, or anything else the jobs reach, can only be reached from inside your network. The machines must:

- be Ubuntu or Debian, with Docker
- let a job install packages unattended
- reach the Python package index (PyPI), your base image's registry and your own registry

Your provider's page lists what else it needs: [GitHub Actions](github-actions.md#running-the-jobs-on-your-own-runners), [GitLab](gitlab.md#running-the-jobs-on-your-own-runners), [Azure DevOps](azure-devops.md#where-the-jobs-run).

Haute has no settings for an internal package mirror, a proxy or a pipeline template your organisation mandates. A team that needs those keeps a workflow of its own:

1. Delete the generated file's first line, which marks it as Haute's.
2. Set `provider = "none"` under `[ci]`.
3. Keep the `haute` commands the file runs.

`haute ci update` then leaves the file alone.

### Keeping the generated files up to date

The workflow files and `.env.example` are generated by the Haute version that ran `haute init`. Run `haute ci update` after upgrading Haute, and after changing any of:

- `[deploy] target`
- `[ci.staging] endpoint_suffix`
- `[ci.production] environment`
- `[ci] runner`
- `[ci] service_connection`
- `[ci] requirements_lock`, on GitHub and Azure DevOps
- the sign-ins in `connections.toml`
- the Python version in `.python-version`, on GitLab and Azure DevOps, whose files name the Python their jobs run. GitHub's jobs read the file itself

```powershell
haute ci update
```

It writes the files for the `[ci] provider` in `haute.toml`, as the installed Haute generates them:

- It rewrites each generated workflow file and `.env.example`. Changes you made to those files by hand are overwritten.
- It deletes the files Haute generates for another CI provider, or for the other kind of project (an automated project's or a [workbench project's](../../building-the-workbench/index.md)).
- It writes `.python-version` when the project has none, with the version of Python you are running Haute on.
- On GitHub or Azure DevOps with `requirements_lock = true` under `[ci]`, it raises the `haute` requirement in `pyproject.toml` to the Haute you run when the CI files would otherwise run an older one (the requirement leaves your version out, or `uv.lock` holds an older Haute): those files call `haute ci lock`, which older versions lack. It refuses, writing nothing, when `uv.lock` holds a newer Haute or `pyproject.toml` takes Haute from a path or a link.
- It changes no other file: `haute.toml`, `rating/` and `tests/` stay as they are.

It reports each file as updated or unchanged. A file it adds is recorded in version history at once, as a save on your working branch, and your next Commit takes it. Review what changed with `git status` and `git diff`, then commit it. (`git diff` alone does not list new files.)
