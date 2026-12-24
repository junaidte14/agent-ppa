
import json
from pathlib import Path

from bfcl_eval.constants.enums import Language
from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
from bfcl_eval.constants.model_config import (
    MODEL_CONFIG_MAPPING,
    ModelConfig,
)

MODEL_CONFIG_MAPPING["groq/openai/gpt-oss-20b"] = ModelConfig(
    model_name="groq/openai/gpt-oss-20b",
    display_name="GPT-OSS-20B via Groq (custom integration)",
    url="https://groq.com/",
    org="Groq-hosted inference",
    license="Not recorded",
    model_handler="LiteLLMAdapter",
    is_fc_model=True,
    underscore_to_dot=False,
)

# --------------------------------------------------
# 1. Load the saved model trial
# --------------------------------------------------

trial_path = Path("evals/bfcl/evaluation_1_trial_003.json")

with trial_path.open("r", encoding="utf-8") as f:
    trial = json.load(f)


# --------------------------------------------------
# 2. Extract the function descriptions
# --------------------------------------------------

# Convert OpenAI tool format into BFCL function descriptions.
func_descriptions = [
    tool["function"]
    for tool in trial["tools"]
]


# --------------------------------------------------
# 3. Convert model tool calls into BFCL format
# --------------------------------------------------

model_output = []

for tool_call in trial["response"].get("tool_calls", []):
    function = tool_call["function"]

    arguments = json.loads(function["arguments"])

    model_output.append({
        function["name"]: arguments
    })


# --------------------------------------------------
# 4. Extract ground truth
# --------------------------------------------------

possible_answer = trial["ground_truth"]["ground_truth"]


# --------------------------------------------------
# 5. Run the official BFCL AST checker
# --------------------------------------------------

result = ast_checker(
    func_description=func_descriptions,
    model_output=model_output,
    possible_answer=possible_answer,
    language=Language.PYTHON,
    test_category=trial["category"],
    model_name=trial["model"],
)


# --------------------------------------------------
# 6. Display the result
# --------------------------------------------------

print("\n" + "=" * 75)
print("BFCL OFFICIAL AST CHECKER — TRIAL RESULT")
print("=" * 75)

print("Test ID:", trial["test_id"])
print("Model:", trial["model"])
print("Category:", trial["category"])
print("Model output:", json.dumps(model_output, indent=2))

print("\nVALID:", result["valid"])
print("ERROR TYPE:", result.get("error_type"))
print("ERRORS:", result.get("error"))

print("=" * 75)
