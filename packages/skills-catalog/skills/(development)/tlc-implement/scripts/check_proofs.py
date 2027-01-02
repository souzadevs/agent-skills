#!/usr/bin/env python3
"""
check_proofs.py - run every proof checks.md names, as the project runs it, and write proofs.md.

The mechanical half of verification: did each named test run, and pass, at HEAD; do the build,
type check and lint on checks.md's `Build:` line pass; does each screen check have its picture and
a `matches` row in screens.md; is each walk logged. A model doing this by hand spends most of the
Verifier's time on it and gets it less right than a script, so the Verifier reads proofs.md and
spends its time on judgement.

It knows no test runner. A proof is the project's own command, run as written:

  Run unit: `npx vitest run src/billing --reporter=verbose`   one command, run once
  Proof: run unit | ✓ failed charge suspends                  the line the run must print
  Proof: `bin/rails test test/billing/dunning_test.rb`         run alone, judged by its exit code

A `run` proof passes when every word after `|` appears, in that order, on one line of the run's
output. The words carry the runner's pass marker, so a filter that selects nothing, or a test that
was renamed, reads `no test ran` instead of a green exit code. Commands run once, serially by
default, with no timeout. Only explicitly independent Run groups can overlap. On
Windows they run in Git for Windows' bash, because proofs are written for a POSIX shell.

Usage:
  python3 <skill-dir>/scripts/check_proofs.py <feature> [--root DIR] [--parallel-runs ABS_JSON]
      [--predictive ABS_CONTEXT_JSON]

Writes .specs/features/<feature>/proofs.md. Exit 0 every proof passed on a clean tree, 1 otherwise,
2 usage error.
"""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from lean_config import RUN_PROOF_RE, RUN_RE

