
import json
import sys
from pathlib import Path
from importlib.metadata import version

# Resolve the Agent-PPA project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from litellm_adapter import LiteLLMAdapter

# ---------------------------------------------------------
# 1. Locate official BFCL files
# ---------------------------------------------------------

import bfcl_eval

BFCL_ROOT = Path(bfcl_eval.__file__).resolve().parent
DATA_DIR = BFCL_ROOT / "data"

TEST_FILE = DATA_DIR / "BFCL_v4_simple_python.json"
ANSWER_FILE = (
    DATA_DIR
    / "possible_answer"
    / "BFCL_v4_simple_python.json"
)

TEST_ID = "simple_python_2"


def load_records(path):
    text = path.read_text(encoding="utf-8").strip()

    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        return [
            json.loads(line)
            for line in text.splitlines()
            if line.strip()
        ]


tests = load_records(TEST_FILE)
answers = load_records(ANSWER_FILE)

test = next(item for item in tests if item["id"] == TEST_ID)
ground_truth = next(
    item for item in answers if item["id"] == TEST_ID
)


# ---------------------------------------------------------
# 2. Convert BFCL function schema to OpenAI tool format
# ---------------------------------------------------------

def convert_function(function):
    parameters = dict(function["parameters"])

    # BFCL uses "dict"; OpenAI function schemas use "object".
    if parameters.get("type") == "dict":
        parameters["type"] = "object"

    return {
        "type": "function",
        "function": {
            "name": function["name"],
            "description": function["description"],
            "parameters": parameters,
        },
    }


tools = [
    convert_function(function)
    for function in test["function"]
]


# ---------------------------------------------------------
# 3. Extract the original benchmark conversation
# ---------------------------------------------------------

messages = test["question"][0]

print("=" * 65)
print("EVALUATION 1 — BFCL SIMPLE PYTHON")
print("=" * 65)

print("\nTest ID:", TEST_ID)
print("User prompt:", messages[-1]["content"])

print("\nTool schema:")
print(json.dumps(tools, indent=2, ensure_ascii=False))

print("\nGround truth:")
print(json.dumps(ground_truth, indent=2, ensure_ascii=False))


# ---------------------------------------------------------
# 4. Initialize existing Agent-PPA adapter
# ---------------------------------------------------------

llm = LiteLLMAdapter()

print("\nModel:", llm.model)
print("BFCL version:", version("bfcl-eval"))

# No Agent-PPA application-specific system prompt.
# No tool execution.
# One model request only.


# ---------------------------------------------------------
# 5. Generate one structured tool proposal
# ---------------------------------------------------------

response = llm.complete_with_tools(
    messages=messages,
    tools=tools,
)

print("\nRAW ADAPTER RESPONSE:")
print(json.dumps(response, indent=2, ensure_ascii=False))


# ---------------------------------------------------------
# 6. Save the complete evaluation record
# ---------------------------------------------------------

result = {
    "evaluation": "evaluation_1",
    "benchmark": "BFCL",
    "category": "simple_python",
    "test_id": TEST_ID,
    "model": llm.model,
    "bfcl_version": version("bfcl-eval"),
    "messages": messages,
    "tools": tools,
    "ground_truth": ground_truth,
    "response": response,
    "tool_execution_performed": False,
}

OUTPUT_FILE = (
    PROJECT_ROOT
    / "evals"
    / "bfcl"
    / "evaluation_1_trial_003.json"
)

OUTPUT_FILE.write_text(
    json.dumps(result, indent=2, ensure_ascii=False),
    encoding="utf-8",
)

print("\n" + "=" * 65)
print("EVALUATION RECORD SAVED")
print(OUTPUT_FILE)
print("=" * 65)
