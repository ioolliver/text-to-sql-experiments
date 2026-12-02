# Text-to-SQL Experiments

Controlled Python experiments on how tools and agent architectures affect
Text-to-SQL accuracy, latency, and cost. This repository supports undergraduate
research at IME-USP.

## Baseline

For each example, the baseline sends one user message containing the natural-language
question and the full database schema to a single LLM. The prompt asks for one SQL
query. Generation uses no tools, examples, schema filtering, execution, or revision.
The provided schema is included verbatim. The runner trims whitespace and removes
a surrounding Markdown code fence when it encloses the entire response.

The first benchmark is [Spider 1.0](https://yale-lily.github.io/spider/), using
the public development split (1,034 examples). The repository also includes a
two-example synthetic SQLite fixture for checking the generation pipeline.

## Setup

Install [uv](https://docs.astral.sh/uv/), then run from the repository root:

```sh
uv sync --locked
```

The project uses Python 3.12. Set `TEXT_TO_SQL_API_KEY` in your environment and
set `TEXT_TO_SQL_BASE_URL` to the provider's API base URL, including any version
prefix and excluding `/chat/completions`. The endpoint must accept Chat Completions
requests with `model`, `messages`, `temperature`, and `max_tokens`. Use a model ID
supported by that endpoint. Keep the API key out of tracked files.

## Run on Spider 1.0

Download the archive linked on the [official Spider 1.0 page](https://yale-lily.github.io/spider/).
Extract it under `data/` so that the split and databases are at
`data/spider_data/dev.json` and
`data/spider_data/database/<db_id>/<db_id>.sqlite`. If your extracted folder has
a different name, rename it or update `dataset.path` in `configs/spider.toml`.

Run a small smoke test, then run the complete development split:

```sh
uv run --locked text-to-sql --config configs/spider.toml --model YOUR_MODEL_ID --limit 3
uv run --locked text-to-sql --config configs/spider.toml --model YOUR_MODEL_ID
```

The adapter reads the native split in file order and assigns zero-based IDs
such as `dev:0000`. It opens each example's SQLite database read-only once per
database to collect every table and view definition, excluding SQLite's
internal objects. The prompt receives the schema as declared in SQLite and
the question. Gold SQL and row contents are excluded. The CLI produces
predictions for offline evaluation.

## Run with on-demand schema inspection

Use `configs/spider-schema-tool.toml` to compare the Spider baseline with one
LLM that can request table definitions. Its initial prompt includes the
question and the names of tables and views in the current database. The
`get_table_schema` tool returns the SQLite definition for a requested name,
including columns and declared constraints. The tool reads from the schema
metadata already loaded by the Spider adapter, with no access to row contents
or execution of generated queries.

The model can answer directly or ask for one or more definitions in a turn.
The default budget is four turns with tools available, followed by one
final turn with tool calls disabled if the model still has not answered.
Keep the model and generation settings fixed for comparison with a baseline.

```sh
uv run --locked --env-file .env text-to-sql \
  --config configs/spider-schema-tool.toml --limit 3 --output runs/spider-schema-tool-smoke
```

Remove `--limit 3` and choose a new output directory for a full run. Use the
same evaluation commands as for the baseline. Each prediction records the
tool arguments and results, calls to the model and tool, elapsed time across
turns, and reported token usage per turn and in aggregate.

## Evaluate a Spider run

Install the evaluation dependencies and check out the pinned upstream scorer:

```sh
uv sync --locked --extra evaluation
mkdir -p data
git clone https://github.com/taoyds/test-suite-sql-eval.git data/test-suite-sql-eval
git -C data/test-suite-sql-eval checkout --detach e97acc546ecbee8fa27fa8dbf025ef61493a876c
```

Download the [official test-suite archive](https://drive.google.com/file/d/1mkCx2GOFIqNesD4y8TDAO1yX1QZORP5w/view)
linked from the upstream evaluator and extract it so SQLite files are at
`data/spider-test-suite/database/<db_id>/*.sqlite`.

```sh
uv run --locked --extra evaluation text-to-sql-eval \
  --run runs/YOUR_RUN --config configs/spider-eval.toml
```

This computes **Test Suite Accuracy** over all SQLite instances found for each
selected database. The wrapper uses the pinned upstream result comparator and
SQL preprocessing, preserves `DISTINCT`, and evaluates the literals predicted
by the model. It uses the annotated gold AST for Spider difficulty. The worker
opens SQLite databases read-only and applies a deadline per SQL statement plus
a subprocess deadline per example.

For a quicker check on the original Spider databases, use
`configs/spider-execution-eval.toml`. That reports **Execution Accuracy** and
requires only the original Spider archive and the upstream scorer checkout.

The command accepts saved full or limited generation runs. It verifies the
split checksum and expected IDs before scoring. Missing records or duplicates
abort evaluation. Recorded generation failures and SQL execution errors count
as incorrect. A gold or evaluator failure withholds the overall accuracy and
returns exit status 1. The per-example report identifies the affected records.

The default output is `runs/YOUR_RUN/evaluation-<metric>/`. It contains
`summary.json` with the score, denominator, difficulty breakdown and database
checksums, and `per_example.jsonl` with one result per ID. Use `--output` with
a new path to evaluate the same run again. Evaluation does not require API
credentials.

## Run the synthetic fixture

Run one fixture example to verify the integration:

```sh
uv run --locked text-to-sql --model YOUR_MODEL_ID --limit 1
```

Run every example in the configured split:

```sh
uv run --locked text-to-sql --config configs/baseline.toml --model YOUR_MODEL_ID
```

## Add a dataset

The dataset configuration selects an adapter with `dataset.format` (defaults
to `jsonl`). The dataset path is relative to the configuration file.

- For prepared data, use `jsonl`. Each UTF-8 line has a unique string `id`,
  a string `question`, and a string `schema` containing the full schema.
- For a new native format, implement a loader in `src/text_to_sql/datasets/`
  and register it in the adapter map. A loader takes a path and returns
  `LoadedDataset` with ordered examples, the SHA-256 of the input, and optional
  per-database schema hashes. Each example supplies `id`, `question`, and
  `schema` as strings, plus an optional string `db_id` for the prediction log.
  Add a configuration that selects the adapter and declares the SQL dialect.
  The baseline uses the same prompt and generation flow for all adapters.

Any configuration can specify `generation.model` to make `--model` optional.

## Monitor a generation run

Generation prints progress to stderr as each example finishes, including the
number remaining, the last example's latency, errors so far, and estimated
API spend to date. The estimate uses the reported input and output token
counts. If some calls omit token counts, the progress line shows how many
could be priced.

The direct Anthropic API has built-in rates for `claude-haiku-5-5`. For another
provider or model, specify your rates in the run's TOML configuration:

```toml
[pricing]
input_usd_per_million = 0.10
output_usd_per_million = 0.50
```

Without known rates the CLI still reports progress and marks the cost as
unavailable.

## Run artifacts

By default, each invocation writes to a new timestamped directory under `runs/`.
Use `--output` to choose a new directory explicitly.

| File | Contents |
| --- | --- |
| `run.json` | Git commit and working tree status, Python version, dataset identity, split, input SHA-256 and schema hashes when available, API endpoint, resolved generation settings and planned example count. |
| `predictions.jsonl` | One record per attempted example with ID, database ID when supplied, exact prompt, raw model text, extracted SQL, returned model ID, usage when available, request latency in milliseconds, finish reason, and error if any. |

Requests are sequential and failures are recorded without retries. A run with
recorded failures exits with status 1. Keep the artifacts with each reported
result. The lockfile, configuration, and dataset digest help reproduce the
procedure. A hosted model can still return different SQL in a new run. The saved
predictions are the inputs for future benchmark-specific evaluation.

Update this README in the same commit as any change to the documented commands,
input format, or experimental protocol.
