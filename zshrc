# Enable Powerlevel10k instant prompt. Should stay close to the top of ~/.zshrc.
if [[ -r "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh" ]]; then
  source "${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-${(%):-%n}.zsh"
fi

# local bins 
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

# Tool init snippets (cached, regenerated when the binary is newer)
_zsh_cache="${XDG_CACHE_HOME:-$HOME/.cache}/zsh"

if (( $+commands[mise] )); then
  _f="$_zsh_cache/mise.zsh"
  if [[ ! -f "$_f" || $commands[mise] -nt "$_f" ]]; then
    mkdir -p "$_zsh_cache" && mise activate zsh >| "$_f"
  fi
  source "$_f"
fi

if (( $+commands[fzf] )); then
  _f="$_zsh_cache/fzf.zsh"
  if [[ ! -f "$_f" || $commands[fzf] -nt "$_f" ]]; then
    mkdir -p "$_zsh_cache" && fzf --zsh >| "$_f"
  fi
  source "$_f"
fi
unset _zsh_cache _f
