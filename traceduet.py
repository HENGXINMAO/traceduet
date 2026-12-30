"""Offline structural latency comparison for two MLflow Trace.to_json() files."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
NS = 1_000_000
MAX_BYTES = 16 * 1024 * 1024
KINDS = set("AGENT CHAIN LLM CHAT_MODEL RETRIEVER TOOL RERANKER PARSER "
            "EMBEDDING MEMORY GUARDRAIL EVALUATOR WORKFLOW PREDICT_FUNC".split())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def timestamp(raw):
    if isinstance(raw, str) and raw.isascii() and raw.isdigit() and len(raw) <= 20:
        raw = int(raw)
    require(type(raw) is int and 0 <= raw < 2**64, "Expected a Unix nanosecond timestamp")
    return raw


def kind_of(attrs):
    require(isinstance(attrs, dict), "Invalid span attributes")
    kind = attrs.get("mlflow.spanType")
    if isinstance(kind, str) and kind.startswith('"'):
        try:
            kind = json.loads(kind)
        except ValueError:
            return "OTHER"
    return kind if isinstance(kind, str) and kind in KINDS else "OTHER"


def partition(start, end, intervals):
    """Partition a parent's elapsed time, accounting for overlapping children once."""
    cursor = start
    covered = work = outside = 0
    for a, b in sorted(intervals):
        left, right = max(start, a), min(end, b)
        inside = max(0, right - left)
        outside += b - a - inside
        work += inside
        if inside:
            covered += max(0, right - max(left, cursor))
            cursor = max(cursor, right)
    return end - start - covered, work - covered, outside


@dataclass
class Call:
    name: str
    kind: str
    start: int
    end: int
    status: str
    children: list[Call] = field(default_factory=list)

    def metrics(self, origin):
        own, overlap, outside = partition(
            self.start, self.end, ((s.start, s.end) for s in self.children)
        )
        return dict(start=self.start - origin, wall=self.end - self.start,
                    own=own, overlap=overlap, outside=outside, status=self.status)


def tree(doc):
    require(isinstance(doc, dict) and isinstance(doc.get("data"), dict),
            "Expected an MLflow trace with data.spans")
    raw = doc["data"].get("spans")
    require(isinstance(raw, list) and 1 <= len(raw) <= 2000, "Expected 1–2000 spans")
    calls, parents, traces = {}, {}, set()
    for s in raw:
        require(isinstance(s, dict), "Invalid span")
        key, parent, tid = s.get("span_id"), s.get("parent_span_id"), s.get("trace_id")
        require(isinstance(key, str) and key and key not in calls, "Invalid or duplicate span ID")
        require(parent is None or isinstance(parent, str), "Invalid parent ID")
        require(isinstance(tid, str) and tid, "Missing trace ID")
        traces.add(tid)
        name = s.get("name")
        require(isinstance(name, str) and 0 < len(name) <= 512, "Missing or oversized name")
        require(not any(0xD800 <= ord(c) <= 0xDFFF for c in name), "Invalid Unicode in name")
        a, b = timestamp(s.get("start_time_unix_nano")), timestamp(s.get("end_time_unix_nano"))
        require(b >= a, "Negative span duration")
        status = s.get("status", {})
        require(isinstance(status, dict), "Invalid status")
        code = status.get("code")
        label = {"STATUS_CODE_OK": "OK", "STATUS_CODE_ERROR": "ERROR"}.get(
            code if isinstance(code, str) else "", "UNSET"
        )
        calls[key] = Call(name, kind_of(s.get("attributes", {})), a, b, label)
        parents[key] = parent
    require(len(traces) == 1, "Mixed traces")
    roots = []
    for key, parent in parents.items():
        if not parent:
            roots.append(calls[key])
        else:
            require(parent in calls, "Missing parent span")
            calls[parent].children.append(calls[key])
    require(len(roots) == 1, "Expected exactly one root")
    pending = [(roots[0], 0)]
    count = 0
    while pending:
        call, depth = pending.pop()
        require(depth <= 64, "Trace depth exceeds 64")
        count += 1
        call.children.sort(key=lambda s: s.start)
        pending.extend((c, depth + 1) for c in call.children)
    require(count == len(calls), "Disconnected cycle in span tree")
    return roots[0]


def numbered(siblings):
    counts, result = Counter(), {}
    for call in siblings:
        key = (call.kind, call.name)
        counts[key] += 1
        result[(*key, counts[key])] = call
    return result


