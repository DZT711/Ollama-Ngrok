"""Read-only pilot replay. Use a private complete Default view response, never credentials."""
import json
import re
import sys
from pathlib import Path

SHA = "https://github.com/DZT711/Ollama-Ngrok/commit/a6486b6722542ef5c6b7b5a37cec93ced0610da8".rsplit("/", 1)[1]
CHECKPOINT = 36
P04_SHA = "local git:0fdedf156ce94efe2a8d2bd830138cf263d9f6f7".split(":")[1]
LOCAL_SHA = "local git:3986fd56cabe801e344ef54357992ec9766e65c2".split(":")[1]
PILOT_RULES = {1, 4, 5, 12, 30, 33, 35}
CASES = [
    ("ngrok public forwarding", {5}),
    ("endpoint serving playground", {1}),
    ("GPU inference verified", {9, 15}),
    ("ownership conflicts foreign", {6}),
    ("failed inventory readiness", {7, 8}),
    ("approved architecture optional", {1, 12}),
]


def complete_pages(fetch, fallback):
    """Replay the read protocol with injected page readers. Never accept a partial inventory."""
    for reader in (fetch, fallback):
        cursor, seen, items = None, set(), []
        try:
            while True:
                page = reader(cursor)
                items.extend(page["results"])
                if not page["has_more"]:
                    return items
                cursor = page.get("next_cursor")
                if not cursor or cursor in seen:
                    raise ValueError("missing or circular cursor")
                seen.add(cursor)
        except (ConnectionError, KeyError, ValueError):
            continue  # Start over, without merging inconsistent snapshots.
    raise ValueError("authority inventory unavailable")


def applicability(r):
    # Historical evaluation at the pinned checkout. Only reviewed scopes are recognized.
    if r.get("Applicability") not in {
        "Every Ollama-Ngrok task involving investigation, implementation, testing, review, deployment, or milestone reporting",
        "Approved P0–P4 roadmap", "Every project task", "Every memory operation",
        "P0.1 local runtime", "P0.2 local runtime", "P0.5 local evaluation", "Inventory discrepancy troubleshooting only",
    }:
        return "unknown"
    expected = LOCAL_SHA if r["Topic Key"] == "state.p05" else SHA
    if (r["Milestone"] not in {"P0", "P0.1", "Cross-cutting"}
            or r.get("Branch") not in {None, "", "implementation/p0.1-runtime"}
            or r.get("Git SHA") not in {None, "", expected}):
        return "outside"
    if r["Applicability"] in {"P0.1 local runtime", "P0.2 local runtime", "P0.5 local evaluation"} and r["Evidence"] == "VERIFIED":
        if r.get("Git SHA") != expected or not r.get("Branch"):
            return "unknown"
    return "matched"


def eligible(r):
    return (applicability(r) == "matched" and r["Lifecycle"] == "Active"
            and r["Evidence"] in {"DECIDED", "VERIFIED"} and r["Source"]
            and r["Evidence references"] and r["Verification scope"]
            and r.get("date:Last verified:start")
            and (r.get("date:Review due:start") or "9999") > "2026-12-14"
            and not r.get("Conflicts with") and not r.get("invalidated"))


def retrieve(rows, query, budget=5, modules=None, depth=2, cap=8, chars=6000):
    required = {i for i, r in rows.items() if r["Lifecycle"] == "Active"
                and (r["Evidence"] == "DECIDED" or r["Memory type"] == "Rules and Constraints")
                and applicability(r) != "outside"}
    retired = {url for r in rows.values() if r["Lifecycle"] == "Active"
               for url in json.loads(r.get("Supersedes") or "[]")}
    valid = {i: r for i, r in rows.items() if eligible(r) and r["url"] not in retired}
    keys = [r["Topic Key"] for r in valid.values()]
    if (len(keys) != len(set(keys)) or not PILOT_RULES <= required
            or not (required | {CHECKPOINT}) <= valid.keys()):
        raise ValueError("ambiguous topic or missing mandatory authority")
    selected = required | {CHECKPOINT}
    words = set(query.lower().split())
    scores = {}
    for i, r in valid.items():
        if i in selected or (modules and r["Module"] not in modules):
            continue
        body = (r["Title"] + " " + r["Summary"]).lower()
        matches = len(words & set(re.findall(r"\w+", body)))
        if matches:
            scores[i] = (matches, r["Module"].lower() in words, r["Importance"] == "High")
    selected.update(sorted(scores, key=lambda i: (scores[i], -i), reverse=True)[:budget])
    by_url = {r["url"]: i for i, r in valid.items()}
    queue = [(i, 0) for i in sorted(selected)]
    for i, level in queue:
        for url in json.loads(valid[i].get("Dependencies") or "[]"):
            j = by_url.get(url)
            if j in selected:
                continue
            if j is None or level >= depth or cap <= 0:
                raise ValueError("unresolved dependency")
            selected.add(j)
            queue.append((j, level+1))
            cap -= 1
    context = "\n".join(f"{i} {valid[i]['Evidence']} {valid[i]['Summary']}" for i in sorted(selected))
    if len(context) > chars:
        raise ValueError("overflow requires a narrower scope")
    return selected, len(context)


