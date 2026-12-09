# kimi-code
export PATH="$HOME/.kimi-code/bin:$HOME/.local/bin:$HOME/.local/scripts:$PATH"

zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}' 'r:|[._-]=* r:|=*' 'l:|=* r:|=*'
zstyle ':completion:*' menu select

# noctalia completions (cached, regenerated when the binary is newer)
_noc_comp_dir="${XDG_CACHE_HOME:-$HOME/.cache}/zsh/completions"
if (( $+commands[noctalia] )); then
  if [[ ! -f "$_noc_comp_dir/_noctalia" || $commands[noctalia] -nt "$_noc_comp_dir/_noctalia" ]]; then
    mkdir -p "$_noc_comp_dir" && noctalia completions zsh >| "$_noc_comp_dir/_noctalia"
  fi
fi
fpath=("$_noc_comp_dir" $fpath)
unset _noc_comp_dir

source $HOME/.antidote/antidote.zsh

antidote load

# To customize prompt, run `p10k configure` or edit ~/.p10k.zsh.
[[ ! -f ~/.p10k.zsh ]] || source ~/.p10k.zsh

# mise
(( $+commands[mise] )) && eval "$(mise activate zsh)"
(( $+commands[fzf] )) && eval "$(fzf --zsh)"
