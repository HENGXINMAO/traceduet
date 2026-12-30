"""Produce two entirely synthetic traces using the real MLflow serializer.

Optional fixture builder only. No tracking server, inference or credentials.
"""
import json
from pathlib import Path

from mlflow.entities import Span, Trace, TraceData, TraceInfo, TraceState
from mlflow.entities.trace_location import TraceLocation
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanContext, Status, StatusCode, TraceFlags


def example(serial: bool) -> Trace:
    # Same tools and working time. The second run waits for the first tool.
    d = 245 if serial else 0
    spec = [
        ("research", "AGENT", None, 0, 1100 + d),
        ("plan", "CHAT_MODEL", 1, 40, 210),
        ("gather", "CHAIN", 1, 220, 600 + d),
        ("catalog", "TOOL", 3, 230, 490),
        ("lookup", "RETRIEVER", 4, 260, 435),
        ("reviews", "TOOL", 3, 245 + d, 575 + d),
        ("lookup", "RETRIEVER", 6, 260 + d, 500 + d),
        ("compose", "CHAT_MODEL", 1, 630 + d, 1070 + d),
    ]
    epoch_ms = 1710000000000 + 5000 * int(serial)
    trace_num = 100 + int(serial)
    trace_id = f"tr-{trace_num:032x}"

    def context(i):
        return SpanContext(trace_num, i + 100 * int(serial), False, TraceFlags(1))

    spans = []
    for i, (name, kind, parent, start, stop) in enumerate(spec, 1):
        raw = ReadableSpan(
            name=name,
            context=context(i),
            parent=context(parent) if parent else None,
            start_time=(epoch_ms + start) * 1_000_000,
            end_time=(epoch_ms + stop) * 1_000_000,
            attributes={
                "mlflow.spanType": json.dumps(kind),
                "mlflow.traceRequestId": json.dumps(trace_id),
                "mlflow.spanInputs": json.dumps({"sample": "INPUT_SENTINEL"}),
                "mlflow.spanOutputs": json.dumps("OUTPUT_SENTINEL"),
            },
            status=Status(StatusCode.OK),
        )
        spans.append(Span(raw))
    info = TraceInfo(
        trace_id=trace_id,
        trace_location=TraceLocation.from_experiment_id("0"),
        request_time=epoch_ms,
        execution_duration=1100 + d,
        state=TraceState.OK,
    )
    return Trace(info=info, data=TraceData(spans=spans))


if __name__ == "__main__":
    dest = Path("examples")
    dest.mkdir()
    for serial, name in [(False, "before"), (True, "after")]:
        encoded = example(serial).to_json(pretty=True)
        assert len(Trace.from_json(encoded).data.spans) == 8
        (dest / f"{name}.json").write_text(encoded + "\n", encoding="utf8", newline="\n")
