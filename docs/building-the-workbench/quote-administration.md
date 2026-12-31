# Quote Administration

Every quote, MTA and cancellation is at a stage, and its stage decides what can be done to it. This page shows the stages, what moves a quote from one to the next, and which action to use. [The Underwriter App](underwriter-app.md) covers each action in full.

Underwriters find the actions on a quote's row on its [policy's page](underwriter-app.md#the-policys-page), most of them under **Actions**. One the quote can't take is greyed out, and says why when you point at it.

---

## What a reference holds

A reference holds one policy: its quotes, its MTAs and cancellations, and any renewals that keep the reference. Each is one of three transaction types, with stages of its own:

| Transaction type | What it is | Its stages |
|---|---|---|
| **Quote** | An option offered to the insured. A reference can have several, and one of them can be bound | **Draft**, **Final**, then **Bound**, **Declined** or **Not taken up** |
| **MTA** | A change to the bound policy from a day | **Quote**, then **Actioned** |
| **Cancellation** | The end of the bound policy on a day | **Quote**, then **Actioned** |

A renewal is a quote for the policy's next term, with options, MTAs and cancellations of its own.

## From quote to policy

Each box is a stage, and lists what can be done to a quote there. The arrows are the actions that move it on. A box outlined in green is the policy.

```mermaid
flowchart LR
    accTitle: The stages of a quote
    draft["<b>Draft</b><br>Save<br>Create alternative<br>Renew<br>Archive<br>Duplicate as new quote"]
    final["<b>Final</b><br>Amend<br>Reopen, to Draft<br>Create alternative<br>Renew<br>Archive<br>Duplicate as new quote"]
    bound["<b>Bound</b><br>Amend for 30 days by default<br>The project can change this<br>MTA<br>Cancel policy<br>Renew<br>Undo bind, to Final<br>Duplicate as new quote"]
    closed["<b>Declined</b> or <b>Not taken up</b><br>Reopen, to Draft<br>Create alternative<br>Renew<br>Archive<br>Duplicate as new quote"]
    draft -->|Mark final| final
    final -->|Bind| bound
    draft -->|Mark declined| closed
    final -->|Mark declined,<br>Mark not taken up| closed
    classDef stands stroke:#22c55e,stroke-width:2px
    class bound stands
```

- **Each option has its own stage.** You can have one at **Final** and another still at **Draft**.
- **One option of a term is bound at a time.** While it is, no other can be bound or renewed, and no alternative can be made.

## Changing a policy

An MTA or a cancellation is made from the policy as it now stands: the bound quote or, once that has been changed, its latest actioned MTA. On the policy's page, that row has a blue border.

```mermaid
flowchart LR
    accTitle: The stages of an MTA and of a cancellation
    policy["<b>The bound policy</b><br>The bound quote, or its<br>latest actioned MTA"]
    mta["<b>MTA, at Quote</b><br>Save<br>Create alternative<br>Archive<br>Duplicate as new quote"]
    cancellation["<b>Cancellation, at Quote</b><br>Save<br>Archive"]
    changed["<b>MTA, Actioned</b><br>MTA<br>Cancel policy<br>Renew<br>Undo action, to Quote<br>Duplicate as new quote"]
    cancelled["<b>Cancellation, Actioned</b><br>Renew<br>Undo action, to Quote"]
    policy -->|MTA| mta
    policy -->|Cancel policy| cancellation
    mta -->|Action| changed
    cancellation -->|Action| cancelled
    classDef stands stroke:#22c55e,stroke-width:2px
    class policy,changed,cancelled stands
```

- **At Quote, nothing has changed yet.** The policy changes when the insured agrees and you press **Action**.
- **Several can be at Quote at once,** such as two versions of an MTA for the insured to choose from. Once one is actioned, or the bound quote is amended, the others are out of date and open read only. Make the change again from the policy as it now stands, or archive it.
- **An MTA can be dated before one already actioned.** [MTAs made out of order](mtas-and-cancellations.md#mtas-made-out-of-order) says what it then charges.
- **Once a cancellation is actioned,** the policy takes no other change unless you undo it. It can still be renewed.

[What Haute works out](mtas-and-cancellations.md#what-haute-works-out) says what a quote, an MTA and a cancellation each charge.

## Which action to use

Start from the row that has to change:

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 24, "rankSpacing": 36}}}%%
flowchart TD
    accTitle: Which action changes a quote or a policy
    stage{What stage<br>is it at?}
    stage -->|Draft or Quote| save[Edit and Save]
    stage -->|Declined or<br>Not taken up| reopen[Reopen]
    stage -->|Final| both{Offer both<br>versions?}
    stage -->|Bound, or an<br>MTA Actioned| mistake{Bound or actioned<br>by mistake?}
    stage -->|Cancellation<br>Actioned| ended[Undo action<br>or Renew]
    both -->|Yes| alternative[Create alternative]
    both -->|No| stays{Does it<br>stay final?}
    stays -->|Yes| amend[Amend]
    stays -->|No| draft[Reopen]
    mistake -->|Yes| undo[Undo bind or<br>Undo action]
    mistake -->|No| ends{Is cover<br>ending early?}
    ends -->|Yes| cancel[Cancel policy]
    ends -->|No| from{When does the<br>change start?}
    from -->|Next term| renew[Renew]
    from -->|A later day| mta[MTA]
    from -->|At inception| days{Within the amendment<br>period, and<br>no MTA actioned?}
    days -->|No| mta
    days -->|Yes| correct[Amend]
    classDef action stroke:#ec4899,stroke-width:2px
    class save,reopen,alternative,amend,draft,undo,cancel,renew,mta,correct,ended action
