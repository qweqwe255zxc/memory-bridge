"""Read-only local adapter for FitnessData or the web state envelope."""

from collections import Counter, defaultdict
from datetime import datetime

from ..i18n import translator
from .store import MSK


def analyze(data, language="en"):
    tr = translator(language)
    state = data.get("state", data)
    if not isinstance(state.get("workouts"), list):
        raise ValueError(tr("Expected a Forma workout log"))
    names = {x["id"]: x for x in state.get("exercises", [])}
    weeks = Counter()
    exercises = defaultdict(list)
    seen = set()
    for w in state["workouts"]:
        if w.get("sample") or not w.get("finishedAt") or not w.get("id") or w["id"] in seen:
            continue
        seen.add(w["id"])
        when = datetime.fromisoformat(w["startedAt"]).astimezone(MSK)
        counted = False
        for block in w.get("blocks", []):
            sets = [s for s in block["sets"] if s.get("done") is True]
            if not sets:
                continue
            counted = True
            eid = block["exerciseId"]
            ex = names.get(eid, {})
            row = dict(day=when.date().isoformat(), sets=len(sets), metric=ex.get("metric", "reps"))
            if row["metric"] == "reps" and ex.get("tracked") is not False:
                row["weights_reps"] = [(s["weight"], s["reps"]) for s in sets]
                row["volume_kg_reps"] = sum(w * r for w, r in row["weights_reps"])
            exercises[ex.get("name", eid)].append(row)
        if counted:
            weeks[when.strftime("%G-W%V")] += 1
    for series in exercises.values():
        series.sort(key=lambda x: x["day"])
    return dict(
        weeks=dict(sorted(weeks.items())), exercises=dict(exercises), untrusted_content=True
    )
