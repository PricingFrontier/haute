---
template: home.html
title: Home
hide:
  - navigation
  - toc
  - feedback
---

<div class="grid cards" markdown>

-   :material-rocket-launch-outline:{ .lg .middle } __Getting started__

    ---

    Set up your machine, install Haute and switch on the pricing assistant.

    - [Setting up your environment](getting-started/environment.md)
    - [Installing Haute](getting-started/installing-haute.md)
    - [Setting up the assistant](getting-started/assistant.md)
    - [Polars](getting-started/polars.md)

-   :material-graph-outline:{ .lg .middle } __Building the pipeline__

    ---

    Build the pipeline from nodes and the edges between them, and see how Haute runs it.

    - [Overview](building-models/index.md), [Node types](building-models/nodes/index.md)
    - [Project files](building-models/project-files.md), [Versions](building-models/versions.md), [Recovering a pipeline](building-models/recovering-a-pipeline.md)
    - [Execution strategy](building-models/execution-strategy.md), [Filesystem portability](building-models/filesystem-portability.md)

-   :material-table-edit:{ .lg .middle } __Building the workbench__

    ---

    Lay out the quote that underwriters key in: the schema of tables the pipeline reads, and the sheets that show them.

    - [Overview](building-the-workbench/index.md)
    - [Schema](building-the-workbench/schema.md), [Sheets](building-the-workbench/sheets.md), [Components](building-the-workbench/components.md)
    - [Preview](building-the-workbench/preview.md), [The underwriter app](building-the-workbench/underwriter-app.md)

-   :material-cloud-upload-outline:{ .lg .middle } __API Deployment__

    ---

    Release a pipeline as a pricing API through CI/CD.

    - [Overview](deployment/index.md)
    - [Before you start](deployment/before-you-start.md)
    - Targets: [Databricks](deployment/targets/databricks.md), [Docker](deployment/targets/docker.md), [AWS ECS](deployment/targets/aws.md), [Azure Container Apps](deployment/targets/azure.md)
    - CI/CD: [GitHub Actions](deployment/ci/github-actions.md), [GitLab](deployment/ci/gitlab.md), [Azure DevOps](deployment/ci/azure-devops.md)

-   :material-application-outline:{ .lg .middle } __Workbench Deployment__

    ---

    Release a workbench project as the underwriter app, with its quote store.

    - [Overview](workbench-deployment/index.md), [Setting up on Azure](workbench-deployment/setting-up-on-azure.md), [Releasing](workbench-deployment/releasing.md)
    - Targets: [Azure Container Apps](workbench-deployment/targets/azure-container-apps.md)
    - Database: [Quote store](workbench-deployment/database/quote-store.md), [Access](workbench-deployment/database/access.md), [Reading quotes with SQL](workbench-deployment/database/reading-quotes.md), [Changes](workbench-deployment/database/changes.md)
    - CI/CD: [GitHub Actions](workbench-deployment/ci/github-actions.md), [GitLab](workbench-deployment/ci/gitlab.md), [Azure DevOps](workbench-deployment/ci/azure-devops.md)

</div>

## Quick start

```bash
uv init my-pricing-project
cd my-pricing-project
uv add haute
uv run haute init
uv run haute serve
```

`uv init` creates the project that `uv add` then adds Haute to. `haute serve` opens the editor in your browser. [Installing Haute](getting-started/installing-haute.md) walks through each step.

## Node reference

<div class="haute-node-reference" markdown>

| Category | Nodes |
|---|---|
| Inputs | [Quote Input](building-models/nodes/quote-input.md) · [Data Input](building-models/nodes/data-input.md) · [Constant](building-models/nodes/constant.md) |
| Transforms | [Transform](building-models/nodes/transform.md) · [Edge Join](building-models/nodes/edge-join.md) · [Banding](building-models/nodes/banding.md) · [Rating Step](building-models/nodes/rating-step.md) · [Expander](building-models/nodes/scenario-expander.md) · [Source Switch](building-models/nodes/source-switch.md) |
| Models | [Model Training](building-models/nodes/model-training.md) · [Model Scoring](building-models/nodes/model-score.md) · [Load File](building-models/nodes/external-file.md) |
| Optimisation | [Optimisation](building-models/nodes/optimiser.md) · [Apply Optimisation](building-models/nodes/optimiser-apply.md) |
| Outputs | [Quote Response](building-models/nodes/output.md) · [Data Output](building-models/nodes/data-output.md) |
| Analysis | [Explore](building-models/nodes/explore.md) |
| Organisation | [Submodel](building-models/nodes/submodel.md) · [Reusing a node](building-models/nodes/instances.md) |

</div>
