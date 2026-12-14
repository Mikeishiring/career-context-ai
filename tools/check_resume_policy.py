"""Check the résumé policy across three local checkouts, without running their code."""
import argparse
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def python_constants(path: Path) -> dict[str, str]:
    constants = {}
    for node in ast.parse(path.read_text(encoding="utf8")).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
    return constants


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("talent", type=Path, help="Talent Intelligence root")
    parser.add_argument("arena", type=Path, help="Hiring Arena directory")
    args = parser.parse_args()
    policy = python_constants(ROOT / "v2/resume_policy.py")
    version, rules = policy["RESUME_VERSION"], policy["RESUME_RULES"]
    line_check = policy["RESUME_LINE_CHECK"]
    resume = json.loads((args.talent / "shared/my-search-workflows.json").read_text(encoding="utf8"))["resume"]
    if (resume["version"], resume["instructions"]) != (version, rules):
        parser.error("Talent Intelligence version or wording differs from Career Context")
    arena = python_constants(args.arena / "generate_organic.py")
    if (arena["RESUME_VERSION"], arena["RESUME_RULES"]) != (version, rules):
        parser.error("Hiring Arena recipe version or wording differs from Career Context")
    coaching = json.loads((args.talent / "shared/candidate-document-coaching.json").read_text(encoding="utf8"))
    if "".join(coaching["resume_draft_checks"]).count(line_check) != 1:
        parser.error("Talent Intelligence line review differs from Career Context")
    for path in (ROOT / "SKILL.md", args.talent / ".agents/skills/my-search-resume/SKILL.md"):
        content = path.read_text(encoding="utf8")
        if content.count(rules) != 1 or content.count(line_check) != 1:
            parser.error(f"Expected one copy of the current instructions in {path}")
    print(f"{version} matches across all three projects.")


if __name__ == "__main__":
    main()