def sync_action(items, target, previous_edit):
    # Model a retry after uncertain writes. No MCP writes in this fixture.
    same = [r for r in items if r["Topic Key"] == target["Topic Key"]
            and r["Revision"] == target["Revision"]]
    if not same:
        return "create" if previous_edit is None else "reconcile"
    if len(same) != 1:
        return "reconcile"
    row = same[0]
    if row == target:
        return "confirmed"
    return "reconcile"  # Same timestamp cannot prove identical content.


def blocked(rows, **limits):
    try:
        retrieve(rows, "GPU", **limits)
    except ValueError:
        return
    raise AssertionError("expected fail-closed result")


def main(data):
    assert not data["has_more"]
    rows = {int(r["Memory ID"]): r for r in data["results"]}
    assert len(rows) == len(data["results"])
    assert len({r["url"] for r in rows.values()}) == len(rows)
    assert len({(r["Topic Key"], r["Revision"]) for r in rows.values()}) == len(rows)
    state = rows[CHECKPOINT]
    assert state["Topic Key"] == "state.p05" and state["Revision"] == 3
    assert rows[16]["Lifecycle"] == "Superseded"
    assert rows[17]["Topic Key"] == "state.p02" and rows[17]["Lifecycle"] == "Superseded"
    assert rows[18]["Topic Key"] == "state.p03" and rows[18]["Lifecycle"] == "Superseded"
    assert rows[18]["url"] in json.loads(rows[24]["Supersedes"])
    for old, new in ((24, 28), (25, 27)):
        assert rows[old]["Lifecycle"] == "Superseded"
        assert rows[new]["Lifecycle"] == "Superseded"
        assert rows[old]["url"] in json.loads(rows[new]["Supersedes"])
        assert rows[new]["Topic Key"] == rows[old]["Topic Key"]
        assert rows[new]["Revision"] == rows[old]["Revision"] + 1
        assert rows[new]["Git SHA"] == P04_SHA
        assert "49862863705" in rows[new]["Evidence references"]
    assert rows[27]["url"] in json.loads(rows[28]["Related memories"])
    assert rows[28]["url"] in json.loads(rows[31]["Supersedes"])
    assert rows[31]["Lifecycle"] == "Superseded" and rows[31]["Topic Key"] == state["Topic Key"]
    assert rows[31]["url"] in json.loads(rows[32]["Supersedes"])
    assert rows[32]["Lifecycle"] == "Superseded" and rows[32]["url"] in json.loads(state["Supersedes"])
    assert "51395684746" in state["Evidence references"]
    assert "51392950914" in rows[32]["Evidence references"]
    assert rows[27]["url"] in json.loads(rows[29]["Supersedes"])
    assert rows[29]["Lifecycle"] == "Active" and "50942597788" in rows[29]["Evidence references"]
    assert rows[29]["Git SHA"].startswith("dc13b5d") and rows[29]["Revision"] == 3
    for i in (26, 29, 30):
        assert rows[i]["url"] in json.loads(state["Related memories"])
        assert rows[i]["Lifecycle"] == "Active"
    assert rows[17]["url"] in json.loads(rows[18]["Supersedes"])
    assert rows[23]["url"] in json.loads(state["Related memories"])
    assert rows[23]["Lifecycle"] == "Active" and "49857800905" in rows[23]["Evidence references"]
    for i in (20, 21, 22):
        assert rows[i]["Lifecycle"] == "Superseded"
        assert rows[i]["url"] in json.loads(rows[i+1]["Supersedes"])
    assert rows[16]["url"] in json.loads(rows[17]["Supersedes"])
    assert "49785087773" in rows[18]["Evidence references"]
    assert rows[16]["Topic Key"] == rows[2]["Topic Key"] == "state.p01"
    assert rows[16]["Revision"] == 2 and state["Git SHA"] == LOCAL_SHA
    assert rows[2]["Lifecycle"] == "Superseded"
    assert rows[2]["url"] in json.loads(rows[16]["Supersedes"])
    assert 2 not in retrieve(rows, "checkpoint")[0]
    assert rows[10]["Lifecycle"] == "Superseded"
    assert rows[10]["url"] in json.loads(rows[15]["Supersedes"])
    assert rows[15]["Topic Key"] == rows[10]["Topic Key"] == "verification.limits"
    assert rows[15]["Revision"] == 2 and rows[15]["Git SHA"] == SHA
    assert "49280746678" in rows[15]["Evidence references"]
    assert 10 not in retrieve(rows, "hosted CI")[0]
    assert {9, 15} <= retrieve(rows, "hosted CI")[0]
    assert "GPU" in rows[15]["Summary"] and "unverified" in rows[15]["Summary"]
    assert rows[3]["url"] in json.loads(rows[5]["Supersedes"])
    assert rows[3]["Lifecycle"] == "Superseded"
    assert rows[11]["Evidence"] == "ASSUMED" and rows[13]["Evidence"] == "PROPOSED"
    assert rows[9]["Git SHA"] == SHA and rows[9]["Backend"] == "Ollama 0.40.22"
    assert "test_delayed_readiness" in rows[8]["Evidence references"].replace(chr(92), "")
    counts = []
    supporting = relevant = 0
    scopes = [{"Server"}, {"Platform"}, {"Evaluation"}, {"Lifecycle"},
              {"Lifecycle", "Playground"}, {"Memory", "Platform"}]
    initial = [retrieve(rows, query) for query, _ in CASES]
    print("Without module filter", sum(len(ids - PILOT_RULES - {CHECKPOINT}) for ids, _ in initial),
          "support occurrences, mean chars", sum(n for _, n in initial) / len(initial))
    for (query, needed), modules in zip(CASES, scopes):
        ids, size = retrieve(rows, query, modules=modules)
        assert needed <= ids and not ids & {3, 11, 13}
        optional = ids - PILOT_RULES - {CHECKPOINT}
        supporting += len(optional)
        relevant += len(optional & needed)
        counts.append(size)
        print(query, sorted(ids), size)
    assert rows[13]["Lifecycle"] == "Needs review"  # Contrast only, never operational.
    for field, value in [('Lifecycle', 'Superseded'), ('Evidence', 'DISPROVEN'),
                         ('Branch', 'other'), ('Git SHA', 'other'), ('invalidated', True),
                         ('date:Review due:start', '2026-12-01'), ('Evidence references', '')]:
        changed = {**rows, 7: {**rows[7], field: value}}
        assert 7 not in retrieve(changed, "inventory")[0]
    blocked({**rows, 999: rows[5]})
    blocked({**rows, 4: {**rows[4], "Applicability": ""}})
    blocked({**rows, CHECKPOINT: {**rows[CHECKPOINT], "Git SHA": ""}})
    assert 7 not in retrieve({**rows, 7: {**rows[7], "Applicability": "unknown"}}, "inventory")[0]
    # A new mandatory rule on a later page must survive budget zero.
    extra = {**rows[4], "Topic Key": "synthetic.rule", "Memory ID": "900", "url": "fixture:900"}
    pages = {None: dict(results=list(rows.values()) + [rows[7]] * 60, has_more=True, next_cursor="b"),
             "b": dict(results=[extra], has_more=False)}
    def quota(_):
        raise ConnectionError("quota exhausted")
    for first in (pages.get, quota):
        result = complete_pages(first, pages.get)
        assert 900 in retrieve({int(r["Memory ID"]): r for r in result}, "", budget=0)[0]
    try:
        complete_pages(lambda _: pages[None], quota)
    except ValueError:
        pass
    else:
        raise AssertionError("incomplete authority accepted")
    blocked({**rows, 5: {**rows[5], 'Conflicts with': 'open'}})
    blocked(rows, chars=10)
    blocked(rows, cap=0)
    cyclic = {**rows, 9: {**rows[9], 'Dependencies': json.dumps([rows[15]['url']])}}
    assert {9, 15} <= retrieve(cyclic, "GPU", budget=1)[0]
    assert not retrieve(rows, "inventory", budget=0)[0] - PILOT_RULES - {CHECKPOINT}
    for row in rows.values():
        assert sync_action(list(rows.values()), row, None) == "confirmed"
    old = rows[6]
    edited = dict(old, Edited="later", Summary="concurrent change")
    assert sync_action([edited], old, old["Edited"]) == "reconcile"
    assert sync_action([dict(old, Summary="drift")], old, old["Edited"]) == "reconcile"
    assert sync_action([], old, old["Edited"]) == "reconcile"
    assert sync_action([old], old, None) == "confirmed"
    print("Supporting matches", relevant, "/", supporting)
    print("Mean summary characters", sum(counts) / len(counts))


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[1]).read_text()))
