# The underwriter app on Databricks Apps

**Status (21 December 2026):** an exploration made on 20 December 2026 and filed here the next day. Nothing in it is decided, and nothing in it has been built or run. It is background for `WB-07` in the [workbench roadmap](workbench.md), which plans a Databricks App as the app's first other host, and it owns no work.

The [fact sheets](databricks-workbench-facts.md) hold the evidence: what the repository said at commit `f71a61479`, and what the Azure Databricks docs said on 20 December 2026. Both go out of date, so check a fact again before building on it.

## How this was produced

**The question.** Could the underwriter app be hosted on Databricks Apps, and be developed and maintained by pricing analysts, with Delta tables on the data side?

**Why it was asked.** On Azure, a workbench project's pipelines run on a build machine inside the company's network, because Microsoft's hosted agents cannot reach a private registry or apps with no public address. That machine needs outbound internet access (PyPI, GitHub, Docker Hub, the Debian and Ubuntu package servers, Microsoft's container registry, the Azure CLI installer), which an IT team may question. It also signs in to the apps and can read production quotes, and on a kept machine a branch's job could tamper with a later production release. So each design was also asked whether a Databricks App host removes that machine.

**Who wrote what.**

- Three workers wrote the fact sheets: the app as the repository holds it, the Azure Databricks docs on Databricks Apps, and the docs on Delta tables and Lakebase as an app's record store.
- Four workers each wrote a design from the sheets, one angle each: the release loop, the quote store, packaging and run time, and security and what IT approves. Each could read the repository and look up a missing fact, giving the URL and an exact quote.
- One worker wrote the critique from the four designs.
- The main session wrote the synthesis. It checked these against the source and the pages, and took the rest as the workers reported it: `WB-07`'s entry; the store's stated requirement (`src/haute/_quote_store/_providers.py:8-9`) and its token per connection (`_providers.py:230-263`); the edit leases held in memory (`src/haute/_workbench_app_editing.py:1-12`); `principal()` and `may_edit()` (`src/haute/_workbench_app.py:799-821`); the deployed Python version (`src/haute/_project_python.py:185`); the editor running as the app's service principal (`databricks_app/LEARNINGS.md`); the set-up page's lines on public addresses, a package mirror and uv; and three pages fetched again, the Apps deployment page, the release notes' coming API access rule and the Lakebase SQL editor's limits.

**The terms each design was held to.**

- Analysts are pricing analysts, not engineers. They work in Haute's editor and on the git host's site, and after first set-up never at a terminal.
- The bar is handover: the pricing team maintains and releases new versions alone for months, with nothing that needs an engineer to rescue it. That covers the changes they make (a rate, a rating table, a model file, a new form field, test quotes), what drifts with no change of theirs (runtime and package versions, expiring secrets) and the platform's own behaviour (restarts, cold starts).
- The tests and the impact comparison are automatic gates in a release, never run by a person.
- Mechanisms are standard building blocks of the platform that any company could reasonably set up. An unreasonable constraint is stated as a requirement for IT, not engineered around.

**The six questions each design answers** (the designs call them "the brief's questions"):

1. **The build machine.** Does a release still need a machine inside the company's network? If anything still downloads from the internet: what, from where, on whose compute, and whose firewall or egress policy governs it.
2. **The gates.** Today's release builds and validates the pipeline and prices every test quote; tests the packaged app against a throwaway store; rolls staging out, checks it while signed in and puts it back on failure; prices up to 100 of production's final quotes on both releases; waits for a person to approve production; runs one rollout at a time; records the release; and rolls back by a revert on `main`. For each gate: where it runs, or that it is dropped and what is lost.
3. **The analyst's clicks** to change a rate and release it, and to add a form field, which changes the store's tables.
4. **What IT sets up once and must approve**, including anything an account or workspace admin must do.
5. **What Haute would have to build**, and the seam it attaches to.
6. **What is unverified.**

**Reading the cites.** The designs cite the fact sheets by section: `WB §4`, `W§4` and `W4` are section 4 of the workbench sheet; `Apps`, `APPS`, `A§` and `A` are the Apps sheet; `Data`, `DATA`, `D§` and `D` are the data sheet; `nf n` and "Not found n" are item n of the Apps sheet's "Not found / unclear" list. The workbench sheet opens with the short names for files (`APP`, `ROLL`, `SETUP`, `LEARN` and the rest); line numbers are those of commit `f71a61479`. `S§n` is a section of `docs/workbench-deployment/setting-up-on-azure.md`. Where the critique says "Release", "Store", "Runtime" or "Security", it means one of the four designs below.

## Synthesis

### Verdict

- Feasible on paper, untested. Every release route rests on at least one behaviour the Databricks docs don't state.
- Not a quick answer to an IT team that questions the build machine's outbound access. It is unbuilt, it swaps a firewall list for larger approvals, and it depends on how the company runs Databricks.
- Delta tables are the wrong place for the quotes. Databricks' managed Postgres (Lakebase) fits, with a copy in Delta for analysts.

### Why not Delta for the quotes

- Delta's primary, foreign and unique keys are "informational only and aren't enforced". Haute's store relies on enforced keys to stop a duplicate reference and a repeated save.
- Delta has no locks. When two people save at once, one write fails and the app must retry. A save would be about 30 statements through a SQL warehouse, with latency the docs don't give.
- Table changes can't run inside one transaction, so a failed change leaves the tables half changed.
- Databricks' own compute-choice table sends "frequent row-level inserts, updates, and deletes" to Lakebase, generally available on Azure since 2 March 2026. Haute already has a `postgresql` provider.

### The combination to take forward

The main session's pick across the designers' options; no designer wrote exactly this.

- Host: `haute app build` writes a source folder (no image); Databricks installs the packages and starts it. Sign-in from the workspace's proxy header. One instance. This is `WB-07`.
- Quotes: Lakebase, one project per environment. Analysts query a Delta copy. Model files over 10 MB in a volume. Rating tables stay in the release.
- Release: today's pipeline without Docker or a registry, on the git host's own hosted agents. Build, test quotes and the packaged-app test need no credentials. The agent then signs in to Databricks without a stored secret to deploy, check and run the impact. Approval stays on the git host. Two workspaces.
- Deploy source, an unresolved trade: a `release` branch in Git (each deployment maps to a commit, but CI needs push rights on it and Databricks holds a Git credential that can lapse) against an uploaded workspace folder (no Git credential, but editable and with no commit to point at).

### The build machine

- Gone when the workspace accepts sign-ins from outside under an identity rule.
- With public access off, a hosted agent cannot get in, so a machine inside returns with a shorter list: no Docker Hub, Debian or Ubuntu package servers, or Azure CLI installer.
- PyPI stays either way. Databricks' compute downloads the packages at each deployment, under a network policy an account admin sets (PyPI's two hosts, a private index, or none with wheels on a volume).

### Developed and maintained by analysts

