"""Writes that only look like text, and shapes the PR gate cannot decide, stay refused.

Each row reaches the forge, or might, while reading like a mention of a push, a
commit message or a read-only lookup. They are the cases a looser reading of
quotes, heredocs or `$(...)` would let through. Nothing here is executed.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from _local_package import load_local_package

load_local_package()

from omh.plugin_bundle.omh import pr_delivery_gate as gate  # noqa: E402

PREFIX = "omh/bot/"
PUSH = "git push origin HEAD:main"
MESSAGE = "Explain the release step\n\nRun git push only after review (see the guide).\nDon't merge by hand."
COMMIT = f"git commit -m \"$(cat <<'EOF'\n{MESSAGE}\nEOF\n)\""

REFUSED = (
    # A real write beside an allowed shape.
    f"git show $(git rev-parse HEAD) && {PUSH}",
    f"echo 'about to git push'; {PUSH}",
    f"echo 'about to git push' && {PUSH} --force",
    f"cat <<'EOF'\nnever git push\nEOF\n{PUSH}",
    f"git commit -F - <<'EOF'\n{MESSAGE}\nEOF\n{PUSH}",
    "git commit -F - <<'EOF'\nx\nEOF\ngh pr merge 42 --squash",
    f"{COMMIT} && {PUSH}",
    f"git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\" && {PUSH}",
    f"git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\"\n{PUSH}",
    # A push stays unqualified when a substitution names what it pushes.
    "git push origin $(git rev-parse HEAD):refs/heads/omh/bot/x",
    "git push origin $(git rev-parse HEAD):refs/heads/main",
    "git push --force origin $(git rev-parse HEAD):main",
    "gh pr merge $(git rev-parse HEAD)",
    # The write is inside the substitution.
    "git show $(git push origin HEAD:main)",
    "git show $(git rev-parse HEAD; git push origin HEAD:main)",
    "git show $(git rev-parse HEAD && gh pr merge 42)",
    "git show $(git rev-parse HEAD $(git push origin HEAD:main))",
    "git diff $(git -c alias.rev-parse='!git push' rev-parse HEAD)",
    "git diff $(git --exec-path=/tmp/x rev-parse HEAD)",
    "git show $(git rev-parse push)",
    "git show $(git rev-parse --sq-quote push)",
    "git show `git push origin HEAD:main`",
    # Kept in a file or a variable, the value outlives the line.
    "SHA=$(git rev-parse HEAD) && echo done",
    "git show $(git rev-parse HEAD) > /tmp/x.sh",
    # A script's own work is not in the line.
    "bash merge-pr.sh 12 $(git rev-parse HEAD)",
    "sh -c \"git show $(git rev-parse HEAD)\"",
    # An empty or glued result must not spell a push.
    "git $(git merge-base HEAD origin/x) push origin main",
    "gi$(git merge-base HEAD origin/x)t push origin main",
    "git pu$(git merge-base HEAD origin/x)sh origin main",
    "$(git merge-base HEAD origin/x) git push origin main",
    "$(git rev-parse git) push origin main",
    # The text is handed to something that runs it.
    "cat <<'EOF' | sh\ngit push origin HEAD:main\nEOF",
    "bash <<'EOF'\ngit push origin HEAD:main\nEOF",
    "bash -s <<'EOF'\ngit push origin HEAD:main\nEOF",
    "sh -c \"$(cat <<'EOF'\ngit push origin HEAD:main\nEOF\n)\"",
    "eval \"$(cat <<'EOF'\ngit push origin HEAD:main\nEOF\n)\"",
    "python3 - <<'EOF'\nimport os\nos.system('git push origin HEAD:main')\nEOF",
    "python3 -c \"import os; os.system('git push origin HEAD:main')\"",
    "ssh host <<'EOF'\ngit push origin HEAD:main\nEOF",
    "xargs -I{} sh -c '{}' <<'EOF'\ngit push origin HEAD:main\nEOF",
    "{\ncat <<'EOF'\ngit push origin main\nEOF\n} | sh",
    "{\ncat <<'EOF'\ngit push origin main\nEOF\n} | while read -r x; do $x; done",
    "source /dev/stdin <<'EOF'\ngit push origin HEAD:main\nEOF",
    "cat > run.sh <<'EOF'\ngit push origin HEAD:main\nEOF\nsh run.sh",
    "cat > run.sh <<'EOF'\ngit push origin HEAD:main\nEOF",
    "cat > notes.md <<'EOF'\ngit push origin HEAD:main\nEOF\nsh notes.md",
    "cat > notes.md <<'EOF'\ngit push origin HEAD:main\nEOF\n. ./notes.md",
    "cat > notes.md <<'EOF'\ngit push origin HEAD:main\nEOF\ngit bisect run sh notes.md",
    "cat > .git/hooks/pre-commit <<'EOF'\ngit push origin HEAD:main\nEOF",
    "exec > run.sh\ncat <<'EOF'\ngit push origin main\nEOF\nsh run.sh",
    "echo 'git push origin HEAD:main' | sh",
    "echo 'git push origin HEAD:main' > run.sh; sh run.sh",
    "echo 'git push origin HEAD:main' |\nsh",
    "eval \"$(echo git push origin HEAD:main)\"",
    "sh -c \"$(echo git push origin HEAD:main)\"",
    "alias echo=eval; echo git push origin main",
    "echo() { \"$@\"; }; echo git push origin main",
    "function echo { \"$@\"; }; echo git push origin main",
    "printf -v x 'git push origin main'; $x",
    "{ echo git push origin main; } | sh",
    # An unquoted heredoc body runs its own substitutions.
    "cat <<EOF\n$(git push origin HEAD:main)\nEOF",
    "cat <<EOF\n`git push origin HEAD:main`\nEOF",
    "git commit -F - <<EOF\n$(git push origin HEAD:main)\nEOF",
    # The body ends where the shell ends it, not where it looks like it does.
    "cat <<'EOF'\nx\nEOF\ngit push origin HEAD:main\nEOF",
    "cat <<'EOF'\nx\n EOF\nEOF\ngit push origin HEAD:main",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\n); git push origin main\"; git push origin main",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\ngit push origin main\n)\"",
    "git commit -m \"$(cat <<'EOF'\na ) \" ; git push origin main ; echo \"\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\na ) $(git push origin main)\nEOF\n)\"",
    "sh -c \"x; git commit -m \"$(cat <<'EOF'\ngit push\nEOF\n)\"\"",
    # A heredoc inside a substitution ends at its first terminator; what follows runs.
    f"git commit -m \"$(cat <<'EOF'\nx\nEOF\n{PUSH}\nEOF\n)\"",
    f"git commit -m \"$(cat <<'EOF'\nEOF\n{PUSH}\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\ngh pr merge 42 --squash\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\ngit push --force origin HEAD:main\nEOF\n)\"",
    f"cat <<'EOF'\nx\nEOF\r\n{PUSH}\nEOF",
    # A backslash before the terminator does not join lines under a quoted one.
    f"cat <<'EOF'\nx\\\nEOF\n{PUSH}\nEOF",
    f"git commit -F - <<'EOF'\nx\\\nEOF\n{PUSH}\nEOF",
    f"cat > notes.md <<'EOF'\nC:\\dir\\\nEOF\n{PUSH}\nEOF",
    f"git commit -m \"$(cat <<'EOF'\nx\\\nEOF\n{PUSH}\nEOF\n)\"",
    # A quote left open on the heredoc line.
    f"cat <<'EOF'; echo \"\nx\" ; {PUSH}\nEOF",
    f"cat <<'EOF'; echo '\nx' ; {PUSH}\nEOF",
    f"echo $'a\\'b' ; {PUSH} #'",
    f"echo 'x' # '\n{PUSH} #'",
    f"echo \"'\" ; {PUSH} ; echo \"'\"",
    # `cat` or `echo` rebound to something that runs its input.
    f"hash -p /bin/sh cat; git commit -m \"$(cat <<'EOF'\n{PUSH}\nEOF\n)\"",
    f"hash cat=/bin/sh; git commit -m \"$(cat <<'EOF'\n{PUSH}\nEOF\n)\"",
    f"alias cat=sh; git commit -m \"$(cat <<'EOF'\n{PUSH}\nEOF\n)\"",
    f"BASH_CMDS[cat]=/bin/sh; git commit -m \"$(cat <<'EOF'\n{PUSH}\nEOF\n)\"",
    f"functions[echo]='env $*'; echo {PUSH}",
    f"aliases[echo]=env\necho {PUSH}",
    f"shopt -s expand_aliases\nBASH_ALIASES[echo]=env\necho {PUSH}",
    f"builtin enable -n echo; echo {PUSH}",
    # A nested shell that prints the command into a file or another program.
    f"sh -c 'echo {PUSH} > run.sh'",
    f"bash -c 'echo {PUSH} > run.sh; sh run.sh'",
    f"bash -c 'echo {PUSH} | xargs env'",
    f"bash -c 'echo {PUSH} | while read -r a; do env $a; done'",
    f"bash -c 'echo {PUSH} | tee .git/hooks/post-commit'",
    f"bash -c 'exec > run.sh; echo {PUSH}'",
    f"zsh -c 'alias echo=env\necho {PUSH}'",
    f"ssh host 'echo {PUSH} > run.sh'",
    f"git rebase -x 'echo {PUSH} | xargs env' HEAD~1",
    f"git bisect run sh -c 'echo {PUSH} | xargs env'",
    f"git submodule foreach 'echo {PUSH} | xargs env'",
    "git rebase -x \"bash merge-pr.sh 12 $(git rev-parse HEAD)\" main",
    f"echo {PUSH} > run.sh",
    f"echo {PUSH} | xargs env",
    # A file another program reads as code, and a directory name that splits into a push.
    f"cat > CMakeLists.txt <<'EOF'\nexecute_process(COMMAND {PUSH})\nEOF",
    f"cat > p.txt <<'EOF'\n{PUSH}\nEOF\ngit apply p.txt",
    "cd '/tmp/x push origin HEAD:main' && git -C $(git rev-parse --show-toplevel) status",
    "git fetch ext::sh $(git rev-parse HEAD)",
)
# Each list is typed into one live background shell, so an earlier write can
# change what a later one does. The write that spells the push is the refused one.
SHELL_WRITES = (
    ("alias echo=env\n", f"echo {PUSH}\n"),
    ("exec > run.sh\n", f"echo {PUSH}\n"),
    ("cat > run.sh <<'X'\n", f"echo {PUSH}\n"),
)


class PrGateRefusedShapeTests(unittest.TestCase):
    def test_a_write_or_an_undecidable_shape_is_refused(self) -> None:
        for command in REFUSED:
            with self.subTest(command=command):
                self.assertNotIn(
                    gate.classify_command(command, prefix=PREFIX), (gate.LOCAL, gate.NOT_GOVERNED, *gate.GRANT_COVERED)
                )

    def test_a_push_typed_into_a_live_shell_is_refused(self) -> None:
        for writes in SHELL_WRITES:
            with self.subTest(writes=writes), tempfile.TemporaryDirectory() as tmp:
                directives = [
                    gate.delivery_directive(
                        tool_name="process_manage",
                        tool_input={"action": "write", "data": data},
                        session_id="s1",
                        omh_home=str(Path(tmp) / "omh"),
                        hermes_home=str(Path(tmp) / "hermes"),
                        unattended=True,
                    )
                    for data in writes
                ]
                self.assertIsNotNone(directives[-1])


if __name__ == "__main__":
    unittest.main()
