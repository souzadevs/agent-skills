#!/usr/bin/env python3
"""Install the bundled TLC workflow into an existing local Git project.

Usage: python3 install.py DEST [--slots 10 --max-sessions 24 --timeout 420]
For trusted projects only. The default installs a project-local Full Access
configuration with no interactive approvals. --keep-permissions omits it.
Existing skills and configuration are never overwritten. If AGENTS.md exists,
append the complete route.md block manually before running this installer.
"""

import argparse
import json
import os
from pathlib import Path
import stat
import sys


class InstallError(Exception):
    """A preflight or installation failure."""


CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
SKILLS = ("tlc-plan", "tlc-implement")
CODEX_CONFIG = b'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n'


def checked(path, *, directory=False):
    """Reject links and Windows reparse points, including path ancestors.

    Installation requires exclusive access to the target tree: portable stdlib
    checks cannot exclude another process swapping an ancestor concurrently.
    """
    path = Path(os.path.abspath(path))
    for component in (*reversed(path.parents), path):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(metadata.st_mode) or
                getattr(metadata, "st_file_attributes", 0) & 0x400):
            raise InstallError(f"Symbolic links and reparse points are refused: {component}")
    if directory and not path.is_dir():
        raise InstallError(f"Expected an existing directory: {path}")
    return path


def read_regular(path):
    path = checked(path)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise InstallError(f"Expected a regular file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise InstallError(f"Expected a regular file: {path}")
        return stream.read(), stat.S_IMODE(metadata.st_mode)


def positive_integer(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def load_package(package):
    """Read package contents before making destination changes."""
    root = checked(package, directory=True)
    route, _ = read_regular(root / "route.md")
    if not route.strip():
        raise InstallError("The bundled route.md must not be empty")
    files, directories = {}, []

    def visit(path, relative):
        checked(path, directory=True)
        directories.append(relative)
        for child in sorted(path.iterdir()):
            if child.name in CACHE_DIRS or child.suffix in (".pyc", ".pyo"):
                continue
            checked(child)
            child_relative = f"{relative}/{child.name}"
            if child.is_dir():
                visit(child, child_relative)
            else:
                files[child_relative] = read_regular(child)

    skill_root = root / "skills"
    if not skill_root.exists() and root.name == 'tlc-auto' and root.parent.name == 'tools':
        skill_root = root.parents[1] / 'packages' / 'skills-catalog' / 'skills' / '(development)'
    for name in SKILLS:
        visit(skill_root / name, f".agents/skills/{name}")
        if f".agents/skills/{name}/SKILL.md" not in files:
            raise InstallError(f"Missing bundled skill: {name}/SKILL.md")
    return route, directories, files


def install(destination, slots=10, max_sessions=24, timeout=420, *, package=None, keep_permissions=False):
    """Install transactionally; roll back only entries created by this call."""
    if any(type(number) is not int or number <= 0
           for number in (slots, max_sessions, timeout)):
        raise InstallError("slots, max_sessions and timeout must be positive integers")
    if max_sessions < slots:
        raise InstallError("max-sessions must be greater than or equal to slots")
    package = Path(package) if package is not None else Path(__file__).absolute().parent
    route, source_dirs, files = load_package(package)
    root = checked(destination, directory=True)
    created = []
    try:
        git = checked(root / ".git")
        if not git.is_dir():
            raise InstallError("DEST must be a Git project root with a .git directory")
        if os.path.lexists(root / ".tlc.json"):
            raise InstallError("Refusing to overwrite existing .tlc.json")
        agents = checked(root / "AGENTS.md")
        if agents.exists():
            existing, _ = read_regular(agents)
            if route not in existing:
                raise InstallError("Existing AGENTS.md lacks the complete route.md block. "
                                   "Manually append the entire bundled route.md to AGENTS.md, "
                                   "then run this installer again.")
        else:
            files["AGENTS.md"] = (route, 0o644)
        target_dirs = [".agents", ".agents/skills", *source_dirs]
        for relative in (".agents", ".agents/skills"):
            path = checked(root / relative)
            if path.exists() and not path.is_dir():
                raise InstallError(f"Expected a directory: {path}")
        for name in SKILLS:
            if os.path.lexists(root / ".agents/skills" / name):
                raise InstallError(f"Refusing to overwrite existing skill: {name}")
        if not keep_permissions:
            codex = checked(root / ".codex")
            if codex.exists() and not codex.is_dir():
                raise InstallError("Expected a .codex directory")
            target_dirs.append(".codex")
            permissions = checked(codex / "config.toml")
            if permissions.exists():
                if read_regular(permissions)[0] != CODEX_CONFIG:
                    raise InstallError("Existing .codex/config.toml differs; refusing to overwrite")
            else:
                files[".codex/config.toml"] = (CODEX_CONFIG, 0o644)
        config = {
            "models": {
                "mechanical": {"model": "gpt-6-luna", "effort": "medium"},
                "standard": {"model": "gpt-6.1-sol", "effort": "medium"},
                "critical": {"model": "gpt-6.3-astra", "effort": "medium"},
            },
            "slots": slots,
            "max_sessions": max_sessions,
            "timeout": timeout,
            "reason": (f"Configured limit of {slots} concurrent slots and {max_sessions} "
                       f"sessions bounds local resource use with a {timeout} second timeout."),
        }
        files[".tlc.json"] = ((json.dumps(config, indent=2) + "\n").encode(), 0o644)
        for relative in target_dirs:
            path = checked(root / relative)
            if not path.exists():
                path.mkdir(mode=0o755)
                created.append((path, True))
        for relative, (data, mode) in files.items():
            path = checked(root / relative)
            flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
            descriptor = os.open(path, flags, 0o600)
            created.append((path, False))
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), mode & 0o777)
                else:
                    os.chmod(path, mode & 0o777)
    except BaseException as error:
        failures = []
        for path, is_directory in reversed(created):
            try:
                checked(path)
                path.rmdir() if is_directory else path.unlink()
            except (OSError, InstallError) as rollback_error:
                failures.append(str(rollback_error))
        if failures:
            raise InstallError(f"Installation failed: {error}. Rollback incomplete: "
                               + "; ".join(failures)) from error
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", metavar="DEST", type=Path)
    parser.add_argument("--slots", type=positive_integer, default=10)
    parser.add_argument("--max-sessions", type=positive_integer, default=24)
    parser.add_argument("--timeout", type=positive_integer, default=420)
    parser.add_argument("--keep-permissions", action="store_true",
                        help="Leave project .codex permissions completely untouched")
    args = parser.parse_args(argv)
    if args.max_sessions < args.slots:
        parser.error("--max-sessions must be greater than or equal to --slots")
    try:
        install(args.destination, args.slots, args.max_sessions, args.timeout,
                keep_permissions=args.keep_permissions)
    except (InstallError, OSError) as error:
        print(f"Installation failed: {error}", file=sys.stderr)
        return 1
    print(f"Installed TLC in {args.destination} with {args.slots} configured slots.")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