- A rate change: the same clicks as today.
- A new form field: unresolved. With Private Link and public access off, Lakebase's SQL editor runs each statement on its own (L1 in the store design, fetched again by the main session), so a failed script half applies. The alternative is the release applying simple additive changes itself, which reverses "Haute never changes an environment's tables".
- Where they work: on a laptop as today, which needs a route and a new sign-in to the dev store; or in the editor on Databricks Apps (`databricks_app/`), where today everyone acts as the app's service principal and the editor runs their Python as it. With that closed, analysts would need only a browser, and the laptops' own outbound list would go (the main session's inference; no design examined it).
- What they cannot fix alone: a platform Python change, a lapsed Git credential, a restart that fails its start, Databricks' API access rule (existing accounts from 15 March 2027; accounts created on or after 17 December 2026 deny API access until an admin adds rules).

### What else gets weaker than today

- Production no longer runs the exact image staging tested. Packages are installed afresh at each deployment; hash checking there is undocumented.
- Python: pip-based apps run 3.11, and a project may be on a later version (the set-up page's example is 3.14). Another version needs the uv route, whose Python source is undocumented.
- No edit role: the proxy's headers carry no groups.
- The signed-in check before traffic moves is lost: no per-deployment address was found.
- New approvals for IT: production quotes on Databricks' serverless compute, underwriters as Databricks account users, a fixed address on `databricksapps.com`, release checks on Microsoft-hosted agents that read up to 100 production quotes.

### Where the designs disagreed

- Where gates run: hosted agents calling in (release loop, security) against a job inside the workspace (packaging). The synthesis sides with hosted agents: they keep today's loop and an approver who is never the author. The job had no push trigger and its approval is only run permission.
- Editor as release console: rejected. It runs analysts' Python as the app's identity, so a gate it reports is not independent.
- The critique's verdict: the idea fails as a reply to an IT team's objection to the build machine, and may stand later for companies already on Databricks. That rests on the company closing public access to its workspace, as the Azure set-up gives its apps no public address. Where public access stays on under an identity rule, the hosted-agent route is open on paper. Which of the two holds is the first question to ask.

### A lead for the Azure set-up

Untested; the critique raised it too. The build and the packaged-app test reach nothing private. On Azure, the image could be built on a Microsoft-hosted agent and handed to the inside machine as a pipeline file. Docker Hub, Debian and the test-database image would then leave the inside machine's list. PyPI stays, because the inside job still installs Haute for the rollout and the impact, unless that environment is handed over as well. IT would have to accept an image built outside its network.

### Find out first, cheapest first

1. Ask the company: is there an Azure Databricks account, who runs it, and is public access to the workspace off?
2. Ask what its IT team objects to in the build machine: the number of hosts, any internet reach, or a machine holding production access.
3. Send a forged `X-Forwarded-Email` to a deployed editor app, as a user and as a service principal.
4. Restart a stub app with its package index blocked, and with its health check failing.
5. Lakebase: Haute's store opened by an app's service principal; two creates of one reference; a connection after the first token expires; a script whose second statement fails.
6. A hosted agent with federated sign-in against a workspace set up as the company's IT would set it.

### The owner's calls if it goes further

- May a first project be the first on a new host and a new store at once?
- Do these still hold: Haute never changes tables, the edit role, the impact gate, production running exactly what staging ran?

### Not established

Cost against today (apps with no documented idle stop, Lakebase projects). Build effort (about twenty items across the designs, no estimate). Whether Lakebase enforces keys (the docs say only "standard Postgres"). Whether private endpoints cover Apps. Licences for underwriters.

## Critique

Cites: **W§, A§, D§** fact sheets; **nf n** the apps sheet's "Not found" list; **SETUP** `docs/workbench-deployment/setting-up-on-azure.md`; **LEARN** `databricks_app/LEARNINGS.md`. **[K]** kills the recommendation named if false.

**Verdict.** As a reply to an IT team that questions the build machine's outbound access, the idea fails: the downloads move to compute IT cannot inspect, and a firewall list is traded for the six approvals in Security §6, production quotes on a vendor's serverless compute first among them. As a later host for companies already on Databricks it may stand, after a spike.

### The five risks

**1. It does not remove the objection for a company that chose private networking.**

- Today "The apps have no public address" (SETUP:57). The same posture on Databricks is Security's posture 3, which "probably brings one back". Release 1 and Security's postures 1 and 2 need public ingress left on and an agent let in from the internet.
- The downloads continue, from "compute holding production's identity" (Security §4). Posture 2 avoids that only with "an index or wheel store someone owns": the mirror that would shrink today's list too. There the blocker is one setting: "Haute has no setting for a proxy or an internal package mirror" (SETUP:60).
- The tamper problem is already solved on Azure: "A fresh machine for each job" (SETUP:1752-1758).
- **Which would IT accept faster?** Azure, though it is no small job: a mirror covers one row of nine (SETUP:314-324), the base image, system packages and test database need sources of their own, and fresh machines add hosts (SETUP:1756). Each step still narrows today's list and adds no vendor, data location or user population. Databricks' real gains: no Docker Hub, no system package servers, no expiring sign-in secrets.

**2. Production stops running a fixed, tested artefact, and analysts cannot repair what drifts.** Today's image goes to production by digest (W§4); Security concedes "production no longer runs the image staging tested". The 2026 spike, before zero-downtime deployments, saw "`apps start` kicks off its own deployment of the last-synced source" (LEARN:44-46) and "the app venv persists across deployments" (LEARN:177-183). Runtime's lock is "for CPython 3.11"; today a deployment runs "the one the deploy itself was validated on" (`src/haute/_project_python.py:185`), and the setup page's example is `3.14` (SETUP:189). So every project is pinned to 3.11, or takes the uv route, whose Python source is nf 3.

| Six to twelve months on | Who notices, what they see | Can an analyst fix it? |
|---|---|---|
| The platform's Python or Ubuntu moves | The next deployment's hashed install fails; on a restart, unknown | No: the supplier re-targets the lock |
| The app's Git credential lapses | Pipeline: a red deploy. Deploy-on-push: nothing red | No: needs `CAN MANAGE` on the app's service principal (A§4) |
| A restart with the start gate failing or the volume unreachable | Underwriters: no app. No run fails; logs go when compute stops (A§14) | No: a revert re-runs the same gate |
| A table script half applies | Underwriters: quotes closed | No |
| The API ingress rule | The next release: refused. Underwriters too, if the app's own calls count | No: an account admin |
| A preview changes (user-token scopes, A§8) | Whoever releases next | No |

For a new account the ingress rule is immediate: "The requirement applies immediately to accounts created on or after December 17, 2026. In these accounts, the default policies deny API access until an admin adds allow rules." (`https://learn.microsoft.com/en-us/azure/databricks/release-notes/whats-coming`)

**3. There is no combined design.** Three build places, each on a different unknown. The load-bearing ones:

- The company keeping public access off, when "all public ingress is blocked" (A§11) **[K: Release 1, Security 1 and 2]**; a job deploying an app and reaching it, nf 7 **[K: Runtime C]**; the service hook reaching a restricted workspace, nf 6 **[K: Release 2, Runtime B]**.
- The proxy overwriting a forged `X-Forwarded-Email` **[K: all]**; what a service-principal caller carries **[K: the hosted check, the impact]**.
- What a restart reinstalls, and what serves if its health check fails **[K: the start gate]**.
- Private endpoints covering Apps, nf 8 **[K: Store A, posture 3]**.
- Lakebase: enforced keys and one-transaction table changes (D§11), a group's role in its editor, sign-in after the first token expires **[K: Store B, C]**.
- Also open: underwriters with no workspace opening the app (A§7); licences (nf 11).

Treated as settled on thin support: Runtime B's one-at-a-time, "platform refuses a second deployment (LEARN:44-47)", which Release lists as unknown; Runtime's "the proxy cannot be turned off", read from a sentence about public access.

**4. The host forces a new store, so a first project starts on three unproven things at once.** Keeping Azure SQL hangs on endpoints that omit Apps (A§10) and three `apt-get` libraries (`src/haute/deploy/_container.py:1074-1079`) where "You can't install system-level packages" (A§1). So: a host not started (WB-07, W§2), Lakebase with no code or tests (W§3), a federated pipeline no generator writes (W§5). The four build lists hold about twenty items with no estimate; the 1,800-line Azure setup page is set aside. Nobody costed it: Medium apps with no documented idle stop (A§12) and four Lakebase projects, against 0.5 CPU apps that stop when idle (W§1).

**5. Table changes and access are weaker than today.** The script "runs as one transaction" (`docs/workbench-deployment/database/changes.md:63`); with public access off, Lakebase's editor gives "a partial commit" (Store L1), and the alternative is a terminal. "Any user in a workspace can create Databricks Apps" (A§4), and no header carries groups (A§8). Today's image runs on any container host; this bundle runs nowhere else, at an address that can never change (A§9).

### Contradictions

| Question | Positions | Facts support | What the loser got wrong |
|---|---|---|---|
| Build and gates | Release, Security: hosted agents. Runtime: a workspace job. Fallback: deploy-on-push | Hosted agents, with public ingress left on (A§11) | Runtime's "it alone meets all four needs" rests on three of its own [U]s; its job's downloads are the build machine again. Release 2 removes "every inbound call", yet the hook is one. Runtime B "Removes CI", yet CI makes the lock where laptops bar uv (SETUP:61) |
| Deploy source | Release: an uploaded folder, Git-only **off**. Security: Git-only **on**. Runtime: a `release` branch | Git (A§6) | Release ignores the 10 MB file limit (A§2). Security deploys "`main`'s commit", which holds no built release |
| Workspaces | Release, Security: two. Runtime: one | Two (A§6) | Runtime's promotion and impact must then cross workspaces |
| Who changes tables | Store: the pricing group's role, or the release. Security: the app is "sole holder of the store's grants". Release: analysts "hold nothing" in production | Today's rule (W§3) | Analysts cannot hold nothing and run production's SQL |
| Edit role | Runtime: none, a second app, or the user's token. Security: "from group membership (L1)" | None | L1 covers granting to groups, not reading membership. `--reader` is local only (`src/haute/_workbench_app.py:809-810`) |
| Approval | Release, Security: the git host. Runtime: run permission on a job | The git host (A§6) | Run permission has no "never the author" |

### What survives

Nothing as a reply to that IT team, except Release's finding that the build and packaged-app test "reach no host". On Azure too, that would leave only the push, the rollout, the signed-in check and the impact needing a machine inside: untested. The smallest version the critique could not knock down, and only if experiments 2 to 5 pass: a Databricks App host for a company already on Databricks with public ingress left on and an admin on call; the git host's pipeline with federation; two workspaces; no edit role; tables changed by the database's owners; no start-up pricing gate; Lakebase proven separately first.

### Experiments, cheapest first

1. **Ask the company** (below). No account, or public access off: stop.
2. **Forged header**, on the editor app already deployed (LEARN:61): a forged `X-Forwarded-Email` from a signed-in user and from a service principal. A forged name arriving ends the sign-in design.
3. **Restart**, three runs of a stub app: started with its index blocked; with its health path failing; with its source folder edited. A reinstall, or nothing serving, ends the start gate.
4. **Lakebase**: Store's test, plus a script whose second statement fails, with public access off. A partial commit ends analyst-run table changes.
5. **A hosted agent with federation** against a workspace set as the company's IT would set it. Refused: the machine returns and the idea has lost its reason.

### Questions only the owner or the company can answer

**The company**

- Is there an Azure Databricks account, and who administers it? Is public access off?
- What does its IT team object to in the build machine: the number of hosts, any internet reach, or a machine holding production access? Would a mirror and fresh machines close it?
- Would IT approve Security §6's list?
- Which Python is the project on?

**Owner**

- May a first project be the first on a new host and a new store at once, and wait for both?
- Do these still hold: "Haute never changes an environment's tables", the edit role, the impact gate, production running exactly what staging ran?
- Who is called when the app is down after a restart?

## Design: the analyst's release loop

Citations: WB, Apps and Data are the fact sheets, by section.

### What decides it

The build and the packaged-app test reach no host (WB §4). In every option they run on the git host's own agents as required pull request checks, with no credential and no path into the company's network. Only the deploy, the signed-in check, the impact and production's rollout must reach the workspace; the options differ in who makes those calls.

**Environments.** `[workbench.app.<env>]` names a workspace and an app, so IT chooses. This design follows the docs (Apps §6) with two workspaces, non-production (editor, dev, staging) and production alone, where analysts hold nothing; a production table change or log read then means a second workspace.

### Option 1 (smallest): a hosted pipeline that only calls Databricks

Today's pipeline without Docker or a registry, on the git host's hosted agents. The agent builds the release folder as the App's source bundle (WB-07, WB §2), uploads it to a workspace folder named by release id and calls the deployment API (Apps §4), signed in by workload identity federation, so no secret (Apps §11). Uploading keeps a Git token out of Databricks. Three principals: a non-production deployer; a production deployer issued only to approved runs on `main`; a checker with `CAN USE` alone on staging and production, which runs the impact before approval.

- **Removes:** the build machine, registry, image and every firewall rule the build needs in the company's network. Each job gets a fresh agent (unverified), so no kept machine.
- **Costs:** each workspace must admit those principals from the internet: "Hybrid access" with a context-based ingress rule for each, covering the API and the "Apps runtime" (Apps §9, §11). Under "No public access" nothing gets in; changing that is a requirement for IT.
- **Risks:** credentials outside the company's network deploy production, and the checker opens production's quotes on a hosted agent (IMP:6-8). Six months on: the March 2027 API ingress rule (Apps §11) stops every release if IT then chooses private-only; the platform's Python changes under a lock made for one version (Apps §1, WB §4) and no gate runs.
- **Open:** hosted agents against a restricted workspace (Apps not-found 9); a principal with `CAN USE` alone calling an app in a workspace it does not belong to.

### Option 2: push deploys, the platform gates

Staging follows `main` and production a protected `production` branch, by Databricks' automatic deployment (Apps §4). Databricks reads project source, so the app builds its release at start, as `haute app serve` does (WB §1), from a lock the pull request's hosted run committed. The only gate after the deploy is the app's start-up, behind the `app.yaml` health check: the release prices its test quotes before the health path answers, and a failed start leaves the previous deployment serving (Apps §6).

- **Removes:** option 1's list, plus every inbound call and outside credential. Nothing outside reads quotes.
- **Costs and risks:** the impact and the signed-in check go (table). The Azure DevOps hook hangs on one user's Git credential, and the app's Git credential may be a personal access token (both quoted below); when either lapses, pushes stop deploying and no run goes red: a failed deployment shows only in Databricks. A squash merge into `production` diverges the branches beyond an analyst's repair, so its policy allows merge commits only.
- **Open:** whether the hook reaches a restricted workspace (Apps not-found 6); whether a push during a deployment queues or is dropped (the spike saw one refused, LEARN:44-47); whether a job the app holds (Apps §4) could run the impact: unexplored.

### Option 3 (most ambitious): the editor as release console

The hosted editor (WB §6) runs every gate and deploys by API with the forwarded token of whoever clicks (Apps §4, §8), so permission on the production app is the approval. It removes the pipeline and the ingress rule: the editor is already inside.

It fails as the enforcer. The editor runs analysts' Python as its service principal (LEARN:243-248), so a gate it reports is not evidence, and an approver's token sits in that process: the kept machine's tamper problem, moved. The token probably does not cross workspaces (unverified), forcing one workspace. It survives as a view: a **Releases** panel showing each environment's release and linking out to the run and the approval, and **Try on dev**.

### Where each gate runs

The build, test quotes and packaged-app test are as above in both.

| Gate | Option 1 | Option 2 |
|---|---|---|
| Dev app | Hand-run stage, as today | **Deploy** in the workspace, from a branch |
| Staging rollout and check | Pipeline deploys, then calls `/api/app/release` with a token (`/health` is outside `/api/`, Apps §8) | Push; start-up gate. Signed-in check dropped |
| A gate fails after the deploy | Pipeline redeploys the previous release folder; the run is red | Deployment fails, the previous one serves; nothing red on the git host |
| Impact | Pipeline, as the checker, both apps over HTTPS | Dropped: no price movement on real quotes before approval |
| Approval | A named approver role on the git host's `production` environment, never the author (WB §4) | Required reviewers on the pull request into `production`; nothing ties it to what staging ran |
| One at a time | Pipeline lock (WB §4) | Branch merges; Databricks' behaviour unknown |
| Record | The app's `/api/app/release`, the environment's run history, audit `deployApp` (Apps §14) | `production`'s history, the Deployments page |
| Rollback | Revert on `main`, released again | Revert on `main`, then a promotion |

### The analyst's clicks (option 1)

**A rate.** Change it, Preview, Commit and Push in the editor; open the pull request; merge when the checks pass; read `impact-report` on the run; the approver approves production. As today (WB §7).

**A form field.** Add it in the Schema pane and Export SQL; have the SQL run on each environment's store before merging (the store designer's ground); then as a rate. Skipped, the release stays with its quotes closed and the run names each difference (WB §4).

### The build machine

None inside the company's network. A hosted agent downloads packages and uv on Microsoft's or GitHub's network. Databricks installs the release's lock on its serverless compute, under the account's network policy, set by account admins: `pypi.org` and `files.pythonhosted.org`, or the workspace's configured repository (Apps §2, §3).

### IT sets up once (option 1)

- The workspaces; each environment's app, created by IT with automatic deployment and "Only allow app deployments from Git" off (Apps §4); its store and grants.
- Account admin: the three service principals and their federation policies for the git host; the egress policy above; the ingress rule.
- Git host: branch policy on `main`; the lock and the approvers on `production`.

### Haute builds

- `databricks-app` in `APP_HOSTS`, with its `[workbench.app.<env>]` keys (WB §5).
- A second `ContainerAppHost` and `AppReader` (ROLL:177-204, IMP:104-109); the CLI and `app_environment` un-hard-coded (WB §5).
- The hosted check for a token caller; CI generation on hosted pools with federation sign-ins (SCAF:3674-3675).
- The start-up gate, with the test quotes packed into the release (not there today, WB §1).

### Unverified

- Looked up, `https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/zero-downtime-deployments`: "the health check path must also return a `2xx` response within its timeout (default and maximum: 300 seconds)"; "If the build or startup fails, Azure Databricks keeps serving the previous deployment, and the failed deployment appears in the app's deployment history."
- Looked up, `https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/deploy`: "Azure Databricks creates the service hook using the Git credential of the user who enables automatic deployments"; "If the service principal's Git credential is invalid or expired, the deployment fails." Its example credential is `"personal_access_token": "YOUR_TOKEN"`.
- Not established: whether the health check runs on a platform restart, and what serves if it fails then; hash checking in Databricks' install (Apps §2); who may create a federation policy.

### Recommendation

Option 1, with option 2's start-up gate added if the test allows: it is the only gate that could run when the platform changes and the team changed nothing. But on a restart no previous deployment stands by, so a failing gate may leave production serving nothing, and every test quote must price inside the 300-second cap while the set grows. Option 3's view comes later. Option 2 is the fallback where IT keeps "No public access"; it costs the impact.

**First test.** A Microsoft-hosted agent, signed in by federation, against two workspaces in the ingress mode the company's IT would run: deploy a three-file app from an uploaded folder; call its `/api/` route as a principal with `CAN USE` alone; deploy one whose health path never answers and confirm the old one serves; then stop and start it with the health path failing. If the agent cannot get in, option 1 is dead there.

## Design: where the quotes live

Cites: **W**, **A** and **D** are the workbench, Apps and data fact sheets, with the section number. **L1 to L6** are pages fetched for this design, quoted at the end. "Unverified" marks an assumption.

### Verdict

- **Rule out Delta tables as the quote store.** The store relies on keys the database enforces (W3). Delta's are "informational only" (D5), and the docs send "frequent row-level inserts, updates, and deletes" to Lakebase (D1).
- **Recommend option C, the split:** quotes in Lakebase through the existing `postgresql` provider; the analysis copy, model files and reference data in Delta and volumes.
- **Option A, keeping Azure SQL,** changes least in the store but hangs on three unknowns.

### Why not Delta

| The store today (W3) | On Delta, through a SQL warehouse | What goes wrong |
|---|---|---|
| A save: compare-and-swap `UPDATE` (`rowcount == 1`), one transaction over every table | An interactive multi-table transaction (D4) | These "support table-level concurrency" (D4): read here (unverified) to mean that saves of different quotes collide, and the store must run the loser again (D3) |
| Delete and insert per table | The same | About five statements per table per save (W3): some 30 round trips for six tables. Statement latency is not in the docs (D2) |
| Unique `operation_key`: a repeat raises `IntegrityError` | `MERGE` | Nothing raises. Whether two concurrent inserts of one key both commit: not found (D5) |
| A taken reference; the next option number held by a no-op `UPDATE` | No locks (D3) | Two quotes under one reference and option, which an engineer must repair |
| `haute_activity`'s identity column, which orders the log (`_quote_store/_book.py:568`) | None | It "disables concurrent transactions"; the concurrent kind is Beta and cannot be written in a transaction (D5) |
| Fit check on keys and privileges | Keys declared | It passes on keys nothing enforces. A fourth provider is needed (W5) |
| Change script in one transaction | Statement by statement | No DDL in a transaction (D4): a failed script leaves tables half changed |

A stopped serverless warehouse takes "between 2 and 6 seconds" to start (D2): the first click after a quiet spell waits, or a warehouse stays on all working day in each environment, and "Idle SQL warehouses continue to accumulate DBU" (D2). Rates are not in the sheets.

### The four options on the same terms

| | 1. Delta | A. Azure SQL kept | B. Lakebase |
|---|---|---|---|
| New field: who changes the tables | Analyst in the SQL editor; no all-or-nothing script | As today: the team or the DBAs run the exported script (W3) | Next section |
| Dev, staging, production | A catalogue each (D9) | A database each | A project each, in that environment's workspace (A6, D14). Not child branches: they copy the parent's quotes and cannot be registered (L5, L4) |
| Throwaway test store | A schema per run | SQLite | `server_store`'s `CREATE DATABASE` (`_workbench_app_test.py:152-184`) in a test project, if the gate's role can hold CREATEDB (L5, unverified); else SQLite, losing the production-engine check |
| Backup and restore | Time travel, 7 days by default, per table (D7) | The company's backups | Point-in-time restore, 2 to 30 days (D13). It makes a new branch and an admin must re-point the app (L3): a rescue risk |
| What analysts query | The tables | As today | A read-only registered catalogue whose queries "run on your Lakebase compute" (D12), beside underwriters' saves |

**C, the split,** is as B on every row, except that analysts query Delta copies, off the Lakebase compute.

The impact gate is the same in all four: it reads production's final quotes through the production app's own routes (W4), never the database. Its sign-in is the security designer's.

A workspace each has a cost: tokens are workspace-scoped (D14), so the Schema pane's Compare needs a sign-in per workspace, or the analyst exports against dev alone, which serves all three (`docs/workbench-deployment/database/changes.md:108`). One workspace with three projects avoids that and gives up A6's separation.

### Changing tables on Lakebase

- **Ownership.** IT makes a Postgres role for the pricing group, which owns the tables, so a leaver strands nothing; moving ownership later takes several psql steps (L6). The app's role gets table grants. The platform also gives it `CREATE` on the database (D11), which today's app never holds.
- **Smallest.** The analyst pastes the exported script into the Lakebase SQL Editor under the group's role. With public access disabled, that editor runs a script "without a shared transaction. A partial script failure results in a partial commit" (L1), and the alternative is psql, a terminal. One `ALTER TABLE ... ADD` is safe; a type change or a rename is not.
- **Ambitious.** A release step plans from the environment's catalogue (`_quote_store/_migrate.py`, `_compare.py`). If every step creates a table or adds a column, it runs them in one transaction before the rollout; anything else stops the release and names the script. This reverses "Haute never changes an environment's tables" (W3): the owner's call. Lost: a person reading each script. The release identity gains DDL on production.

### The options carried forward

- **A. Keep Azure SQL.** Removes nothing and needs no store code; costs a serverless private endpoint (A10). Three open risks: Apps are not named among private-endpoint sources (A10); `mssql-python` needs three system libraries (`deploy/_container.py:1074-1078`), and "You can't install system-level packages" (A1); with no managed identity, the app needs a client secret that expires (unverified).
- **B. Lakebase.** Removes Azure SQL, its endpoint, the ODBC libraries and every database secret: the hourly token is checked "only at login" (D11), and the store already asks for one per connection (`_quote_store/_providers.py:243-246`). Costs Lakebase compute from 0.5 CU (D13). The first project on it then runs on `postgresql`, which has no Lakebase tests (W3).
- **C. Split.** B, plus a nightly serverless job copying the registered catalogue into Delta tables for analysts. Model files over 10 MB sit in a volume, checked against the release's digest (W2, D15). Reference lookups use the existing warehouse Import (W6). Rating tables stay in the release, so a rate change remains a commit that passes the gates. Lakebase Change Data Feed is the alternative, but Public Preview and unsupported with private-endpoint-only storage (D12).

### The brief's six questions, for C

1. **Build machine.** The store needs none: an App reaches Lakebase from inside the workspace (D14). Its drivers (`psycopg`, `databricks-sdk`) install at deploy on Databricks' serverless compute, from PyPI or the workspace's configured repository, under the account's network policy (A2, A3).
2. **Gates.** None is dropped; where each runs is the release-loop designer's. Three touch the store. Packaged-app test: the throwaway store above; outside Databricks a stock `postgres:16` service container still works (`_scaffold.py:1601-1609`). Staging check: "quotes open" (W4) proves the tables fit. Rollback: a revert holds, as a running release ignores a column it does not know (`docs/workbench-deployment/database/changes.md:26`).
3. **Clicks.** A rate: as today, with no store step. A field: add it in Schema, save, Export SQL, paste and Run in each environment's SQL Editor, then Commit, Push, merge. With the ambitious step, no SQL.
4. **IT once.** A Lakebase project per environment and one for tests; the group's role and each app's grants; the database attached to each app (`Can manage` on both, A13); production with scale to zero off; the registered catalogue, a Delta schema, a volume and the job; the compliance check (D10). Laptops reaching Lakebase need port 5432 or a second Private Link endpoint (D14).
5. **Haute builds**, on the store seam (W5): a Databricks token sign-in, since `connect_hook` already takes a credential per connection (`_providers.py:230-263`) and the docs show the same `do_connect` pattern (L2); location from `PG*` (`_quote_store/_environment.py:165-224`); `databricks-sdk` among the store's packages (APP:709-720); the analyst's `connections.toml` sign-in, `entra` being Azure-only (`_providers.py:63-69`); the test store without a service container (`_scaffold.py:1589-1610`); the copy job.
6. **Unverified.** That Lakebase enforces keys and runs DDL in a transaction (D11 found no sentence). Where the app gets the endpoint name the credential call needs: not among `PG*` (L2, D11). Which wake-up figure holds against the 10-second connect deadline (D13, W3). Whether the SQL Editor offers a group's role (L1 does not say). Whether a job's own Postgres connection counts as inside the workspace (D14 names Apps).

### Recommendation and first test

Option C. First, on a throwaway App with a Lakebase database attached: run the exported SQL in the SQL Editor as a group's role and check who owns the tables; then the app's service principal takes a database credential and opens Haute's store on them through psycopg. It passes if the group owns the tables, `open_engine` finds no misfits, two concurrent creates of one reference give one quote and one refusal, a repeated operation key raises `IntegrityError`, and a connection made after the first token expired signs in. Any failure kills B and C and leaves A.

### Looked up beyond the sheets

Each under `https://learn.microsoft.com/en-us/azure/databricks/oltp/projects/`:

- **L1** `sql-editor`: "Statements execute without a shared transaction. A partial script failure results in a partial commit."
- **L2** `authentication`: "credential = w.postgres.generate_database_credential(endpoint=endpoint)"
- **L3** `point-in-time-restore`: "To use the restored data, you must manually update your application connection configuration to point to the new branch."
- **L4** `register-uc`: "You can't register a branched database as a separate Unity Catalog catalog."
- **L5** `manage-roles-permissions`: "Has CREATEDB, CREATEROLE, and BYPASSRLS permissions." `manage-branches`: "Creates a branch from the latest state of your parent branch."
- **L6** `transfer-object-ownership`: "You can't do this directly with a standard `ALTER TABLE ... OWNER TO` command."

## Design: packaging, start and identity

Cites: `WB`, `APPS` and `DATA §n` are the three fact sheets; `APPS/x` is `https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/x`; **[U]** marks an unverified assumption.

### Facts fetched for this design (2026-12-20)

- `APPS/zero-downtime-deployments`: "New apps and apps created as horizontally scaled apps use zero-downtime deployments. You can't turn them off for these apps." "If the build or startup fails, Azure Databricks keeps serving the previous deployment". "waits up to 30 seconds for in-flight requests on the old deployment to finish". New apps "don't include the pre-installed Python libraries".
- `APPS/app-runtime`: "The health check runs each time the app is deployed or started."
- `https://databricks-sdk-py.readthedocs.io/en/latest/dbdataclasses/apps.html`, `resolved_commit`: "The resolved commit SHA that was actually used for the deployment."
- `https://learn.microsoft.com/en-us/azure/databricks/jobs/configure-job`: "By default, the maximum concurrent runs for all new jobs is 1."

### The host, the same in A and C (B differs where it says so)

**Bundle.** For `host = "databricks-app"`, `haute app build` writes, in place of the Docker context (WB §1):

- the release folder as today, artefacts over 10 MB left out and listed by digest;
- `requirements.txt`: the hashed scoring lock for CPython 3.11, which pip-based apps run (APPS §1, §2);
- the haute wheel with its digest: a requirements file cannot say `--no-deps`, and haute's requirements include stacks the lock omits (`deploy/_container.py:72-101`);
- `app.yaml`: the command, a `health_check` on `/health`, and the Dockerfile's variables (`_container.py:1118-1122`) as `env`;
- `start.py`, grown from `databricks_app/app.py:24-56`: it installs the checked wheel with no index, runs `_runtime_check` (`_container.py:1132`), fetches each artefact from the volume at `artifacts/<sha256>` by Files API (DATA §15), checks its digest (WB-07's plan), then serves.

**Start gate.** Whatever runs before the port opens is a gate the platform enforces: a failed start leaves the previous release serving. Costs: the 300-second ceiling, a repeat at every restart, and the volume as a restart dependency: unreachable, a restarted app stays down.

**Sign-in.** `principal()` (WB §2) reads `X-Forwarded-Email` when the release names this host and the `DATABRICKS_APP_*` variables are set (`hosted.py:78-103`). WB-25's variable has nothing to read: the proxy cannot be turned off (APPS §7). What must be proved is that it overwrites a forged header **[U]**. No header carries groups (APPS §8), so the edit role is: none (everyone with `CAN USE` edits); a second, read-only app over the same store (WB §1's `--reader`); or groups read with the forwarded user token **[U]**, which an admin can disable.

**One process.** Preflight refuses more than one instance (APPS §12). Two processes overlap at each deployment and the new one starts with no leases: today's restart behaviour, safe because the version check on save keeps writers apart (WB §1, §3). The 30-second drain can cut a 60-second pricing in flight.

**Sizing.** Medium is 2 vCPUs and 6 GB (APPS §12), against 0.5 CPU and 1 GB advised today (WB §1). The docs' line on data processing (APPS §1) is advice; no limit is documented. Nor is an idle stop, so each app bills continuously.

### Options: where the build runs and what starts a deployment

A build place needs four things: uv with a package index (WB §4), the commit, a write path to the volume, and a signed-in path to the app.

**A. By hand.** A person with uv and the Databricks CLI builds, syncs the bundle to a workspace folder, uploads models and deploys, as `databricks_app/scripts/deploy.sh` does: a proof that removes the registry and Docker, needs a terminal and drops every automatic gate.

**B. No builder: the app builds at start.** The app is Git-backed on the project repository and uses none of the bundle above: the platform installs the project's `uv.lock` (only where no `requirements.txt` exists, APPS §2), and models sit in the repository. `start.py` builds the release as `haute app serve` does (WB §1), prices the test quotes, then serves. Staging deploys on each push to `main`, production on each push to a protected `production` branch (APPS §4). Removes CI, the build machine and every CI identity. Costs: the whole project environment in the app; a build at every start. Open **[U]**: a repository file over 10 MB; where uv gets Python; the service hook into a restricted workspace (APPS "Not found" 3, 6).

**C. Generated host, every gate.** A serverless job in the workspace is the build place: it alone meets all four needs. It installs the project's `uv.lock` on Python 3.11 (the job's Python: **[U]**) and runs `haute app build`, so the lock's pins are the versions the gates ran on (`_container.py:290-303`). It tests, uploads models, commits the bundle to a `release` branch of the same repository and deploys that commit; `haute app rollout` and `haute app impact` run through a `DatabricksApp` host. `resolved_commit` stands in for the image digest, the deployment id for the revision, the app's active deployment for the Azure tags. A workspace folder is simpler, but can be edited, has no digest, and is refused where deployments must come from Git (APPS §4). A second job gives production staging's `resolved_commit`, refused if staging has moved, as today (WB §4). Removes the build machine, the registry, Docker and CI's sign-in to Azure. Costs: the most to build. Open **[U]**: a job deploying an app (APPS "Not found" 7); its service principal pushing to the git host; its reach to the app's address under restricted egress.

