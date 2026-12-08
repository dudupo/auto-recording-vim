

# Human statement

Prior to the AI age, after or during the study of a new topic, I used to upload code to public repos for the sake of proving mastery. Nowadays, introducing a public repo means nothing; therefore, I wrote (asked ChatGPT to write) a Vim plugin that will record typing. All the code in this repo is the result of prompting ChatGPT.




# Vim project auto-recording


Record Vim sessions in the directory containing your recording-enabled `.lvimrc`, and append each completed session to that project's `vim-history.cast`.

This package is for **terminal Vim on Linux, including Fedora under WSL, with zsh**. It contains the Vim plugin, the zsh launcher, and both Python helpers. Keep the directory intact when installing it.

## What happens

1. You run `vim` from your project directory or one of its subdirectories.
2. The launcher finds the nearest explicit recording marker in an ancestor `.lvimrc`.
3. If recording is enabled, asciinema records that Vim process and its terminal subprocesses.
4. When Vim and asciinema exit, the completed recording is saved beside the enabling `.lvimrc` and appended to `vim-history.cast` there.

Each original session is retained. The combined file plays the sessions in sequence, without the hours or days between recording sessions. The Vim plugin also provides commands for appending existing recordings and merging completed sessions that have not yet been added.

## Requirements

- Vim 8 or newer, with Vimscript support and packages enabled.
- zsh.
- Python 3.9 or newer; the helpers use only the Python standard library.
- asciinema 2.x or 3.x.

On Fedora, install missing dependencies with:

```sh
sudo dnf install vim-enhanced asciinema python3 unzip
```

The completed package was tested with Vim 9.1, zsh 5.9, Python 3.12, and **asciinema 2.4.0**, including interactive recording and playback. The launcher checks the recorder's help before using newer options: it omits `--return` on older releases, and requests `asciicast-v2` output when `--output-format` is available. The 3.x option selection is covered by automated tests; a real 3.x recorder was not used for the integration test.

## Install

Download `vim-project-recording.zip`. In your WSL terminal, change to the directory containing the ZIP and run:

```sh
mkdir -p "$HOME/.vim/pack/local/start"
unzip vim-project-recording.zip -d "$HOME/.vim/pack/local/start"
```

The archive contains a top-level `vim-project-recording` directory. Its plugin will load automatically on your next normal Vim launch.

In `~/.zshrc`, replace the source line for the earlier recording wrapper, and its `alias vim=...` line if present, with this single line:

```zsh
source "$HOME/.vim/pack/local/start/vim-project-recording/vim-recording.zsh"
```

This new launcher defines its own `vim` alias. Then reload your shell configuration:

```zsh
source ~/.zshrc
```

Install the **whole directory**, not just the `.vim` file. The plugin calls `python/vim_recording.py`, which imports `python/cast_merge.py`.

## Enable recording for a project

Add this exact line to the project's existing `.lvimrc`, or create that file if necessary:

```vim
" vimrec: on
```

The leading double quote makes this a Vimscript comment. The launcher reads the marker itself, so an additional local-vimrc plugin is not required for recording. If you already use one to load project settings, it can continue to do so.

Run Vim from the project or any subdirectory:

```zsh
cd ~/projects/lattice-practice/src
vim lwe.py
```

For example, if the marker is in `~/projects/lattice-practice/.lvimrc`, the files are:

| File | Location and purpose |
| --- | --- |
| `vim-history.cast` | Beside `.lvimrc`; all appended sessions in one playable recording. |
| `vim-session-<UTC-time>-<unique-id>.cast` | Beside `.lvimrc`; one completed original session. |
| `vim-session-<UTC-time>-<unique-id>.cast.part` | Beside `.lvimrc`; the session currently being recorded. It is finalized after the recorder exits. |
| `.vim-history.lock` | Beside `.lvimrc`; coordinates concurrent updates to the combined file. |

To disable automatic recording in a project or subtree, put this marker in its `.lvimrc`:

```vim
" vimrec: off
```

