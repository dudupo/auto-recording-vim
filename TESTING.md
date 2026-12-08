# Verification

The delivered source passed the following checks on a Linux test host. The intended user environment is Fedora under WSL; these checks were not run inside the user's WSL installation.

## Automated unit tests

```sh
python3 -m unittest discover -s tests -v
zsh -n vim-recording.zsh
```

All 17 unit tests passed. They cover project-root selection, marker inheritance, inactive and forced recording, nested launches, argument quoting, old and new recorder options, timing, terminal dimensions, duplicate imports, invalid inputs, input changes during a merge, and actual concurrent merges from separate processes.

## Interactive integration checks

Tools used: Vim 9.1 (huge build, patches through 1244), zsh 5.9, Python 3.12, and asciinema 2.4.0. A pseudo-terminal harness drove actual Vim and asciinema processes; these checks did not mock the recorder.

Verified:

- Source the zsh launcher and invoke its `vim` alias from a project subdirectory.
- Correctly find the root `.lvimrc` when the directory name includes spaces and an apostrophe.
- Record two actual editing sessions, producing completed originals and a cumulative history in the project root.
- Preserve terminal sizes across an 80-by-24 session, a 100-by-30 session, and a live resize to 110-by-32.
- Keep the selected project after Vim changes its working directory.
- Load all three plugin commands.
- Reject appending the still-active session.
- Append an existing recording whose filename contains spaces and an apostrophe.
- Skip an identical repeat import and already-merged project sessions.
- Preserve a nondecreasing combined timeline with additive duration.
- Play the resulting three-session history with actual asciinema 2.4.0 under a pseudo-terminal at 100 times speed. Playback exited with status 0 and contained both real editing sessions and the imported sample.

The 3.x recorder's option selection is covered by unit tests and the upstream option documentation. A real 3.x recording process was not included in this integration run.