### 1. The build machine

A: the laptop. B and C: none inside the company's network. Databricks fetches the repository from the git host (on which compute: APPS "Not found" 5). Packages are downloaded by the job's uv resolve (uv itself a wheel from the index **[U]**) and by the platform's install, on Databricks serverless compute, from PyPI or the company's mirror, under the account's network policy (APPS §2, §3). Nothing comes from Docker Hub or operating-system package servers.

### 2. The gates

| Gate | B | C |
|---|---|---|
| Build validates, prices test quotes | at start | job |
| Packaged app, throwaway store | dropped | job, SQLite only |
| Staging checked signed in, put back | start gate | start gate, then `/api/app/release` by token; put back by redeploying the recorded commit |
| Impact | dropped | job, over `/api/app/` |
| Approval | the `production` pull request | run permission on the production job **[U]** |
| One at a time | platform refuses a second deployment (LEARN:44-47) | job concurrency 1 |
| Record | `resolved_commit` | active deployment: id and `resolved_commit`; `deployApp` audit row (APPS §14) |
| Rollback | revert on `main` | revert on `main` |

A drops every automatic gate. Lost in B and C: the signed-in check before traffic moves; no per-deployment address was found.

### 3. The analyst's clicks (C)

- **Rate:** edit, **Commit**, **Push**; pull request and merge; in the workspace, **Run now** on the staging job, which builds `main`'s head (no git-push trigger for jobs was found **[U]**; a hosted-agent pipeline calling `run-now` saves the click but meets APPS "Not found" 9); read its impact report; an approver presses **Run now** on the production job.
- **Form field:** the same, with **Export SQL** run on each environment first (WB §3).