def compare(before, after, *, names=False):
    a, b = tree(before), tree(after)
    rows, aliases = [], {}
    totals = {side: Counter() for side in ("before", "after")}

    def walk(old, new, depth, parent):
        left, right = numbered(old), numbered(new)
        # Keep the reference order. Newly added children follow their matched siblings.
        for key in dict.fromkeys([*left, *right]):
            kind, name, ordinal = key
            alias = aliases.setdefault((kind, name), f"Call {len(aliases)+1:02d}")
            row = dict(label=name if names else alias, kind=kind, ordinal=ordinal,
                       depth=depth, parent=parent, before=None, after=None)
            for side, span, origin in (("before", left.get(key), a.start),
                                       ("after", right.get(key), b.start)):
                if span:
                    item = span.metrics(origin)
                    row[side] = item
                    totals[side].update({k: item[k] for k in ("own", "overlap", "outside")})
            prev, curr = row["before"] or {}, row["after"] or {}
            row["delta"] = curr.get("wall", 0) - prev.get("wall", 0)
            row["new_error"] = curr.get("status") == "ERROR" and prev.get("status") != "ERROR"
            row["change"] = "added" if not prev else "removed" if not curr else "paired"
            # Each row gets an additive contribution. Wall deltas alone double-count ancestors.
            def net(item):
                return item.get("own", 0) - item.get("overlap", 0) - item.get("outside", 0)
            row["contribution"] = net(curr) - net(prev)
            number = len(rows)
            rows.append(row)
            walk(left[key].children if prev else [], right[key].children if curr else [],
                 depth + 1, number)

    walk([a], [b], 0, None)
    old, new = totals["before"], totals["after"]
    old["wall"], new["wall"] = a.end - a.start, b.end - b.start
    delta = new["wall"] - old["wall"]
    parts = dict(own=new["own"] - old["own"], overlap=old["overlap"] - new["overlap"],
                 outside=old["outside"] - new["outside"])
    if sum(parts.values()) != delta or sum(r["contribution"] for r in rows) != delta:
        raise RuntimeError("Unbalanced latency ledger")
    return dict(schema="traceduet/1", unit="ns", names=names, totals=totals,
                delta=delta, parts=parts, new_errors=sum(r["new_error"] for r in rows), rows=rows)


def read(path):
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "Trace exceeds 16 MiB")
    return json.loads(data.decode("utf-8-sig"))


def render(report):
    template = (HERE / "viewer.html").read_text(encoding="utf8")
    payload = json.dumps(report, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("/*STYLE*/", (HERE / "viewer.css").read_text(encoding="utf8"), 1).replace(
        "/*SCRIPT*/", (HERE / "viewer.js").read_text(encoding="utf8"), 1
    ).replace("/*REPORT*/", payload, 1)


def run(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("paths", nargs="*", type=Path, help="Before and after MLflow trace JSON files")
    cli.add_argument("--demo", action="store_true", help="Use the two public example files with names")
    cli.add_argument("--names", action="store_true", help="Expose raw span names in the report")
    cli.add_argument("--html", type=Path, help="Also create a new standalone HTML file")
    cli.add_argument("--max-delta-ms", type=int, help="Exit 2 when the increase exceeds this budget")
    cli.add_argument("--fail-new-errors", action="store_true", help="Exit 2 for a new error span")
    args = cli.parse_args(argv)
    if args.demo:
        if args.paths:
            cli.error("--demo takes no paths")
        args.paths = [HERE / "before.json", HERE / "after.json"]
    if len(args.paths) != 2:
        cli.error("Supply two trace paths or --demo")
    if args.max_delta_ms is not None and args.max_delta_ms < 0:
        cli.error("Budget must be nonnegative")
    try:
        report = compare(*map(read, args.paths), names=args.names or args.demo)
        failed = []
        if args.max_delta_ms is not None and report["delta"] > args.max_delta_ms * NS:
            failed.append("latency")
        if args.fail_new_errors and report["new_errors"]:
            failed.append("new_errors")
        report["failed_gates"] = failed
        if args.html:
            page = render(report)
            with args.html.open("x", encoding="utf8", newline="\n") as output:
                output.write(page)
        print(json.dumps(report, ensure_ascii=True))
        return 2 if failed else 0
    except (OSError, ValueError, RecursionError) as exc:
        print(f"TraceDuet: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run())
