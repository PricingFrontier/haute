# Workbench Deployment

A [workbench project](../building-the-workbench/index.md) doesn't release an API. It releases the **underwriter app**: an app of its own, separate from the Haute editor, where underwriters fill in quotes on your sheets.

- The sheets look as they do in [Preview](../building-the-workbench/preview.md), with none of the editor around them.
- Your pipeline is packed into the app and prices the quotes.
- Underwriters save and manage their quotes in the app too. It keeps them in its quote store, a database ([Quote Store](database/quote-store.md)).

!!! tip "New to Git, pull requests, or CI/CD?"
    [Before You Start](../deployment/before-you-start.md) explains the terminal, Git,
    staging and production, and CI/CD in plain English.

---

## How a change reaches underwriters

1. Change the pipeline, the schema or the sheets, and [try the app on your machine](#trying-the-app-on-your-machine).
2. Push and open a pull request. CI builds the release and tests the packaged app.
3. Merge to `main`. The new release is rolled out to the staging app, and staging is then compared with production on saved quotes.
4. Read the impact report, then start the production rollout.

[Releasing](releasing.md) covers each step.

## A release

A **release** is your project packed into an app: CI builds one on every pull request and merge, and each hosted app runs one. It holds:

- your pipeline, checked and bundled;
- your sheets, and the code that serves them;
- the results of your [test quotes](../building-the-workbench/preview.md#test-quotes), priced and compared, in `test_quotes_report.md`, which CI keeps with the run.

The release's id changes when anything that prices a quote changes. The app shows the id in the bar at the top of the page.

## The environments

Each environment has its own app and its own quotes. The quotes are kept in a database of its own, or in a SQL schema of its own inside a shared database ([Quote Store](database/quote-store.md)):

| Environment | App | Rolled out |
|---|---|---|
| `dev` | `haute app serve` on your machine, and the dev app if you have one | The dev app: by hand, from the branch you want to try |
| `staging` | The staging app | On every merge to `main` |
| `prod` | The production app, the one underwriters quote in | By hand, to the release that staging is running |

Every app but production's has a thin red border round the page, so nobody takes it for the one underwriters quote in.

## Trying the app on your machine

Run `haute app serve` to see the sheets and the Quotes page as underwriters will, before you merge. It builds the app from the project as it is saved and serves it at `http://127.0.0.1:8001/`, signed in as your git identity.

- **Only your machine can reach it**, at `127.0.0.1` or `localhost`: the app refuses any other name for your machine.
- **Its quotes are kept in the `dev` database** ([Quote Store](database/quote-store.md)), reached through its connection in `connections.toml`. The app checks its tables as the hosted app checks its own.
- **After a change to your schema**, the app still opens, but no quote can be opened, made, priced or saved until you run the schema's SQL (the script **Export SQL** writes) on `dev` ([Database Changes](database/changes.md)). Under each table, the app lists every field whose column the database is missing or holds differently from the schema, by its label and column. The Quotes page still lists your policies as long as the `quote_details` table matches the schema.
- **It checks less than CI.** It doesn't price your test quotes or check the pipeline as CI's build does, so it opens even while those checks would fail. CI still runs them on your pull request.
- **`haute app serve --reader`** signs you in as an underwriter who may only read quotes.

`haute app serve` builds no image, so it also works on a computer where uv is barred ([When uv itself is barred](../getting-started/installing-haute.md#when-uv-itself-is-barred)).

## Who does what

| Who | What they do |
|---|---|
| You, the pricing team | Build the pipeline and the workbench, try the app on your machine, merge, read the impact report and start the production rollout. Run your schema's SQL on each environment's database when the schema changes ([Database Changes](database/changes.md)) |
| Your IT team | Set up the registry, the apps, underwriters' sign-in and CI's access, once ([Setting Up on Azure](setting-up-on-azure.md)), and look after their secrets and images from then on ([Azure Container Apps](targets/azure-container-apps.md#what-your-it-team-looks-after)) |
| Your database's owners | Give each hosted app a database user and a way through to the server ([Database Access](database/access.md#what-the-databases-owners-set-up)), and give your team its own access ([Signing in on Azure](database/access.md#signing-in-on-azure)) |

Who looks after the databases differs from company to company. These pages assume your team can change the tables in every environment's database. If someone else runs SQL for you, send them the script.

## The pages

Which pages you need depends on who you are:

- **You, the pricing team:** this page first. Then your steps in [Setting Up on Azure](setting-up-on-azure.md), whose table [Who does each section](setting-up-on-azure.md#who-does-each-section) says which are yours. After that, [Releasing](releasing.md) and the CI/CD page for where your repository is cover each release. Read [Database Changes](database/changes.md) each time your schema changes, and [Reading Quotes with SQL](database/reading-quotes.md) for your reports.
- **Your IT team, setting up once:** [Setting Up on Azure](setting-up-on-azure.md), from the top. It gives every step in order, starting with what to check and ask for before you begin. From then on, [What your IT team looks after](targets/azure-container-apps.md#what-your-it-team-looks-after) lists what needs upkeep.
- **Your database's owners:** [Database Access](database/access.md), once. If they run your scripts for you, [Running it](database/changes.md#running-it) too.

When you run `haute init`, it asks where the app runs, which database keeps its quotes, and where the repository is. The **Targets**, **Database** and **CI/CD** pages follow those three answers.

| Page | What it covers |
|---|---|
| [Setting Up on Azure](setting-up-on-azure.md) | Every step on Azure DevOps, Azure Container Apps and Azure SQL before the first release, in order |
| [Releasing](releasing.md) | How a merged change reaches staging and production, the impact report, undoing a release, and trying a branch on the dev app |
| **Targets**: [Azure Container Apps](targets/azure-container-apps.md) | The apps in `haute.toml`, how underwriters sign in, the image, what the apps need and why, and their upkeep |
| **Database**: [Quote Store](database/quote-store.md) | The environments, where their databases are, the connections on your machine, and an Import's connections |
| **Database**: [Database Access](database/access.md) | Who signs in to the databases and how, what the database's owners set up, and Azure SQL Managed Instance |
| **Database**: [Reading Quotes with SQL](database/reading-quotes.md) | How saved quotes are laid out in the tables, for your reports |
| **Database**: [Database Changes](database/changes.md) | Changing an environment's tables when your schema changes, without closing quotes, and renaming the quote's reference |
| **CI/CD**: [GitHub Actions](ci/github-actions.md), [GitLab](ci/gitlab.md), [Azure DevOps](ci/azure-devops.md) | The workflows `haute init` writes for where your repository is, and what to set up there |