### 4. IT, once

A Premium workspace; per environment an app (Medium, one instance), a volume it can read, `CAN USE` for underwriters. A release service principal with `CAN BUILD` on the apps (APPS §4), volume write and push to the `release` branch. From an account admin: the package index in the egress policy, or a workspace package repository (APPS §2, §3).

### 5. What Haute builds

- `APP_HOSTS`, the `[workbench.app.<env>]` keys, the CLI's Azure construction (WB §5).
- A bundle writer beside the image context in `build_release` (`_workbench_app.py:501-511`); `start.py`.
- Branches in `principal()` and `may_edit()` (WB §2).
- `ContainerAppHost` (WB §5) as a host protocol: `set_image` becomes `deploy(source)` answering a deployment id, `revision` becomes `deployment`, `deactivate` goes, `record` reads the active deployment (no tags were found on an app).
- The hosted check per host: its forged headers, and `/api/app/release` for `/health`, since token callers reach only `/api/` routes (APPS §8).
- The scaffold's job definition (WB §5).

### 6. Unverified

- What a token caller's headers carry.
- A new app's environment takes the wheel at start, and a restart needs no index: LEARNINGS predates apps without pre-installed libraries.
- Files API download speed; total source size (APPS "Not found" 2).
- "You can't install system-level packages" (APPS §1) against the ODBC libraries a `sqlserver` store needs (WB §1): for the store designer.
- Memory at the limit; how often the platform restarts an app.

