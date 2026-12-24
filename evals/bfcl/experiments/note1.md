# Experiment 1 — BFCL Simple Python Baseline

## Milestone 100: Completed

**Configuration**
- Model: `groq/openai/gpt-oss-20b`
- Benchmark: BFCL
- Category: `simple_python`
- BFCL version: `2026.3.23`
- Dataset: `BFCL_v4_simple_python`
- Tool execution: Disabled
- Checker: BFCL AST checker
- Provider-side schema normalization: `float → number`, `tuple → array`, `dict → object`

## Results

| Metric | Result |
|---|---:|
| Evaluated cases | 100 |
| Valid tool calls | 90 |
| Invalid tool calls | 10 |
| Pass rate | 90% |
| Inference attempt records | 147 |

## Failure categories

- Tool-call omission: 3
- Numeric type mismatch: 3
- Enum mismatch: 2
- Missing semantic argument: 1
- Potential ground-truth inconsistency: 1

## Inference observations

- 44 rate-limit records, followed by successful inference.
- 6 schema-related inference errors, followed by successful inference.
- No tool execution occurred.

## Important anomaly

`simple_python_51` is flagged for potential ground-truth inconsistency. The model returned `isothermal=false` despite the ground truth expecting `true`, although the prompt specifies different initial and final temperatures.

The original checker result remains unchanged. This anomaly is documented separately and is not excluded from the reported benchmark score.

## Experimental interpretation

The 90% pass rate measures function-calling correctness under the BFCL checker. It does not measure tool execution safety, authorization, approval enforcement, idempotency, or agent-level recovery.

**Decision:** Freeze the 100-case milestone. Preserve the dataset, model configuration, adapter behavior, normalization policy, and checker rules for the next milestone.