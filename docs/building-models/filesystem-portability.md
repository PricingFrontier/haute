# Filesystem Portability

A Haute pipeline finds each data file by the path you gave it: a **Data Input** `path`, a **Load File** `path`, a Quote Input file. If the pipeline and its data stay on one machine, this just works, and you can skip this page.

Read it if a pipeline (or its data folder) **moves between machines or operating systems**, for example:

- a project folder shared between a Windows laptop and a Linux server;
- work inside WSL (Linux running inside Windows);
- files on a network mount;
- a Databricks or CI environment picking up a pipeline authored on a Mac.

Different filesystems disagree about when two spellings of a filename are "the same file", and those disagreements produce bugs that appear only after the move.

---

## Practical rules

- Spell each path **exactly** as the file is named on disk, upper and lower case included, even where your operating system accepts a difference. The next platform may not.
- Name data files in lowercase, with underscores and plain ASCII letters. That avoids every trap on this page.
- If you see the case-ambiguity warning in the server log ([How Haute protects you](#how-haute-protects-you)), fix it before you share the project.

---

## What Haute does, and deliberately doesn't do

Haute passes your path to the operating system **exactly as you spelled it**.

- It tidies the path's *shape*: backslashes become forward slashes, and a relative path is resolved from the project root, or from the pipeline folder when the file exists only there.
- It never rewrites the *names*. It does not treat upper and lower case as the same, does not convert accented characters to one Unicode form, and does not swap your spelling for the one on disk.

So **the filesystem, not Haute, decides which file a path opens, or whether it opens any**, and different filesystems decide differently. This is deliberate. If Haute silently "fixed" a spelling, a pipeline could open different files on different platforms and nothing would tell you.

On every platform, Haute refuses a path that resolves outside the project, and one that names a Windows reserved device (`CON`, `NUL`, `COM1` and the like).

---

## Which matching rule applies?

The common cases first. If you're in the first two rows of this table and your files stay on one machine or in OneDrive/SharePoint, your operating system's rule is all you need, and nothing below affects you:

| Where the lookup happens | Case (`Foo.csv` vs `foo.csv`) | Accents (`café` in its two Unicode spellings) |
|---|---|---|
| Windows on NTFS | Same file | **Different files** |
| macOS on APFS/HFS+ | Same file | Same file |
| Linux on ext4/xfs | **Different files** | **Different files** |

The catch: **the rule follows the software that performs the lookup, not the operating system you sit at.** A Windows machine is not always case-insensitive.

In this table, "exact bytes" means the Linux rule from the table above: a name matches only when case and accent form are both the same.

| Setup | Effective rule |
|---|---|
| Haute running **inside WSL2** on a Windows machine, data on the Linux filesystem | Exact bytes: it's a Linux process on ext4 |
| Windows app reading WSL files via `\\wsl.localhost\...` | Exact bytes: the Linux side performs the lookup |
| Windows with a **third-party ext4 driver** | Driver-defined: usually it ignores case as Windows does, over names stored exactly as written. If two files whose names differ only by case exist on the disk, *which one you get is undefined* |
| Network mounts (SMB/NFS shares) | The **server's** filesystem and protocol settings decide, not your client OS |
| NTFS folders with per-directory case-sensitivity enabled | Exact bytes for that folder only |

!!! warning "Accents are the quiet one"
    Only macOS treats the two Unicode spellings of an accented character (`é` typed directly, the form called NFC, vs `e` + combining accent, the form called NFD) as the same name. A filename created on a Mac can carry the decomposed form invisibly: it looks identical on screen, opens fine on the Mac, and misses on both Windows **and** Linux. If files are shared across platforms, prefer plain ASCII names.

---

## The three traps

1. **Case-twins created on Linux.** On Linux, `Rates.csv` and `rates.csv` can be two files in one folder. Move that folder to Windows or macOS and both names mean the same file, so the path is now ambiguous. On unusual setups (third-party drivers), which file you get is undefined.
2. **Spelling drift.** The config says `rates.csv`, the disk says `Rates.csv`. Windows and macOS open the file anyway, so the mismatch does not show there. On Linux the path fails.
3. **Invisible accent forms.** A filename created on a Mac can hold an accented character in its decomposed form. It looks identical on screen and is not found on Windows or Linux (see the warning above).

---

## How Haute protects you

- **Checks when you save.** Haute rejects a node or table name that differs from another only by upper or lower case, and Windows-reserved names like `CON` or `LPT1`. It does this on *every* platform, so a pipeline authored on Linux stays loadable on Windows and the other way round. A save also refuses a path in a node's settings that another system would not read the same way, and says what to write instead: an absolute path, one that starts with a Windows drive letter, and one that matches a name on disk only when upper and lower case are ignored.
- **A warning when a file is read.** When Haute reads a data file and finds names on disk that match its path except for upper or lower case (trap 1 or 2 about to happen), it writes a warning to the server log (the terminal where `haute serve` is running), naming them. Fix the spelling before you share the project.
- **No silent fixing.** By design: an error you can see beats a file you didn't mean to open.

**See also:** [Data Input](nodes/data-input.md), [Load File](nodes/external-file.md).