### Recommendation

Build the host once (bundle, start gate, header sign-in), then C. Keep B as the fallback if IT refuses the job its rights.

**First test:** in a serverless job running as a service principal with only `CAN BUILD` on one new app: run today's `haute app build` on a sample project; upload a 200 MB file to a volume; deploy a stub whose start fetches it, then one that fails its start; and call a stub `/api/` route that echoes its headers, plain and with a forged `X-Forwarded-Email`. If the job cannot deploy, cannot reach the index, or reaches the app with no principal, C is dead.

## Design: security, identity and what IT must approve

Cites: **A§n** apps sheet, **W§n** workbench sheet, **D§n** data sheet, **S§n** `setting-up-on-azure.md`, **nf n** the apps sheet's "Not found" list, **L1 to L4** lookups (end).

**Assumed from the other designers.** Releases deploy from Git; gates run on Microsoft-hosted agents, signed in to Databricks as a federated service principal (A§11); quotes are stored inside Databricks.

### 1. Outbound access, before and after

| Today, from the build machine through the company's firewall (S§2 step 4) | After |
|---|---|
| Azure DevOps agent hosts | Gone with the machine |
| PyPI | Moved: Databricks' serverless compute installs at each deployment, under the account's network policy (A§2, A§3). Gates' installs run on Microsoft's agents |
| GitHub, for Python | Gone: the runtime has Python 3.11 (A§1). Another version: unknown (nf 3) |
| Docker Hub, Debian, Ubuntu, the Azure CLI installer | Gone: no image or system packages (A§1) |
| Microsoft's container registry | Gone from the company's network: the test's database container runs on Microsoft's agent |
| Azure sign-in and control | Gone for releases; browsers still use Entra |

