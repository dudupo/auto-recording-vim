# Source this file from ~/.zshrc after installing the whole plugin directory.
# The filename is resolved now, while this file is being sourced.
typeset -g VIMREC_HELPER="${${(%):-%N}:A:h}/python/vim_recording.py"

# Automatic project selection via the .lvimrc marker.
vimproject() {
    emulate -L zsh
    command python3 "$VIMREC_HELPER" record -- "$@"
}

# Explicit recording, even if the project marker is absent or off.
vimrec() {
    emulate -L zsh
    command python3 "$VIMREC_HELPER" record --force -- "$@"
}

alias vim=vimproject
