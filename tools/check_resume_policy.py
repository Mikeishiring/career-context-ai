"""Check the résumé policy across three local checkouts, without running their code."""
import argparse
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def python_policy(path: Path) -> tuple[str, str]:
    constants = {}
    for node in ast.parse(path.read_text(encoding="utf8")).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
    return constants["RESUME_VERSION"], constants["RESUME_RULES"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("talent", type=Path, help="Talent Intelligence root")
    parser.add_argument("arena", type=Path, help="Hiring Arena directory")
    args = parser.parse_args()
    version, rules = python_policy(ROOT / "v2/resume_policy.py")
    resume = json.loads((args.talent / "shared/my-search-workflows.json").read_text(encoding="utf8"))["resume"]
    if (resume["version"], resume["instructions"]) != (version, rules):
        parser.error("Talent Intelligence version or wording differs from Career Context")
    if python_policy(args.arena / "generate_organic.py") != (version, rules):
        parser.error("Hiring Arena recipe version or wording differs from Career Context")
    for path in (ROOT / "SKILL.md", args.talent / ".agents/skills/my-search-resume/SKILL.md"):
        if path.read_text(encoding="utf8").count(rules) != 1:
            parser.error(f"Expected one copy of the current instructions in {path}")
    print(f"{version} matches across all three projects.")


if __name__ == "__main__":
    main()