```

- **Amend or Reopen:** **Amend** changes a final quote in one go and leaves it **Final**. **Reopen** takes it back to **Draft**, to be worked on and marked final again.
- **Amend or MTA:** **Amend** puts a bound quote right from its inception, as if it had been bound that way. An MTA changes the policy from a day. The amendment period defaults to 30 days from binding. Your project can [change the period](schema.md#how-long-a-bound-quote-can-be-amended) or set it to zero to turn off amendments after binding.

[Putting a mistake right](underwriter-app.md#putting-a-mistake-right) covers a wrong name, a wrong reference and the like.

## What can be done at each stage

An empty box means it can't be done at that stage, and **An MTA** that an MTA can take it but a cancellation can't.

| Action | Draft | Final | Bound | Declined | Not taken up | Quote | Actioned |
|---|---|---|---|---|---|---|---|
| **Save** | Yes | | | | | Yes | |
| **Mark final** | Yes | | | | | | |
| **Bind** | | Yes | | | | | |
| **Mark not taken up** | | Yes | | | | | |
| **Mark declined** | Yes | Yes | | | | | |
| **Reopen** | | Yes | | Yes | Yes | | |
| **Action** | | | | | | Yes | |
| **Amend** | | Yes | [30 days after binding by default](schema.md#how-long-a-bound-quote-can-be-amended), configurable by project | | | | |
| **MTA** | | | Yes | | | | An MTA |
| **Cancel policy** | | | Yes | | | | An MTA |
| **Renew** | Yes | Yes | Yes | Yes | Yes | | Yes |
| **Duplicate as new quote** | Yes | Yes | Yes | Yes | Yes | An MTA | An MTA |
| **Create alternative** | Yes | Yes | | Yes | Yes | An MTA | |
| **Undo bind** | | | Yes | | | | |
| **Undo action** | | | | | | | Yes |
| **Archive** | Yes | Yes | | Yes | Yes | Yes | |
| Run an Export | | Yes | Yes | | Yes | Yes | Yes |
| Read, assign, write its note | Yes | Yes | Yes | Yes | Yes | Yes | Yes |

Once a policy has been changed, **MTA**, **Cancel policy**, **Renew** and **Undo action** work only on the row it now stands at. The bound quote can't be amended then, or its bind undone.

## What each action needs

At the right stage, an action can still be refused until it has what it needs:

| Action | What it needs | What follows |
|---|---|---|
| **Mark final** | A price from the release the app is running, and a pass on every check in **Validation** | It can be bound. It takes no save until it is reopened |
| **Bind** | An inception date and an expiry date, in that order, and no other option of the term bound. A renewal that keeps the reference also needs the term before it bound, and ended by the new inception date | It is the policy, as it was sold |
| **Action** | A pass on every check in **Validation**, and that it isn't out of date. An MTA also needs a price from the release the app is running | The policy now stands at it. Every other MTA and cancellation at **Quote** is out of date |
| **Amend** | On a final quote, that it still passes every check. On a bound quote, that the project’s amendment period is still open and it has no actioned MTA or cancellation | It stays at its stage. Once a bound quote is amended, every MTA and cancellation at **Quote** is out of date |
| **MTA**, **Cancel policy** | A policy that isn't cancelled, and an effective date it covers | A new option at **Quote** |
| **Duplicate as new quote** | Choose the source option and enter a new reference | A separate draft copied from the saved inputs. The original stays as it was |
| **Create alternative** | On a quote, that no option of the term is bound. On an MTA, that it isn't out of date | A new option at **Draft**, or an MTA at **Quote** |
| **Renew** | That no other option of the term is bound and, to keep the same reference, none of the next term | A new quote at **Draft**, in the next term or under a new reference |
| **Undo bind**, **Undo action** | That nothing made from it is in use. Archive any MTA, cancellation or renewal of it first, after undoing one that is bound or actioned | It goes back to **Final** or **Quote** |
| **Archive** | On the Quotes page, which archives everything under a reference, that something there is at **Draft** and nothing is final or bound | It leaves the policy's page for its archive. Once everything under a reference is archived, a new quote can use the reference |
| **Restore**, in the archive | That no new quote has used the reference. An MTA or a cancellation also needs the version it changes to be bound or actioned still, and a renewal of an MTA or a cancellation needs that change to be actioned still | It comes back at the stage it had |
| Run an Export | On an MTA or a cancellation at **Quote**, that it could be actioned | **History** says who ran it |

**Mark declined** and **Mark not taken up** let you add a reason or leave it blank. **Reopen** and the two **Undo** actions require a reason. **Amend** asks for one when it moves the premium or the fee, or leaves a bound quote failing a check. **History** keeps them all.

## The status of a policy

The Quotes page lists each reference once, under one status:

| Status | When |
|---|---|
| **Draft**, **Final**, **Declined**, **Not taken up** | Nothing is bound. It is the stage of the option saved last, passing over any declined or not taken up while another is open |
| **Bound** | A quote is bound, whatever MTAs it has had. It stays **Bound** after its expiry date |
| **Cancelled** | A cancellation is actioned, even if the day it takes effect is still to come |
| **Archived** | Everything under the reference is archived |

Once a renewal is bound under the same reference, the status is that of the newest bound term that has begun.