| New | Governed by |
|---|---|
| Serverless compute to PyPI's two hosts, or one workspace package index, or nothing, with wheels on a volume (A§2) | The account's network policy, per workspace, account admins only (A§3, L4) |
| Databricks to the git host at each deployment (A§4), from an unknown address (nf 5) | The git host's IP rules or conditional-access exclusion (A§5) |
| Microsoft's agents to the workspace API and the apps' `/api/` routes | An ingress rule naming the service principal (A§11) |
| Browsers to `*.databricksapps.com` (A§9) | The company's proxy; the workspace's ingress rules |

### 2. The supply-chain question stays

**Better.** No machine inside the company's network holds both internet access and a route to the registry and apps. Nothing persists between releases, so the kept machine's takeover (S§6) has no equivalent.

**No better.** The same packages come from the same index. A lock is still compiled somewhere that reaches an index; today's resolves indirect packages at build (W§4), so it must become a committed, reviewed file. The install runs at every deployment, on compute holding the app's `DATABRICKS_CLIENT_SECRET` (A§8), so production no longer runs the image staging tested (W§4): only enforced hashes make the two equal, and pip hash checking is undocumented (A§2). The company's proxy no longer sees downloads; the policy page describes denial logs only (L4). "The FQDN filter allows access to all domains that share the same IP address" (L4): weak for an index behind a content network.

