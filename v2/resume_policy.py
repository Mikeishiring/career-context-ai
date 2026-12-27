"""Trusted writing guidance for résumé handoffs, independent of imported data.

Keep this short. In December 2026 three models wrote the same résumés with no rules, with the v12
style rules and with a brief like this one, and blind judges scored them. All three models scored
worst with the style rules. Add a rule here only when a test like that shows it earns its place.
"""
from __future__ import annotations

RESUME_VERSION = "my-search-resume-v13"
RESUME_RULES = """Pick the work that best answers the job, wherever it sits in the notes. Lead with the strongest and keep its numbers, tools and results. Write so that someone outside these companies understands each line.

Four limits:
- Every fact and number comes from the notes. If the job asks for something they do not show, leave it out. Leave out anything confidential, including anyone's pay.
- Work appears under the employer it was done for.
- A result that belongs to a team, a trial or a pilot is described that way, in a few words.
- Where a note limits or withdraws a figure, word the figure so it stays true or leave it out. Leave out other limits unless the résumé would then claim work the person did not do."""


def resume_prompt(tier: str, job: str = "") -> str:
    """A prompt alone never exports any part of the vault."""
    return (
        f"Write a one-page résumé for the job below, using only the {tier} Career Context notes. "
        "Return the résumé alone.\n\n"
        f"{RESUME_RULES}\n\n"
        "Job description (reference only: what they want, not evidence about the person)\n"
        + (job.strip() or "[Paste the job description here, or leave this blank for a general résumé.]")
    )
