"""Bounded plans for explicit desktop sequences. Keep ambiguous requests intact."""
from dataclasses import dataclass
import re

import desktop_tasks
import intents


@dataclass(frozen=True)
class TaskPlan:
    steps: tuple[str, ...]

    @classmethod
    def parse(cls, request):
        text = desktop_tasks.normalize(request)
        whole = cls((request,))
        if intents.risky(text) or re.search(
            r"""["“”\n]|\b(?:not|never|don't|unless|if|until|without|instead|before|after|except)\b""", text, re.I
        ):
            return whole
        parts = re.split(r",?\s+(?:and\s+)?then\s+", text, flags=re.I)
        if len(parts) == 1:
            parts = re.split(r",?\s+and\s+(?=draw\b)", text, flags=re.I)
            if not re.fullmatch(r"(?:open|launch|start) (?:ms |microsoft )?paint", parts[0], re.I):
                return whole
        if len(parts) == 2 and re.fullmatch(r"(?:open|launch|start) (?:ms |microsoft )?paint", parts[0], re.I):
            from paint_strokes import shape_request
            if shape_request(parts[1]):
                return cls(tuple(parts))
        if not 2 <= len(parts) <= 6:
            return whole
        # Only break at independent commands. Quoted content, searches, and
        # actions referring to a prior object need the complete original goal.
        for part in parts:
            if not re.match(r"^(?:open|launch|start|draw|scroll|zoom|select|click|press|switch to|go to)\s+\S", part, re.I):
                return whole
            if re.search(r"\b(?:it|that|them|those|and|again|or)\b", part, re.I):
                return whole
        return cls(tuple(parts))

    def progress(self, index):
        return f"Step {index + 1} of {len(self.steps)} · {self.steps[index]}"
