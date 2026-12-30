# TraceDuet · 双轨合奏

**Your agent got 245 ms slower. Neither tool got slower.**

Compare two MLflow agent traces on one timeline and see how much of the difference comes from the spans themselves, lost overlap or child calls extending outside their parents. One Python command produces a JSON diff for CI and an interactive HTML report for a human. No server or third-party runtime packages.

**[Download the offline demo](https://github.com/HENGXINMAO/traceduet/raw/refs/heads/main/demo.html)** · [Try the CLI](#try-it) · [Use your own traces](#bring-two-traces)

![The gather span lost 245 milliseconds of overlap between two tool calls](preview.png)

In the included synthetic pair, **catalog** takes 260 ms and **reviews** takes 330 ms on both runs. The second run starts reviews after catalog finishes. Select **gather** to see overlap drop from 245 ms to zero. Select **Contributors** to isolate the single row that accounts for the difference.

**双轨合奏** 把两次 Agent 执行排在同一时间轴上。示例中两个工具各自耗时没变，但并行调用变成了串行，整次请求慢了 245 毫秒。浏览器打开 `demo.html` 即可查看。比较自己的文件时默认隐藏调用名称，报告不包含提示词或工具返回值。

## Try it

Use Python 3.10 or newer. From the repository root, run

```sh
python traceduet.py --demo --html report.html
python -m unittest -q
```

Open `report.html` in a browser. The blue bars are the reference run and the orange bars are the candidate. Each trace starts at its own root. Click a row to inspect timing, jump to its parent, or search by call name or span type. The embedded [demo](demo.html) uses fictional inputs and an actual MLflow serializer.

## Bring two traces

Export each completed [MLflow Trace](https://mlflow.org/docs/latest/api_reference/python_api/mlflow.entities.html) as one UTF-8 JSON file. Given a Python `Trace` object, use `Path("run-a.json").write_text(trace.to_json(), encoding="utf8")` with `pathlib.Path`. Keep the raw files private.

```sh
python traceduet.py run-a.json run-b.json --html review.html > review.json
python traceduet.py run-a.json run-b.json --max-delta-ms 100 --fail-new-errors
```

- **Default output** is one JSON object on stdout. Times are integer nanoseconds. The HTML shows rounded relative times. Choose a fresh HTML path for each run.
- **CI** returns 0 when checks pass, 2 for a failed gate, and 1 for invalid trace data or file errors. Argument parser errors also exit 2. Check `failed_gates` in the JSON to distinguish a regression. An increase exactly equal to the budget passes.
- **Privacy** uses consistent aliases across the two inputs unless you opt into `--names` or run the named demo. Payloads, status messages, events, IDs, absolute timestamps, tags and arbitrary attributes are excluded from reports. A limited set of span types is retained. Review structure and relative timings before sharing. This is not a guarantee of anonymity.

## Why impact adds up

A parent's wall time already contains work from its children. Adding every wall delta can count the same delay several times.

For each parent, clip the direct children's intervals to the parent. Compute their union with a sorted sweep. Let **own** be the uncovered part of the parent, **overlap** the sum of clipped durations minus their union, and **outside** the child time removed during clipping. A leaf's entire duration is own time.

```text
root wall = sum(own) − sum(overlap) − sum(outside)
row impact = change in own − change in overlap − change in outside
```

Child durations cancel when you sum over the whole tree. The CLI verifies both the component totals and the sum of row impacts against the exact root delta. This is elapsed-time accounting. It does not prove a scheduling cause, measure CPU usage or infer a critical path. Outside time can indicate clock skew or legitimate asynchronous work.

## Pairing and limits

- Within matched parents, pair by normalized type, exact name and occurrence in start-time order. Ties keep input order. New children follow reference children. An added error or a paired span newly marked ERROR counts toward `--fail-new-errors`.
- Inserted retries can change the pairing of later calls with identical names. A renamed parent produces removed and added subtrees. Unknown types collapse to OTHER. Totals still balance.
- Each file must contain one tree in `data.spans` with snake_case MLflow fields, unique span IDs, a shared trace ID, start and end times in Unix nanoseconds and exactly one root. Up to 16 MiB, 2,000 spans, depth 64 and 512 characters per name. No live ingestion, OTLP conversion, distributed clock repair or MLflow server.
- [before.json](before.json) and [after.json](after.json) were created with `mlflow-tracing==3.19.0`. To regenerate them, install that optional package in an isolated environment and run `python make_example.py`. It writes to a new `examples` directory and checks both files through `Trace.from_json`. All sample values are synthetic.

## Credit

[MLflow Tracing](https://mlflow.org/docs/latest/genai/tracing/) inspired the nested agent-span waterfall. The upstream project is [MLflow at 73773bf](https://github.com/mlflow/mlflow/tree/73773bf17381723e1b1d86509a57cdcdab63c9c8) ([Apache 2.0](https://github.com/mlflow/mlflow/blob/73773bf17381723e1b1d86509a57cdcdab63c9c8/LICENSE.txt)). TraceDuet is an independent implementation of the trace-viewing workflow with its own pairing, accounting and CI checks. No upstream code or UI assets are bundled. No official affiliation.

[MIT](LICENSE) · HENGXINMAO