The nearest ancestor `.lvimrc` containing an explicit `on` or `off` marker wins. An intervening `.lvimrc` without a recording marker does not hide a parent's marker. Use one marker per file.

## Vim commands

### Show the selected project and recordings

```vim
:ProjectRecordingInfo
```

This displays the project root, the combined recording path, and the active session if there is one. The selected root remains fixed during a recorded session, including after `:cd`.

### Append an existing recording

```vim
:ProjectRecordingAppend /absolute/path/to/older-session.cast
```

Relative paths are resolved from Vim's current working directory. Use normal Vim filename escaping for spaces, for example:

```vim
:ProjectRecordingAppend /home/you/old\ recordings/session.cast
```

The command accepts one recording at a time and appends it to the selected project's `vim-history.cast`. Repeating the command with an identical recording is a no-op, even if the file was copied or renamed. The source is preserved.

Existing recordings must use **asciicast v2**, the format produced by asciinema 2.x. New sessions from this launcher also use v2 when running a 3.x recorder. An existing v3 recording is rejected with a format explanation; it must be converted before importing.

### Append any completed project sessions not already included

```vim
:ProjectRecordingMerge
```

This scans `vim-session-*.cast` in the project root and adds only recordings whose exact contents have not already been included. Newly discovered files are processed in filename order. It can recover a completed session if its automatic merge failed.

The active `.cast.part` is deliberately not merged while its recorder is still writing. **Automatic appending happens after you quit Vim**; no manual command is needed for an ordinary session.

## Playback

After exiting Vim, run this from the project root:

```zsh
asciinema play vim-history.cast
```

Or provide the full path from another directory:

```zsh
asciinema play ~/projects/lattice-practice/vim-history.cast
```

These are asciinema terminal recordings (`.cast` files). Playback includes terminal output and timing; the package does not encode MP4 files.

## Recording scope

The project is selected from the **shell's working directory when you launch Vim**. The launcher records the full Vim session in that terminal, including any terminal subprocesses. Other terminal tabs are outside that recorder.

Opening an absolute project filename from an unrelated directory does not by itself enable recording. Change into the project first. Opening other buffers inside an already recorded Vim session does not pause or switch the recording.

You can explicitly force recording with:

```zsh
vimrec file.py
```

That uses the selected `.lvimrc` directory if one exists, otherwise the current directory. To launch the external Vim directly, bypassing the alias, use:

```zsh
command vim file.py
```

## Appending behavior

- Each recording is validated before appending. Its timestamps are offset onto the end of the existing history.
- A terminal reset and resize event separate independent sessions so their screen states do not bleed together.
- SHA256 values in the history header track which exact source contents have already been appended. This is deduplication bookkeeping, not an authenticity signature.
- Multiple Vim sessions can record at once. A file lock serializes their final merges, and automatic appends follow completion order.
- The merger writes a replacement file and atomically replaces the history after validation. If a merge fails, the completed original is retained.
- A process killed before finalization can leave a `.cast.part` file. It is retained and is not automatically imported.
- Appending rewrites the cumulative history, so very large histories take longer to update. Original recordings remain available independently.

## Files in the package

| File | Purpose |
| --- | --- |
| `vim-recording.zsh` | Shell functions and the `vim` alias. |
| `plugin/project_recording.vim` | The three Vim commands. |
| `python/vim_recording.py` | Project discovery, recorder launch, finalization, and command interface. |
| `python/cast_merge.py` | Validation, timestamp adjustment, deduplication, locking, and atomic history updates. |
| `tests/` | Standard-library unit tests for project selection, launcher compatibility, and the merger. |

Run the unit tests from the package directory with:

```sh
python3 -m unittest discover -s tests -v
```

## References

- [asciicast v2 format](https://docs.asciinema.org/manual/asciicast/v2/)
- [asciinema changelog](https://github.com/asciinema/asciinema/blob/develop/CHANGELOG.md)
- [Vim packages](https://vimhelp.org/repeat.txt.html#packages)
