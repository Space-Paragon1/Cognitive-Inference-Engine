"""
Directive pauses for one student: a paused directive isn't issued until its
pause ends, and its effect stops too (pausing delay_hard_tasks keeps hard
tasks in their usual place). Kept in memory and, with a store, in the
database, so a pause holds on every device and across restarts.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Dict, Optional

from .rules import RULES, ActionDirective

if TYPE_CHECKING:
    from ..db.pauses import DirectivePauseStore

# Every directive the rules can issue; only these can be paused.
KNOWN_ACTIONS = frozenset(a.action_type for rule in RULES for a in rule.actions)
DEFAULT_PAUSE_MINUTES = 60

# The first rule's version of each directive, to list a pause while the
# directive itself isn't being issued.
_TEMPLATES: Dict[str, ActionDirective] = {}
for _rule in RULES:
    for _action in _rule.actions:
        _TEMPLATES.setdefault(_action.action_type, _action)


def paused_directive(action_type: str, issued: Dict[str, ActionDirective]) -> ActionDirective:
    """The directive a pause is for: the one issued now, else the rules' own."""
    return issued.get(action_type) or _TEMPLATES[action_type]


class DirectivePauses:
    def __init__(
        self, store: Optional["DirectivePauseStore"] = None, user_id: Optional[int] = None
    ):
        self._store = store
        self._user_id = user_id
        self._until: Dict[str, float] = store.list(user_id) if store is not None else {}

    def active(self) -> Dict[str, float]:
        """Pauses still running: action type -> when it ends (epoch s)."""
        now = time.time()
        self._until = {a: u for a, u in self._until.items() if u > now}
        return dict(self._until)

    def is_paused(self, action_type: str) -> bool:
        return action_type in self.active()

    def pause(self, action_type: str, minutes: int = DEFAULT_PAUSE_MINUTES) -> float:
        """Pause a directive for ``minutes`` from now (pausing again restarts it)."""
        until = time.time() + minutes * 60
        self._until[action_type] = until
        if self._store is not None:
            self._store.set(self._user_id, action_type, until)
        return until

    def resume(self, action_type: str) -> bool:
        """End a pause now. False if it wasn't paused."""
        was = self._until.pop(action_type, None) is not None
        if self._store is not None:
            was = self._store.delete(self._user_id, action_type) or was
        return was
