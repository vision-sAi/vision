#!/bin/sh
# Install Vision, or update an install made with this script:
#
#   curl -fsSL https://raw.githubusercontent.com/vision-sAi/vision/master/install.sh | sh
#
# It fetches Vision into ~/.local/share/vision/app, makes its own Python environment there (with uv, which
# it installs first if you don't have it), and links the `vision` command into ~/.local/bin, adding that to
# your shell's PATH if it isn't there. Nothing is installed system-wide and nothing needs sudo. This is the
# text chat, a few MB; `vision` asks about your providers and the voice the first time it runs.
#
#   VISION_HOME     where to put it (default ~/.local/share/vision/app)
#   VISION_BRANCH   the branch to install (default master)
#   VISION_TARBALL  a .tar.gz of the source to install instead of fetching from GitHub (a URL; file:// works)
#   VISION_NO_MODIFY_PATH=1  don't touch your shell profile
set -eu

repo="${VISION_REPO:-https://github.com/vision-sAi/vision}"
branch="${VISION_BRANCH:-master}"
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
    # an install from when the clone below was one commit deep: the rest of its history, once, so
    # Vision can count its commits for its version (a few MB; failing changes nothing but the number)
    [ "$(git -C "$dest" rev-parse --is-shallow-repository 2>/dev/null)" = true ] && { git -C "$dest" fetch --quiet --unshallow || true; }
    git -C "$dest" pull --quiet --ff-only || die "Couldn't update $dest (local changes?). Fix it there, or remove it and run this again."
elif [ -z "${VISION_TARBALL:-}" ] && have git && [ -z "$(ls -A "$dest")" ]; then
    git clone --quiet --single-branch --branch "$branch" "$repo" "$dest" || die "Couldn't download Vision from $repo."
else
    if [ -z "${VISION_TARBALL:-}" ] && have git && [ ! -e "$dest/.git" ]; then
        # installed before git was here: make it the checkout it would have been, or it can never count its
        # version or see an update. The history is fetched beside it and moved in last, so trouble on the
        # way leaves no half-made .git behind, and the tarball below still updates it
        history="$dest.git-$$"
        if git clone --quiet --single-branch --branch "$branch" --no-checkout "$repo" "$history" &&
            git --git-dir="$history/.git" --work-tree="$dest" reset --quiet --hard; then
            mv "$history/.git" "$dest/.git"
        fi
        rm -rf "$history"
    fi
    if [ -n "${VISION_TARBALL:-}" ] || [ ! -d "$dest/.git" ]; then
        tmp="$(mktemp)"
        curl -fsSL "${VISION_TARBALL:-$repo/archive/refs/heads/$branch.tar.gz}" -o "$tmp" || { rm -f "$tmp"; die "Couldn't download Vision from $repo."; }
        tar -xzf "$tmp" -C "$dest" --strip-components=1 || { rm -f "$tmp"; die "Couldn't unpack Vision into $dest."; }
        rm -f "$tmp"
    fi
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