CHECK_RE = re.compile(r"^\**\s*(C\d+)\s*\**\s*[-–—:]\s*(.+)$")
PROOF_RE = re.compile(r"^\**\s*Proof\s*\**\s*:\s*(.+)$", re.IGNORECASE)
BUILD_RE = re.compile(r"^\**\s*Build\s*\**\s*:\s*(.+)$", re.IGNORECASE)
PICTURE_RE = re.compile(r"`?([\w./-]+\.running\.png)`?")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
TAIL = 15


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def parse_parallel(path):
    """Read the coordinator's local policy. Group membership is checked against checks.md later."""
    path = Path(path)
    if (not path.is_absolute() or not path.is_file() or path.resolve() != path
            or path.is_symlink() or path.stat().st_nlink != 1):
        raise ValueError("expected an absolute path to an ordinary file")
    for parent in path.parents:
        if parent.name.casefold() == ".git":
            break
        if (parent / ".git").exists():
            status = subprocess.run(["git", "--literal-pathspecs", "ls-files", "-z", "--", path.name],
                                    cwd=path.parent, capture_output=True)
            if status.returncode or status.stdout:
                raise ValueError("parallel run policy must be untracked")
            break
    policy = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(policy, dict) or set(policy) != {"workers", "resources"}:
        raise ValueError("expected exactly workers and resources")
    workers, resources = policy["workers"], policy["resources"]
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError("workers must be an integer from 1 to 4")
    if not isinstance(resources, dict) or not resources:
        raise ValueError("resources must be a nonempty object")
    for name, tokens in resources.items():
        if not re.fullmatch(r"[\w-]+", name) or not isinstance(tokens, list) or not tokens:
            raise ValueError("each Run name needs a nonempty list of resources")
        if any(not isinstance(t, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", t) for t in tokens):
            raise ValueError(f"invalid resource for Run {name}")
        resources[name] = {t.casefold() for t in tokens}
    return workers, resources


def execute_proofs(root, bash, runs, used_runs, lone, build, workers, resources, priority=(), progress=None):
    """Collapse command aliases. A missing declaration makes the whole command exclusive."""
    commands = {}
    for name in used_runs:
        cmd = runs[name]
        if name not in resources:
            commands[cmd] = None
        elif commands.setdefault(cmd, set()) is not None:
            commands[cmd].update(resources[name])
    for cmd in lone:
        commands[cmd] = None
    # A command also required by Build runs in the final, serial build phase.
    for cmd in build:
        commands.pop(cmd, None)
    preferred = {runs[name] for name in used_runs if name in priority}
    def execute(cmd):
        result = run(root, cmd, bash)
        if progress and cmd in preferred:
            progress(cmd, *result)
        return result

    if workers == 1 and not (preferred and resources):
        return {cmd: execute(cmd) for cmd in commands}

    results, active = {}, {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while commands or active:
            occupied = set().union(*(held for _, held in active.values()))
            # Compute eligibility in contract order, including conflicts with waiting
            # predecessors. Priority only breaks ties between eligible commands.
            ready = []
            for cmd, needed in commands.items():
                if needed is None:
                    if not active and not ready:
                        ready.append(cmd)
                    break
                if occupied.isdisjoint(needed):
                    ready.append(cmd)
                occupied.update(needed)
            if preferred:
                ready.sort(key=lambda cmd: cmd not in preferred)
            for cmd in ready[:workers - len(active)]:
                needed = commands.pop(cmd)
                if needed is None or workers == 1:
                    results[cmd] = execute(cmd)
                else:
                    active[pool.submit(execute, cmd)] = cmd, needed
            if active:
                for future in wait(active, return_when=FIRST_COMPLETED).done:
                    cmd, _ = active.pop(future)
                    results[cmd] = future.result()
    return results


def _unquote(text):
    return text.strip().strip("`").strip()


def read_checks(path):
    """(checks [(id, [proof])], runs {name: command}, build commands, walked) outside fenced blocks."""
    checks, runs, build, walked = [], {}, None, False
    current, in_fence = None, False
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    for raw in lines:
        line = raw.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        walked = walked or "**Walked:**" in line
        m = CHECK_RE.match(line)
        if m:
            current = (m.group(1), [])
            checks.append(current)
            continue
        r = RUN_RE.match(line)
        if r:
            runs[r.group(1)] = _unquote(r.group(2))
            continue
        b = BUILD_RE.match(line)
        if b and build is None:
            text = b.group(1).strip()
            build = [] if text.lower().startswith("none") else [_unquote(c) for c in text.split(";") if _unquote(c)]
            continue
        p = PROOF_RE.match(line)
        if p and current:
            current[1].append(_unquote(p.group(1)))
    return checks, runs, build or [], walked


def find_bash():
    """Git for Windows' bash.exe, or None. The `bash` on PATH may be WSL's launcher, which runs the
    proof inside Linux against other paths, so the one beside git comes first."""
    try:
        p = subprocess.run(["git", "--exec-path"], capture_output=True, encoding="utf-8", errors="replace")
        if p.returncode == 0:
            # <git>/mingw64/libexec/git-core -> <git>/bin/bash.exe
            bash = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(p.stdout.strip()))), "bin", "bash.exe")
            if os.path.isfile(bash):
                return bash
    except OSError:
        pass
    bash = shutil.which("bash")
    if bash and "\\system32\\" not in bash.lower() and "windowsapps" not in bash.lower():
        return bash
    return None


def shell_of():
    """(bash path or None, label for proofs.md). POSIX keeps /bin/sh; Windows prefers Git Bash."""
    if os.name != "nt":
        return None, "/bin/sh"
    bash = find_bash()
    if bash:
        return bash, bash
    print("check_proofs: WARN - no Git for Windows bash found; proofs run in cmd.exe, which does not "
          "read POSIX shell syntax", file=sys.stderr)
    return None, "cmd.exe (no Git Bash found)"