**Moved, not gone.** The release identity now runs on Microsoft's agent: internet access no company policy governs, deploy rights on production, and up to 100 production quotes received over the internet (W§4). Its limits: a fresh machine per job, a short-lived federated credential, `main` alone.

### 3. Who can read production quotes

| Who | Today | On Databricks |
|---|---|---|
| The app | Managed identity on SQL (W§3) | Its own service principal, never shared (A§8), sole holder of the store's grants |
| Underwriters | Through the app | Through the app with `CAN USE` (A§7); no data grants |
| The release identity | Sets the image; reads up to 100 final quotes through the app (W§4) | Same reads with `CAN USE` (A§8). To deploy, the docs give `CAN MANAGE` (A§4), which can rewrite the app's access list (L2); granting the lesser `CAN BUILD` to a principal is unverified |
| Whoever can deploy | Container Apps Contributor | `CAN BUILD` or `CAN MANAGE` (A§4): runs code as the app. A manager of its service principal: probably (unverified) |
| Analysts | Whoever runs the tables' SQL (W§3) | The same; with Delta, direct reads by explicit grant (D§9) |
| Administrators | Subscription owners, SQL administrators | Workspace, account and metastore administrators |

On-behalf-of-user access would let Unity Catalog decide per underwriter, but each then needs table grants (in Lakebase a role each, D§11), and its status is unclear (A§8). Keep the app's identity (W§2).

