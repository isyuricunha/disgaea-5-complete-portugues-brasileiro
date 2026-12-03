"""Conservative reconciliation of accepted and candidate dialogue records."""

from collections import Counter, defaultdict


def semantic_group(row):
    identifier = row["id"]
    context = row["context"]
    if identifier.startswith("talk:"):
        # Drop occurrence and ordinal; distinct scenes can share selectors.
        return identifier.rsplit(":", 2)[0]
    if identifier.startswith("skit:"):
        # Match unique text and context inside a scene if commands are reordered.
        return f"skit:{context['skit']}"
    if "name_list" in context:
        return f"db:name.dat:{context['name_list']}"
    if context.get("ordinal_identity"):
        return f"db:{context['table']}:{context['field']}"
    if context.get("native_id_ambiguous"):
        return f"db:{context['table']}:{context['native_id']}"
    return identifier


def group_scenes(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[semantic_group(row)].append(row)
    return groups


def signature(row, serialize):
    context = dict(row["context"])
    if row["id"].startswith("skit:"):
        context.pop("command", None)
    elif context.get("ordinal_identity"):
        context.pop("native_id", None)
    return serialize([row["source"], context, row["references"]])


def reconcile(previous, candidate, serialize):
    """Return native-order rows and a complete, auditable per-entry diff."""
    old_scenes = group_scenes(previous)
    new_scenes = group_scenes(candidate)
    accepted = {}
    matched = set()
    report = []
    for selector, rows in new_scenes.items():
        old = old_scenes.get(selector, [])
        before = [signature(row, serialize) for row in old]
        after = [signature(row, serialize) for row in rows]
        occurrences = {row["id"].rsplit(":", 1)[0] for row in old + rows}
        ambiguous_selector = (
            (selector.startswith("talk:") and len(occurrences) > 1)
            or any(row["context"].get("native_id_ambiguous") for row in old + rows)
        )
        stable_membership = [row["id"] for row in old] == [row["id"] for row in rows]
        if before == after and stable_membership and not ambiguous_selector:
            pairs = zip(old, rows, strict=True)
        elif ambiguous_selector:
            pairs = ()
        else:
            old_counts = Counter(before)
            new_counts = Counter(after)
            by_signature = {
                key: row for key, row in zip(before, old, strict=True)
                if old_counts[key] == 1 and new_counts[key] == 1
            }
            pairs = (
                (by_signature[key], row) for key, row in zip(after, rows, strict=True)
                if key in by_signature
            )
        for prior, current in pairs:
            accepted[current["id"]] = dict(current, ptbr=prior["ptbr"], status=prior["status"])
            matched.add(prior["id"])
            if prior["id"] != current["id"]:
                report.append({"kind": "moved", "before": prior, "after": accepted[current["id"]]})

        unmatched_previous = [row for row in old if row["id"] not in matched]
        unmatched_current = [row for row in rows if row["id"] not in accepted]
        if not ambiguous_selector and len(unmatched_previous) == len(unmatched_current) == 1:
            prior, current = unmatched_previous[0], unmatched_current[0]
            if prior["id"] == current["id"]:
                record = dict(current, ptbr=None, status="pending")
                accepted[current["id"]] = record
                matched.add(prior["id"])
                report.append({"kind": "modified", "before": prior, "after": record})

    for row in previous:
        if row["id"] not in matched:
            report.append({"kind": "removed_or_ambiguous", "before": row})
    for row in candidate:
        if row["id"] not in accepted:
            record = dict(row, ptbr=None, status="pending")
            accepted[row["id"]] = record
            report.append({"kind": "added_or_ambiguous", "after": record})
    return [accepted[row["id"]] for row in candidate], report