def run(root, cmd, bash):
    """(exit code, output with ANSI codes stripped)."""
    argv = [bash, "-c", cmd] if bash else cmd
    p = subprocess.run(argv, shell=bash is None, cwd=root, capture_output=True, encoding="utf-8", errors="replace")
    return p.returncode, ANSI_RE.sub("", p.stdout + p.stderr)


def sees(output, expected):
    """Every word of `expected` on one line of `output`, in order, anything between them."""
    words = expected.split()
    if not words:
        return False
    rx = re.compile(".*?".join(re.escape(w) for w in words))
    return any(rx.search(line) for line in output.splitlines())


def screens_verdicts(fdir):
    path = os.path.join(fdir, "screens.md")
    rows = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and ".running.png" in cells[0]:
                rows[os.path.basename(cells[0].strip("`"))] = cells[2].lower()
    return rows


def dirty_paths(root):
    """Uncommitted paths outside .specs/: the proofs ran on the working tree, not on HEAD."""
    p = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True)
    if p.returncode != 0:
        return []
    return [ln[3:] for ln in p.stdout.splitlines() if ln[3:] and not ln[3:].startswith(".specs/")]


def git_head(root):
    p = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else "unknown"


def tail(output):
    # a fence inside the output would close the block proofs.md puts it in
    return [ln.replace("```", "'''") for ln in output.strip().splitlines()[-TAIL:]] or ["(no output)"]