**Separation of duties.** Git-only deployment is not the control: `CAN BUILD` can still "edit, deploy" (A§4). The controls:

- the releasing principal creates production's app, since a creator gets `CAN BUILD` (A§4), and no person is given it or `CAN MANAGE`;
- that principal serves `main`'s runs alone (S§12 step 4), with a reviewer on `main`;
- only production's service principal holds the store's grants, and its catalogue or Lakebase project belongs to its workspace alone (D§9, D§14), so an app an analyst creates (any workspace user can, A§4) gets nothing.

Databricks' deploy-on-push is not used: its hook rests on one person's git credential (A§4) and runs no gates.

### 4. Three postures

| | 1. Public, allow-lists | 2. Public door, closed egress | 3. Fully private |
|---|---|---|---|
| Sketch | One existing workspace for all three apps. Ingress admits the company's addresses and the releasing principal. Egress allows PyPI's two hosts | Production in its own workspace (A§6) with section 3's controls. Ingress as posture 1. Packages from a workspace index or volume: no internet | Front-end Private Link, public access off, DNS forwarding for `databricksapps.com` (A§9), egress through the private network gateway (A§10) |
| Removes | Build machine, its subnet and firewall rows, registry, both sign-in registrations and their expiring secrets (S§11) | The same, and internet from production compute | The same on paper |
| Costs | PyPI reachable from compute holding production's identity; analysts are members where production runs | A second workspace; an index or wheel store someone owns | VNet-injected workspace, endpoints, billed gateway; probably a thinner runner inside the network, or a person clicking Deploy |
| Risks, open questions | Names and deployment history visible to every member (A§15); the default policy's starting mode (nf 4) | Egress control covers Apps "with limited support" (A§3) | Undocumented: hosted agents (nf 9), endpoints or gateway covering Apps (A§10). Sign-in "might fall back to workspace-level authentication" (L2) |

All three meet the 15 March 2027 rule on API calls (A§11).

### 5. The brief's questions

1. **Build machine.** None in postures 1 and 2; posture 3 probably brings one back.
2. **Gates.** Build, test quotes, packaged-app test: Microsoft's agent, no Databricks access. Staging: the releasing principal deploys `main`'s commit; a failed start keeps the previous deployment (A§6); putting back redeploys the previous commit. Hosted check: by token, which reaches only `/api/` routes (A§8), not `/health`; the forged-header refusal needs a Databricks form. Impact: unchanged, with `CAN USE` on both apps. Approval and one-at-a-time: the git host's environment checks (A§6). Record: the `deployApp` audit event (A§14), not Azure tags. Rollback: a revert on `main`.
3. **Clicks.** A rate: edit, Commit, Push, pull request, merge, read the impact report, the approver starts production: as today, with nothing held on production. A form field: the same, plus **Export SQL**, run by the pricing team or the tables' owners (W§3); whoever runs it can write production's quotes, so IT names them.
4. **IT sets up once.** Account admin: network policy, ingress rules, the releasing principal's federation policy. Workspace admin: the workspace, the Git-only setting, the index or volume, the app's Git credential, `CAN USE` for an Entra group, the store's grants and binding.
5. **Haute builds.** A `databricks-apps` host whose `principal()` reads `X-Forwarded-Email`, with WB-25's trust check (W§2, W§5). A second `ContainerAppHost` and `AppReader` taking Databricks tokens, the check under `/api/` (W§4, W§5). A source-folder release with a committed hashed lock (W§1, W§4). `edit_role` from group membership (L1), or dropped: no header carries groups (A§8). Federated sign-in in generated CI (W§5). A durable sink for incidents: app logs are not kept (A§14).

**Sign-in.** Underwriters must be account users (A§7). "New users are automatically provisioned in Azure Databricks upon first login" where automatic identity management is on, the default only for accounts created after 1 August 2025 (L1). So share the app with an Entra group (L1), never "Anyone in my organization can use" (L2). Unknown: opening an app with no workspace (A§7); per-user licences (nf 11); conditional access, found described only on a retired page (L3).

**Audit.** Who deployed: `deployApp` and `changeAppsAcl` in `system.access.audit` (A§14), with the pull request. Who changed a quote: `haute_activity.actor` (W§2), written by the app, so whoever can deploy could rewrite it, as today.

### 6. For IT

**New to approve:** production quotes on Databricks-managed serverless compute; releases, with up to 100 production quotes each, on Microsoft-hosted agents; underwriters as Databricks account users; Databricks holding a credential to the repository; an address on `databricksapps.com`, fixed for good and not the company's domain (A§9); Databricks administrators as a privileged group.

**Objections to expect:**

1. "The download moved to compute we cannot inspect, which holds production's identity."
2. "Whoever can deploy can read every quote, and any workspace user can create apps."
3. "We allow no public endpoints, and the documents do not confirm the private route covers Apps."

### 7. Recommendation and first test

Posture 2. It removes the machine and leaves production compute without internet; each part is a documented setting, none tested. Posture 3 is a requirement for IT to state, once its unknowns are closed.

**First test:** in a workspace whose egress allows no PyPI host, from a Microsoft-hosted agent: sign in as a federated service principal through an identity ingress rule, deploy an app from Git with its packages on a volume, and call its `/api/` route with a forged `X-Forwarded-Email`. A refused agent means a machine returns. A failed install or repository read leaves posture 1. A forged name reaching the app breaks the sign-in design.

### Unverified

Everything marked unknown, undocumented or unverified above, and:

1. Whether the proxy overwrites client-sent `X-Forwarded-*`: the headers page is silent.
2. Whether the 2027 rule covers app traffic.
3. Whether a restart reinstalls packages.
4. Whether `CAN BUILD` can change the configured repository; whether a creator's `CAN BUILD` can be taken away (A§15); how the Git credential is made and when it expires.
5. What the app sees when a service principal calls.

### Lookups (fetched 2026-12-20)

Under `https://learn.microsoft.com/en-us/azure/databricks/`:

- **L1** `admin/users-groups/automatic-identity-management`: the Sign-in quote; "Automatic identity management is enabled by default for accounts created after August 1, 2025."; "Groups are available when sharing or assigning permissions to account-level assets, such as Databricks Apps".
- **L2** `dev-tools/databricks-apps/permissions`: the Sign-in option; "`CAN MANAGE` - Can manage app settings and permissions"; "if PrivateLink is enabled, Azure Databricks might fall back to workspace-level authentication."
- **L3** `archive/azure-admin/conditional-access`: "This documentation has been retired and might not be updated."
- **L4** `security/network/serverless-network-security/manage-network-policies`: section 2's quote; "Denial logs are stored in the `system.access.outbound_network` table in Unity Catalog."
