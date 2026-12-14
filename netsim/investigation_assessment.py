"""Deterministic weights and hint deductions for investigation reports."""

from .model import LabError


CRITERIA = {
    "acknowledgement": ("Acknowledged the affected monitor's alert", 10),
    "baseline": ("Cited successful baseline before interruption", 10),
    "failure": ("Cited a failed observation of the affected service", 15),
    "control": ("Cited a healthy independent control during interruption", 15),
    "finding": ("Identified the failing device and interface from evidence", 15),
    "recovery": ("Verified allowed workflows in both recovery samples", 15),
    "policy": ("Verified restricted traffic remains denied by policy", 15),
    "summary": ("Submitted a report summary", 5),
}
MAX_WEIGHT = 100


def weights(overrides):
    if not isinstance(overrides, dict) or overrides.keys() - CRITERIA.keys():
        raise LabError("scoring weights must use supported assessment criterion IDs")
    if any(type(points) is not int or not 0 <= points <= MAX_WEIGHT for points in overrides.values()):
        raise LabError(f"assessment weights must be integers from 0 to {MAX_WEIGHT}")
    resolved = {key: overrides.get(key, default) for key, (_, default) in CRITERIA.items()}
    if not any(resolved.values()):
        raise LabError("at least one assessment criterion must award points")
    return resolved


def grade(outcomes, configured_weights, *, titles, hints_used):
    points = weights(configured_weights)
    criteria = [
        {"id": key, "title": titles.get(key, title), "points": points[key], "met": bool(outcomes[key])}
        for key, (title, _) in CRITERIA.items()
    ]
    earned = sum(row["points"] for row in criteria if row["met"])
    deduction = sum(row["cost"] for row in hints_used)
    result = {"score": max(0, earned - deduction), "maximum": sum(points.values()), "criteria": criteria}
    if hints_used:
        result.update(base_score=earned, hint_penalty=deduction, hints_used=list(hints_used))
    return result
