# Recovering a Pipeline

A pipeline file can hold something the editor can't load as written:

- a setting an older version of Haute wrote;
- a hand edit: a key the node doesn't have, or a value of the wrong kind, such as text
  where a number belongs;
- a file changed outside the editor.

Haute then opens the pipeline in recovery mode rather than refusing it:

- A banner across the canvas says how many issues there are.
- **Review detected issues** lists each one with where it is.
- The pipeline is shown as it is, and you can't edit, save or run it until every issue is
  resolved.

## Nodes

A node Haute can't load is marked **unavailable**. Nodes downstream of it are marked
**blocked**; they need nothing doing, and load once the node above them does. Select an
unavailable node to see what's wrong with it and what you can do:

- **Recover settings** rebuilds the node from the settings it has. Try this first.
    - Its code and every valid setting stay.
    - A setting it lacks is filled in as a new node's would be.
    - A setting that no longer belongs is dropped.
    - A value Haute can't use takes a new node's value. In a list, such as a Banding
      node's factors, the entry it sits in is removed instead, and the other entries stay.
    - A summary lists each change.
- **Reset node** replaces the node's settings and code with a new node's. An Edge Join is
  never reset, because a new join has no keys: recover it instead.
- **Remove unavailable node** deletes the node and its connections. Its config file stays
  unless you also choose to delete it.

A node whose connections are wrong, such as an Explore with no input, offers only removal:
rebuilding its settings can't mend its connections.

## Submodels

A submodel with a broken node inside it is unavailable as a whole, and the canvas doesn't
open it. Select it: its panel lists **Unavailable nodes in this submodel**, each with its
problem and the same **Recover settings**, **Reset node** and **Remove node** actions. Once
they're fixed, the submodel opens again.

Each submodel node on the canvas is either the owner of its definition or an instance that
names the owner ([Reusing a node](nodes/instances.md)). A submodel node is unavailable
itself, with nothing inside it broken, when that rule is broken:

- an instance names an owner that is missing;
- an instance names itself, another instance, or the owner of a different definition;
- a definition has no owner, or has two. Each of its nodes is then unavailable.

Such a node offers removal only.

A submodel whose file is missing or can't be read also offers removal only: restore the
file, or remove the submodel.

## Connections

A broken connection (a `connect()` line in the pipeline file) has a **Remove connection**
button beside it in the issues list. A connection is broken when it:

- goes to a node that doesn't exist;
- repeats another connection;
- is written with something other than plain names;
- comes from a Quote Input and names none of its tables.

Removing it deletes that one line. The nodes it joined stay, and you can connect them again
on the canvas once the pipeline loads.

## Problems you fix in the file

Some problems have nothing in the editor to rebuild. You fix them in the pipeline's file
itself (`rating/main.py` in a new project), opened in a code editor such as VS Code:

- Python with a syntax error. The editor shows the file and where the error is.
- A pipeline name, description or global constants path that isn't a plain string.
- A statement outside the pipeline's declarations, such as `rate = 1.5` at the bottom of the
  file, which a save would drop.
- A comment a save would drop, such as one between two node functions, on a `connect()` line
  or after a node's `return df`. Move it above the `pipeline = haute.Pipeline(...)` line, or
  into the node's code above its `return df`.
- Two nodes with the same function name.
- A submodel registered in a form Haute no longer reads, such as one using `definition_id=` or
  naming its file instead of importing its module (`pipeline.submodel("modules/x.py", "x")`
  rather than `from modules import x` and `pipeline.submodel(x.submodel, "x")`). Correct the
  registration in the file, as the message shows, or remove it in the editor.
- A chained `connect()` holding a broken connection. Write one `connect()` per line, then
  remove the broken one.

## A save that stopped part-way

A save writes the pipeline file, each node's settings file and the layout file one after
another. If the server stops in the middle of a save, those files can hold a mix of that
save and the one before it. The next time the pipeline opens, a notice above the canvas
names the files the save was writing. Nothing is locked: check those nodes, then save, and
the save writes all of the files again and the notice goes. Haute removes the half-written
copies a stopped save leaves, so a Commit never records them.

Sometimes a save's answer never reaches the editor, because the connection dropped or a
proxy in front of a hosted editor answered in Haute's place. That save may still have been
written. The editor keeps it, and your next **Save** sends it again before anything else.
If it was written the first time, the server answers with what it did. Anything you
changed since is then saved on top.

A save can't remove a settings file that another program has open. A warning after the
save names the file, and the next save removes it.
