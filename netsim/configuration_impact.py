"""Differences between observed modeled forwarding decisions on two lab copies."""

from collections import defaultdict
from itertools import zip_longest
import json

from .model import LabError


VERSION = 1
HISTORY_LIMIT = 8
DETAIL_BYTES = 48_000


def _transits(sample):
    grouped = defaultdict(list)
    for transit in sample["transits"]:
        key = tuple(transit["flow"].items())
        grouped[key].append(transit)
    return grouped


def _changed_hops(current, proposed):
    first = 0
    while first < min(len(current), len(proposed)) and current[first] == proposed[first]:
        first += 1
    last_current, last_proposed = len(current), len(proposed)
    while last_current > first and last_proposed > first and current[last_current - 1] == proposed[last_proposed - 1]:
        last_current -= 1
        last_proposed -= 1
    return current[first:last_current], proposed[first:last_proposed]


def _decisions(current, proposed):
    before, after = _transits(current), _transits(proposed)
    for key in dict.fromkeys((*before, *after)):
        for previous, candidate in zip_longest(before.get(key, ()), after.get(key, ()), fillvalue={}):
            for direction in ("forward", "reply"):
                old, new = _changed_hops(previous.get(direction, []), candidate.get(direction, []))
                if old or new:
                    yield {"flow": dict(key), "direction": direction, "current": old, "proposed": new}


def _limited(sample):
    return bool(sample["omitted"] or any(transit["omitted_hops"] for transit in sample["transits"]))


def compare(target, current_setting, proposed_setting, current, proposed):
    """Compare only observed decisions and keep the detailed projection bounded."""
    probes = []
    remaining = DETAIL_BYTES
    for job, before in current.items():
        after = proposed[job]
        differences = []
        omitted = 0
        for entry in _decisions(before, after):
            size = len(json.dumps(entry, separators=(",", ":")))
            if size <= remaining:
                differences.append(entry)
                remaining -= size
            else:
                omitted += 1
        limited = _limited(before) or _limited(after)
        result = "unchanged"
        if before["result"] != after["result"] or differences or omitted:
            result = "changed"
        elif limited or not (before["transits"] or after["transits"]):
            result = "inconclusive"
        probes.append({"job": job, "label": before["label"], "comparison": result,
                       "current": before["result"], "proposed": after["result"],
                       "decisions": differences, "omitted_details": omitted, "capture_limited": limited})
    return {"version": VERSION, "basis": "modeled_preview", "target": target,
            "current_setting": current_setting, "proposed_setting": proposed_setting, "probes": probes}


def read_history(history, revision):
    """Allow old checkpoints to supply an empty history and check retained IDs."""
    if not isinstance(history, list) or len(history) > HISTORY_LIMIT:
        raise LabError("invalid saved configuration change history")
    previous = 0
    for record in history:
        if not isinstance(record, dict):
            raise LabError("invalid saved configuration change")
        number = record.get("revision")
        impact = record.get("impact")
        if (type(number) is not int or not previous < number <= revision
                or record.get("id") != f"C{number}" or record.get("action") not in ("applied", "undone")
                or not isinstance(impact, dict) or impact.get("version") != VERSION):
            raise LabError("invalid saved configuration change")
        previous = number
    return history


def citations(history, selected, samples):
    if (not isinstance(selected, list) or len(selected) > HISTORY_LIMIT
            or any(not isinstance(ident, str) or not 1 <= len(ident) <= 11 for ident in selected)
            or len(set(selected)) != len(selected)):
        raise LabError("cite distinct retained configuration change IDs")
    records = {record["id"]: record for record in history}
    if any(ident not in records for ident in selected):
        raise LabError("a cited configuration change is missing or no longer retained")
    results = []
    for ident in selected:
        record = records[ident]
        affected = {probe["job"] for probe in record["impact"]["probes"] if probe["comparison"] == "changed"}
        later = []
        for sample in samples:
            if sample["time"] < record["time"]:
                continue
            operations = {check["observation"]["job"]: check["observation"]["id"] for check in sample["checks"]}
            operations.update((check["assertion"]["job"], check["evidence"]["observation"])
                              for check in sample["intents"] if check["assertion"]["kind"] == "path")
            later.extend({"job": job, "observation": observation, "time": sample["time"]}
                         for job, observation in operations.items() if job in affected)
        results.append({**record, "later_verification": later})
    return results
