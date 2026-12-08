#!/bin/sh
# Install Vision, or update an install made with this script:
#
#   curl -fsSL https://raw.githubusercontent.com/vision-sAi/vision/stable/install.sh | sh
#
# It fetches Vision into ~/.local/share/vision/app, makes its own Python environment there (with uv, which
# it installs first if you don't have it), and links the `vision` command into ~/.local/bin, adding that to
# your shell's PATH if it isn't there. Nothing is installed system-wide and nothing needs sudo. This is the
# text chat, a few MB; `vision` asks about your providers and the voice the first time it runs.
#
#   VISION_HOME     where to put it (default ~/.local/share/vision/app)
#   VISION_BRANCH   the branch to install: stable (the default, the newest release) or master (every
#                   merged change, as it lands). Naming one moves an existing install onto it; without
#                   it an existing install stays on the branch it has
#   VISION_TARBALL  a .tar.gz of the source to install instead of fetching from GitHub (a URL; file:// works)
#   VISION_NO_MODIFY_PATH=1  don't touch your shell profile
set -eu

repo="${VISION_REPO:-https://github.com/vision-sAi/vision}"
want="${VISION_BRANCH:-}"
branch="${want:-stable}"
dest="${VISION_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/vision/app}"
bin="$HOME/.local/bin"

say() { printf '%s\n' "$*"; }
step() { printf '\033[1;36m◆\033[0m %s\n' "$*"; }
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; }
die() { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

case "$(uname -s)" in
    Linux | Darwin) ;;
    *) die "This installer is for Linux and macOS. On Windows, use install.ps1 (see the README)." ;;
esac
have curl || die "curl is needed to download Vision."
have tar || die "tar is needed to unpack Vision."
have bash || die "bash is needed to run Vision's setup."

step "Installing Vision"

# uv: Vision's Python and packages come through it, so no system Python is needed
orig_path="$PATH"
PATH="$bin:$HOME/.cargo/bin:$PATH"
if ! have uv; then
    say "  Getting uv (the Python package manager Vision uses)…"
    curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1 || die "Couldn't install uv. See https://docs.astral.sh/uv/ and run this again."
    have uv || die "uv installed, but it isn't in $bin. Open a new terminal and run this again."
fi
ok "uv $(uv --version 2>/dev/null | awk '{print $2}')"

# the code: a git checkout when git is here (so an update is a pull), a tarball otherwise
mkdir -p "$dest"
if [ -z "${VISION_TARBALL:-}" ] && have git && [ -d "$dest/.git" ]; then
    here="$(git -C "$dest" symbolic-ref --quiet --short HEAD || true)"
    if [ -n "$want" ] && [ "$here" != "$want" ]; then
        # another branch than the one installed was asked for. The checkout fetches one branch only (the
        # clone below), so it is told about the new one first. Its history comes whole, once: with two
        # branches' tips each cut off from their past, git can't tell that one leads to the other, and
        # the next update on the new branch is refused as diverged.
        deep=""
        [ "$(git -C "$dest" rev-parse --is-shallow-repository 2>/dev/null)" = true ] && deep="--unshallow"
        git -C "$dest" remote set-branches origin "$want" \
            && git -C "$dest" fetch --quiet $deep origin "$want" \
            && git -C "$dest" checkout --quiet -B "$want" "origin/$want" \
            || die "Couldn't move $dest to $want (no such branch, or local changes?). Fix it there, or remove it and run this again."
        ok "Now following $want"
    else
        git -C "$dest" pull --quiet --ff-only || die "Couldn't update $dest (local changes?). Fix it there, or remove it and run this again."
    fi
elif [ -z "${VISION_TARBALL:-}" ] && have git && [ -z "$(ls -A "$dest")" ]; then
    git clone --quiet --depth 1 --branch "$branch" "$repo" "$dest" || die "Couldn't download Vision from $repo."
else
    tmp="$(mktemp)"
    curl -fsSL "${VISION_TARBALL:-$repo/archive/refs/heads/$branch.tar.gz}" -o "$tmp" || { rm -f "$tmp"; die "Couldn't download Vision from $repo."; }
    tar -xzf "$tmp" -C "$dest" --strip-components=1 || { rm -f "$tmp"; die "Couldn't unpack Vision into $dest."; }
    rm -f "$tmp"
fi
ok "Vision is in $dest"

# its environment and the `vision` command
say "  Setting up its Python environment…"
log="$(mktemp)"
if ! VISION_USER_PATH="$orig_path" bash "$dest/scripts/setup.sh" --link --yes --no-doctor >"$log" 2>&1; then
    cat "$log" >&2
    rm -f "$log"
    die "Setup failed. The lines above say why; run this again once it's fixed."
fi
path_note="$(grep 'local/bin.*PATH' "$log" | tail -1 | sed 's/^vision setup: //')"
rm -f "$log"
ok "vision command in $bin"

say ""
printf '\033[1mDone.\033[0m Start it with:  \033[1;36mvision\033[0m\n'
# setup.sh's word on the PATH: added to a profile (open a new terminal), or left for you to add
[ -n "$path_note" ] && say "$path_note"
exit 0
