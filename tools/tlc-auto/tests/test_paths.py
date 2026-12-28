"""Locations in a portable archive and in the repository worktree."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
if not SKILLS.exists():
    SKILLS = ROOT.parents[1] / "packages" / "skills-catalog" / "skills" / "(development)"