def cell(text, width=110):
    return text.replace("|", "/").replace("`", "")[:width]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("feature")
    ap.add_argument("--root", default=".")
    ap.add_argument("--parallel-runs", metavar="ABS_JSON",
                    help="trusted, untracked JSON declaring workers and exclusive resources by Run name")
    ap.add_argument("--predictive", metavar="ABS_CONTEXT_JSON",
                    help="prioritize independent Run groups using private history, still run every proof")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    fdir = os.path.join(root, ".specs", "features", a.feature)
    checks_path = os.path.join(fdir, "checks.md")
    if not os.path.exists(checks_path):
        print(f"check_proofs: no checks.md under {fdir}", file=sys.stderr)
        return 2
    from parallel_run import check_feature
    issues = check_feature(fdir, root, require_review=False)
    if issues:
        print('check_proofs: parallel gate failed\n' + '\n'.join(issues))
        return 1
    checks, runs, build, walked = read_checks(checks_path)
    workers, resources = 1, {}
    if a.parallel_runs is not None:
        try:
            workers, resources = parse_parallel(a.parallel_runs)
            unknown = resources.keys() - runs.keys()
            if unknown:
                raise ValueError("unknown Run groups: " + ", ".join(sorted(unknown)))
        except (OSError, ValueError) as exc:
            print(f"check_proofs: --parallel-runs: {exc}", file=sys.stderr)
            return 2
    screens = screens_verdicts(fdir)
    bash, shell_label = shell_of()

    used_runs, lone = [], []
    for _, proofs in checks:
        for proof in proofs:
            m = RUN_PROOF_RE.match(proof)
            if m and m.group(1) in runs and m.group(1) not in used_runs:
                used_runs.append(m.group(1))
            elif not m and proof and not proof.lower().startswith(("browser", "walk")) and proof not in lone:
                lone.append(proof)
    session, priority = None, set()
    if a.predictive is not None:
        try:
            from predictive_history import start
            candidate = start(Path(a.predictive), Path(root), runs, used_runs, checks, build)
            selected = set(candidate.priority)
            if not selected.issubset(used_runs):
                raise ValueError("unknown Run group")
            session, priority = candidate, selected
        except Exception as exc:
            print(f"check_proofs: predictive order unavailable ({type(exc).__name__}), "
                  "using normal order", file=sys.stderr)
    markers = {name: [] for name in priority}
    for _, proofs in checks:
        for proof in proofs:
            m = RUN_PROOF_RE.match(proof)
            if m and m.group(1) in markers:
                markers[m.group(1)].append(_unquote(m.group(2)))

    def progress(cmd, code, output):
        for name in used_runs:
            if name in markers and runs[name] == cmd:
                result = "failed" if code else "passed"
                if not code and not all(sees(output, label) for label in markers[name]):
                    result = "missing marker"
                print(f"priority {name}: {result} (full verification pending)", flush=True)

    results = execute_proofs(root, bash, runs, used_runs, lone, build, workers, resources, priority, progress)
    # As before, screen evidence must exist before the build touches the checkout.
    pictures = {name for _, _, files in os.walk(fdir) for name in files if name.endswith(".running.png")}
    for cmd in dict.fromkeys(build):
        results[cmd] = run(root, cmd, bash)

    passed = {name: results[runs[name]][0] == 0 for name in used_runs}
    rows = []
    for cid, proofs in checks:
        for proof in proofs or [""]:
            low = proof.lower()
            m = RUN_PROOF_RE.match(proof)
            result = "pass"
            if not proof:
                result, proof = "**no proof**", "(none)"
            elif low.startswith("browser"):
                pic = PICTURE_RE.search(proof)
                pic = os.path.basename(pic.group(1)) if pic else None
                on_disk = pic and pic in pictures
                verdict = screens.get(pic or "", "")
                if not on_disk:
                    result = "**no picture**"
                elif not verdict.startswith("matches"):
                    result = f"**{verdict or 'not judged'}** (screens.md)"
            elif low.startswith("walk"):
                result = "pass (Walked)" if walked else "**no Walked line**"
            elif m:
                if m.group(1) not in runs:
                    result = f"**no such run** - no `Run {m.group(1)}:` line"
                else:
                    code, output = results[runs[m.group(1)]]
                    if not sees(output, _unquote(m.group(2))):
                        passed[m.group(1)] = False
                        result = "**fail**" if code else "**no test ran**"
            elif results[proof][0]:
                result = "**fail**"
            rows.append((cid, proof, result))

    for name in used_runs:
        code, _ = results[runs[name]]
        if code:
            rows.append((f"Run {name}", runs[name], f"**fail** - exit {code}"))
    for cmd in build:
        code, output = results[cmd]
        lines = output.strip().splitlines()
        error = next((ln for ln in lines if "error" in ln.lower()), lines[-1] if lines else "")
        rows.append(("Build", cmd, "pass" if code == 0 else f"**fail** - {cell(error.strip(), 100)}"))
    failed = sum(1 for _, _, res in rows if not res.startswith("pass"))

    dirty = dirty_paths(root)
    out = [f"# {a.feature} proofs", "",
           f"**HEAD**: {git_head(root)}",
           f"**Tree**: {'clean' if not dirty else 'dirty - ' + ', '.join(dirty[:5])}",
           f"**Shell**: {shell_label}",
           f"**Result**: {len(rows) - failed} pass, {failed} fail", "",
           "| Check | Proof | Result |", "| --- | --- | --- |"]
    out += [f"| {c} | `{cell(p)}` | {res} |" for c, p, res in rows]
    if used_runs or lone:
        out += ["", "## Output", ""]
        for name in used_runs:
            code, output = results[runs[name]]
            out += [f"`Run {name}` - exit {code}", "", "```", *tail(output), "```", ""]
        for proof in lone:
            code, output = results[proof]
            out += [f"`{cell(proof)}` - exit {code}", "", "```", *tail(output), "```", ""]
    with open(os.path.join(fdir, "proofs.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")
    if session is not None and not dirty:
        try:
            session.finish(passed)
        except Exception as exc:
            print(f"check_proofs: predictive history unavailable ({type(exc).__name__})", file=sys.stderr)
    print("\n".join(out[2:6]))
    for c, p, res in rows:
        if not res.startswith("pass"):
            print(f"  {c}: {res} - {p[:80]}")
    return 0 if failed == 0 and not dirty else 1


if __name__ == "__main__":
    sys.exit(main())
