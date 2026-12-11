#!/bin/sh
# One-time setup: sh Tools/install_hooks.sh
# Installs a pre-commit hook that runs Tools/check_fab.py on staged files.
# It goes in the repo's shared hooks dir (every worktree uses it) and does not
# set core.hooksPath, so the Git LFS hooks keep running.
set -e
hooks="$(git rev-parse --git-common-dir)/hooks"
hook="$hooks/pre-commit"
marker="# wilderness-check-fab"
if [ -e "$hook" ] && ! grep -q "$marker" "$hook"; then
  echo "install_hooks: $hook already exists and is not ours; add 'python3 Tools/check_fab.py --staged' to it by hand." >&2
  exit 1
fi
cat > "$hook" <<'HOOK'
#!/bin/sh
# wilderness-check-fab
root="$(git rev-parse --show-toplevel)"
[ -f "$root/Tools/check_fab.py" ] || exit 0
exec python3 "$root/Tools/check_fab.py" --staged
HOOK
chmod +x "$hook"
echo "install_hooks: installed $hook"
