
# =============================================================================
# EXPERIMENT 1 — BFCL SIMPLE PYTHON
# Resumable batch evaluation through Agent-PPA LiteLLMAdapter
# =============================================================================

# =============================================================================
# CONFIGURATION — KEEP ALL EXPERIMENT SETTINGS HERE
# =============================================================================

# Model
MODEL_NAME = "groq/openai/gpt-oss-20b"
TEMPERATURE = None
MAX_TOKENS = None

# Evaluation
EVALUATION_NAME = "evaluation_1"
BENCHMARK = "BFCL"
CATEGORY = "simple_python"

# Cumulative milestones
MILESTONES = [10, 20, 50, 100, 200, 400]
TARGET_MILESTONE = 400

# Adapter retries
ADAPTER_RETRIES = 2

# Outer rate-limit retries (in addition to adapter retries)
MAX_RATE_LIMIT_RETRIES = 5
INITIAL_BACKOFF_SECONDS = 5
MAX_BACKOFF_SECONDS = 120

# Persistence
RESULTS_FILENAME = "bfcl_simple_python_results.jsonl"
CHECKPOINT_EVERY = 1

# Existing individual trials to import
IMPORT_EXISTING_TRIALS = [
    "evaluation_1_trial_001.json",
    "evaluation_1_trial_002.json",
    "evaluation_1_trial_003.json",
]

# Execution policy
EXECUTE_TOOLS = False
STOP_ON_RATE_LIMIT_EXHAUSTION = True

# =============================================================================
# IMPORTS
# =============================================================================

import json
import sys
import time
from copy import deepcopy
from pathlib import Path
from importlib.metadata import version

# Resolve project root before importing project modules.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import bfcl_eval

from litellm_adapter import LiteLLMAdapter
from llm_interface import LLMRateLimitError

from bfcl_eval.constants.enums import Language
from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
from bfcl_eval.constants.model_config import (
    MODEL_CONFIG_MAPPING,
    ModelConfig,
)

# =============================================================================
# BFCL MODEL REGISTRATION
# =============================================================================

MODEL_CONFIG_MAPPING[MODEL_NAME] = ModelConfig(
    model_name=MODEL_NAME,
    display_name="GPT-OSS-20B via Groq (custom integration)",
    url="https://groq.com/",
    org="Groq-hosted inference",
    license="Not recorded",
    model_handler="LiteLLMAdapter",
    is_fc_model=True,
    underscore_to_dot=False,
)


def normalize_schema_for_provider(value):
    """
    Normalize BFCL Python-oriented schema aliases for provider compatibility.

    The original BFCL schema is never modified.
    """

    normalized = deepcopy(value)

    type_aliases = {
        "float": "number",
        "tuple": "array",
        "dict": "object",
    }

    def visit(node):
        if isinstance(node, dict):

            # "any" means unrestricted.
            # JSON Schema represents this by omitting the type restriction.
            if node.get("type") == "any":
                node.pop("type")

            elif isinstance(node.get("type"), str):
                node["type"] = type_aliases.get(
                    node["type"],
                    node["type"]
                )

            for child in node.values():
                visit(child)

        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(normalized)

    return normalized

# =============================================================================
# PATHS
# =============================================================================

BFCL_ROOT = Path(bfcl_eval.__file__).resolve().parent
DATA_DIR = BFCL_ROOT / "data"

TEST_FILE = DATA_DIR / "BFCL_v4_simple_python.json"
ANSWER_FILE = DATA_DIR / "possible_answer" / "BFCL_v4_simple_python.json"

EVALUATION_DIR = PROJECT_ROOT / "evals" / "bfcl"
RESULTS_FILE = EVALUATION_DIR / RESULTS_FILENAME


# =============================================================================
# GENERAL UTILITIES
# =============================================================================

def load_records(path):
    """Load JSON array, JSON object, or JSONL."""

    if not path.exists():
        raise FileNotFoundError(path)

    content = path.read_text(encoding="utf-8").strip()

    if not content:
        raise ValueError(f"Empty file: {path}")

    try:
        data = json.loads(content)
        return data if isinstance(data, list) else [data]

    except json.JSONDecodeError:
        return [
            json.loads(line)
            for line in content.splitlines()
            if line.strip()
        ]


def read_jsonl(path):
    """Read append-only JSONL results."""

    if not path.exists():
        return []

    records = []

    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSONL at line {line_number}: {exc}"
                ) from exc

    return records


def append_jsonl(path, record):
    """Append and immediately flush one record."""

    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
        file.flush()


# =============================================================================
# STEP 1 — DATASET INTEGRITY
# =============================================================================

def validate_dataset(tests, answers):

    test_ids = [x["id"] for x in tests]
    answer_ids = [x["id"] for x in answers]

    if len(test_ids) != len(set(test_ids)):
        raise ValueError("Duplicate test IDs.")

    if len(answer_ids) != len(set(answer_ids)):
        raise ValueError("Duplicate ground-truth IDs.")

    if set(test_ids) != set(answer_ids):
        raise ValueError("Test and ground-truth IDs do not match.")

    return True


def validate_existing_trials():

    for filename in IMPORT_EXISTING_TRIALS:

        path = EVALUATION_DIR / filename

        if not path.exists():
            raise FileNotFoundError(path)

        trial = load_records(path)

        if len(trial) != 1:
            raise ValueError(f"Unexpected records in {filename}")

        trial = trial[0]
        test_id = trial["test_id"]

        if test_id not in test_by_id:
            raise ValueError(f"Unknown trial ID: {test_id}")

        if trial["model"] != MODEL_NAME:
            raise ValueError(f"Model mismatch in {filename}")

        if trial["ground_truth"]["id"] != test_id:
            raise ValueError(f"Ground-truth mismatch in {filename}")

        print(f"  VERIFIED: {filename} -> {test_id}")


# =============================================================================
# STEP 2 — BFCL SCHEMA CONVERSION
# =============================================================================

def normalize_parameter_schema(parameters):
    """
    Convert BFCL's dictionary-style root schema into JSON Schema.

    Preserve nested properties and constraints.
    """

    if not isinstance(parameters, dict):
        raise TypeError(
            f"Expected parameter schema dictionary, got {type(parameters)}"
        )

    result = dict(parameters)

    if result.get("type") == "dict":
        result["type"] = "object"

    return result


def convert_function(function):
    """Convert one BFCL function definition to OpenAI tool format."""

    if not isinstance(function, dict):
        raise TypeError(
            f"Expected function definition dictionary, got {function!r}"
        )

    if "name" not in function:
        raise ValueError(f"Function has no name: {function}")

    parameters = function.get("parameters")

    if parameters is None:
        parameters = {
            "type": "object",
            "properties": {},
        }

    parameters = normalize_parameter_schema(parameters)

    return {
        "type": "function",
        "function": {
            "name": function["name"],
            "description": function.get("description", ""),
            "parameters": parameters,
        },
    }



def build_messages(test):
    """
    Normalize BFCL question structures into a list of messages.

    Supports:
      - A single message dictionary
      - A list of message dictionaries
      - Nested lists of message dictionaries
    """

    question = test.get("question")

    if isinstance(question, dict):
        question = [question]

    if not isinstance(question, list) or not question:
        raise ValueError(
            f"Unsupported question structure for {test['id']}: {question!r}"
        )

    # Flatten nested lists while preserving message order.
    flattened = []

    def flatten(items):
        for item in items:
            if isinstance(item, list):
                flatten(item)
            elif isinstance(item, dict):
                flattened.append(item)
            else:
                raise TypeError(
                    f"Invalid question element in {test['id']}: {item!r}"
                )

    flatten(question)

    messages = []

    for item in flattened:

        if "role" not in item or "content" not in item:
            raise ValueError(
                f"Question message missing role/content: {item!r}"
            )

        messages.append({
            "role": item["role"],
            "content": item["content"],
        })

    if not messages:
        raise ValueError(
            f"No messages extracted for {test['id']}"
        )

    return messages


def build_tools(test):
    """Convert the functions attached to one BFCL test."""

    functions = test.get("function")

    if not isinstance(functions, list) or not functions:
        raise ValueError(
            f"No function definitions found for {test['id']}. "
            "Inspect the BFCL record structure before inference."
        )

    return [convert_function(function) for function in functions]


# =============================================================================
# STEP 3 — BFCL CHECKER
# =============================================================================

def convert_response_to_model_output(response):

    model_output = []

    for tool_call in response.get("tool_calls", []):

        function = tool_call["function"]
        raw_arguments = function["arguments"]

        arguments = (
            json.loads(raw_arguments)
            if isinstance(raw_arguments, str)
            else raw_arguments
        )

        model_output.append({
            function["name"]: arguments
        })

    return model_output


def validate_response(response, tools, ground_truth):

    model_output = convert_response_to_model_output(response)

    checker_result = ast_checker(
        func_description=[
            tool["function"] for tool in tools
        ],
        model_output=model_output,
        possible_answer=ground_truth["ground_truth"],
        language=Language.PYTHON,
        test_category=CATEGORY,
        model_name=MODEL_NAME,
    )

    return {
        "model_output": model_output,
        "checker_valid": checker_result["valid"],
        "checker_error_type": checker_result.get("error_type"),
        "checker_errors": checker_result.get("error"),
    }


def validate_trial(trial):

    return validate_response(
        response=trial["response"],
        tools=trial["tools"],
        ground_truth=trial["ground_truth"],
    )


# =============================================================================
# STEP 4 — RESULTS FILE INITIALIZATION
# =============================================================================

def initialize_results():

    records = read_jsonl(RESULTS_FILE)

    metadata_records = [
        x for x in records
        if x.get("record_type") == "metadata"
    ]

    if len(metadata_records) > 1:
        raise ValueError("Multiple metadata records found.")

    if not metadata_records:

        metadata = {
            "record_type": "metadata",
            "evaluation": EVALUATION_NAME,
            "benchmark": BENCHMARK,
            "category": CATEGORY,
            "model": MODEL_NAME,
            "bfcl_version": version("bfcl-eval"),
            "adapter": "Agent-PPA LiteLLMAdapter",
            "adapter_retries": ADAPTER_RETRIES,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "tool_execution_performed": EXECUTE_TOOLS,
            "dataset_size": len(tests),
            "milestones": MILESTONES,
        }

        append_jsonl(RESULTS_FILE, metadata)

        print("Created results metadata.")

    return records


# =============================================================================
# STEP 5 — IMPORT EXISTING TRIALS
# =============================================================================

def consolidate_existing_trials():

    records = read_jsonl(RESULTS_FILE)

    existing_ids = set()

    for record in records:

        if record.get("record_type") != "evaluation":
            continue

        test_id = record["test_id"]

        if test_id in existing_ids:
            raise ValueError(
                f"Duplicate evaluation record: {test_id}"
            )

        existing_ids.add(test_id)

    imported = 0

    for filename in IMPORT_EXISTING_TRIALS:

        trial = load_records(EVALUATION_DIR / filename)[0]
        test_id = trial["test_id"]

        if test_id in existing_ids:
            print(f"  SKIPPED: {test_id} already exists.")
            continue

        validation = validate_trial(trial)

        record = {
            "record_type": "evaluation",
            "evaluation": trial["evaluation"],
            "benchmark": trial["benchmark"],
            "category": trial["category"],
            "test_id": test_id,
            "model": trial["model"],
            "bfcl_version": trial["bfcl_version"],
            "messages": trial["messages"],
            "tools": trial["tools"],
            "ground_truth": trial["ground_truth"],
            "response": trial["response"],
            "tool_execution_performed": False,
            "inference_status": "success",
            "validation_status": "completed",
            **validation,
            "source": filename,
            "imported_existing_trial": True,
            "attempt_count": 1,
        }

        append_jsonl(RESULTS_FILE, record)

        existing_ids.add(test_id)
        imported += 1

        print(
            f"  IMPORTED: {test_id} | "
            f"BFCL valid: {validation['checker_valid']}"
        )

    print("\nExisting trial consolidation:")
    print("Imported:", imported)
    print("Total completed:", len(existing_ids))

    return existing_ids


# =============================================================================
# STEP 6 — RETRY POLICY
# =============================================================================

def calculate_backoff(retry_number, provider_delay=None):

    fallback = min(
        INITIAL_BACKOFF_SECONDS * (2 ** (retry_number - 1)),
        MAX_BACKOFF_SECONDS,
    )

    if provider_delay is not None:
        return max(fallback, provider_delay)

    return fallback


# =============================================================================
# STEP 7 — SINGLE-CASE INFERENCE
# =============================================================================

def run_single_case(test, ground_truth, adapter):

    test_id = test["id"]

    messages = build_messages(test)
    tools = build_tools(test)

    if EXECUTE_TOOLS:
        raise RuntimeError(
            "This experiment must not execute tools."
        )

    attempt_number = 0

    while True:

        attempt_number += 1

        started_at = time.time()

        print(
            f"\nREQUEST: {test_id} | "
            f"Attempt {attempt_number}"
        )

        try:

            provider_tools = deepcopy(tools)

            for tool in provider_tools:
                parameters = tool["function"].get("parameters", {})

                tool["function"]["parameters"] = (
                    normalize_schema_for_provider(parameters)
                )

            JSON_SCHEMA_TYPES = {
                "array",
                "boolean",
                "integer",
                "null",
                "number",
                "object",
                "string",
            }

            SCHEMA_MAP_KEYWORDS = {
                "properties",
                "patternProperties",
                "$defs",
                "definitions",
            }

            SCHEMA_LIST_KEYWORDS = {
                "allOf",
                "anyOf",
                "oneOf",
            }


            def find_invalid_schema_types(schema, path="$"):
                errors = []

                if not isinstance(schema, dict):
                    errors.append((path, f"Expected schema object, got {type(schema).__name__}"))
                    return errors

                # 1. Validate the actual "type" keyword of this schema node.
                if "type" in schema:
                    value = schema["type"]

                    values = value if isinstance(value, list) else [value]

                    if not values:
                        errors.append((f"{path}.type", "Empty type list"))

                    for index, item in enumerate(values):
                        item_path = (
                            f"{path}.type[{index}]"
                            if isinstance(value, list)
                            else f"{path}.type"
                        )

                        if not isinstance(item, str):
                            errors.append((item_path, repr(item)))
                        elif item not in JSON_SCHEMA_TYPES:
                            errors.append((item_path, repr(item)))

                # 2. Traverse dictionaries containing named child schemas.
                for keyword in SCHEMA_MAP_KEYWORDS:
                    children = schema.get(keyword)

                    if children is None:
                        continue

                    if not isinstance(children, dict):
                        errors.append(
                            (f"{path}.{keyword}", "Expected dictionary")
                        )
                        continue

                    for name, child_schema in children.items():
                        errors.extend(
                            find_invalid_schema_types(
                                child_schema,
                                f"{path}.{keyword}.{name}"
                            )
                        )

                # 3. Traverse keywords containing a single child schema.
                for keyword in (
                    "items",
                    "additionalProperties",
                    "contains",
                    "not",
                    "if",
                    "then",
                    "else",
                    "propertyNames",
                ):
                    child_schema = schema.get(keyword)

                    if isinstance(child_schema, dict):
                        errors.extend(
                            find_invalid_schema_types(
                                child_schema,
                                f"{path}.{keyword}"
                            )
                        )

                # 4. Traverse lists of child schemas.
                for keyword in SCHEMA_LIST_KEYWORDS:
                    children = schema.get(keyword)

                    if children is None:
                        continue

                    if not isinstance(children, list):
                        errors.append(
                            (f"{path}.{keyword}", "Expected list")
                        )
                        continue

                    for index, child_schema in enumerate(children):
                        errors.extend(
                            find_invalid_schema_types(
                                child_schema,
                                f"{path}.{keyword}[{index}]"
                            )
                        )

                return errors


            print(f"\nSCHEMA DIAGNOSTIC: {test_id}")

            for tool in provider_tools:
                function = tool["function"]
                parameters = function["parameters"]

                print(f"Checking provider schema: {function['name']}")

                errors = find_invalid_schema_types(parameters)

                if errors:
                    for path, invalid_type in errors:
                        print(
                            f"UNSUPPORTED SCHEMA TYPE: "
                            f"{invalid_type!r} at {path}"
                        )

                    raise ValueError(
                        f"Invalid provider parameter schema for {function['name']}"
                    )

            print("Provider parameter schemas: PASSED")

            if test_id == "simple_python_358":
                print("\n" + "=" * 75)
                print("BFCL CASE 358 — FULL INPUT INSPECTION")
                print("=" * 75)

                print("\nMESSAGES:")
                print(json.dumps(messages, indent=2, ensure_ascii=False))

                print("\nORIGINAL BFCL TOOLS:")
                print(json.dumps(tools, indent=2, ensure_ascii=False))

                print("\nNORMALIZED PROVIDER TOOLS:")
                print(json.dumps(provider_tools, indent=2, ensure_ascii=False))

                print("\nGROUND TRUTH:")
                print(json.dumps(ground_truth, indent=2, ensure_ascii=False))

                print("=" * 75)
    
            response = adapter.complete_with_tools(
                messages=messages,
                tools=provider_tools,
            )

            elapsed = time.time() - started_at

            attempt_record = {
                "record_type": "attempt",
                "evaluation": EVALUATION_NAME,
                "test_id": test_id,
                "attempt_number": attempt_number,
                "status": "success",
                "elapsed_seconds": round(elapsed, 3),
                "timestamp_unix": time.time(),
            }

            append_jsonl(RESULTS_FILE, attempt_record)

            try:

                validation = validate_response(
                    response=response,
                    tools=tools,
                    ground_truth=ground_truth,
                )

                validation_status = "completed"

            except Exception as checker_error:

                validation = {
                    "model_output": None,
                    "checker_valid": False,
                    "checker_error_type": "checker_exception",
                    "checker_errors": str(checker_error),
                }

                validation_status = "checker_error"

            evaluation_record = {
                "record_type": "evaluation",
                "evaluation": EVALUATION_NAME,
                "benchmark": BENCHMARK,
                "category": CATEGORY,
                "test_id": test_id,
                "model": MODEL_NAME,
                "bfcl_version": version("bfcl-eval"),
                "messages": messages,
                "tools": tools,
                "ground_truth": ground_truth,
                "response": response,
                "tool_execution_performed": False,
                "inference_status": "success",
                "validation_status": validation_status,
                **validation,
                "attempt_count": attempt_number,
                "elapsed_seconds": round(elapsed, 3),
                "imported_existing_trial": False,
            }

            append_jsonl(RESULTS_FILE, evaluation_record)

            print(
                f"COMPLETED: {test_id} | "
                f"BFCL valid: {validation['checker_valid']}"
            )

            return evaluation_record

        except LLMRateLimitError as error:

            elapsed = time.time() - started_at

            attempt_record = {
                "record_type": "attempt",
                "evaluation": EVALUATION_NAME,
                "test_id": test_id,
                "attempt_number": attempt_number,
                "status": "rate_limited",
                "error": str(error),
                "retry_after_seconds": error.retry_after_seconds,
                "elapsed_seconds": round(elapsed, 3),
                "timestamp_unix": time.time(),
            }

            append_jsonl(RESULTS_FILE, attempt_record)

            if attempt_number > MAX_RATE_LIMIT_RETRIES:

                print(
                    f"RATE-LIMIT RETRIES EXHAUSTED: {test_id}"
                )

                if STOP_ON_RATE_LIMIT_EXHAUSTION:
                    raise

                return None

            delay = calculate_backoff(
                retry_number=attempt_number,
                provider_delay=error.retry_after_seconds,
            )

            print(
                f"Rate limited. Waiting {delay:.1f} seconds."
            )

            time.sleep(delay)

        except Exception as error:

            attempt_record = {
                "record_type": "attempt",
                "evaluation": EVALUATION_NAME,
                "test_id": test_id,
                "attempt_number": attempt_number,
                "status": "inference_error",
                "error_type": type(error).__name__,
                "error": str(error),
                "timestamp_unix": time.time(),
            }

            append_jsonl(RESULTS_FILE, attempt_record)

            print(f"INFERENCE ERROR: {test_id}")
            print(type(error).__name__, str(error))

            # Do not mark an infrastructure/model-request failure as
            # a completed BFCL evaluation. The next run can retry it.
            raise


# =============================================================================
# STEP 8 — BATCH INFERENCE AND RESUME
# =============================================================================

def get_completed_ids():

    records = read_jsonl(RESULTS_FILE)

    completed_ids = set()

    for record in records:

        if record.get("record_type") == "evaluation":

            test_id = record["test_id"]

            if test_id in completed_ids:
                raise ValueError(
                    f"Duplicate evaluation ID: {test_id}"
                )

            completed_ids.add(test_id)

    return completed_ids


def run_batch(adapter):

    if TARGET_MILESTONE not in MILESTONES:
        raise ValueError(
            f"TARGET_MILESTONE must be one of {MILESTONES}"
        )

    completed_ids = get_completed_ids()
    completed_count = len(completed_ids)

    if completed_count >= TARGET_MILESTONE:

        print(
            f"\nTarget already reached: "
            f"{completed_count}/{TARGET_MILESTONE}"
        )
        return

    remaining = TARGET_MILESTONE - completed_count

    pending_tests = [
        test for test in tests
        if test["id"] not in completed_ids
    ]

    selected_tests = pending_tests[:remaining]

    print("\nBATCH PLAN")
    print("-" * 75)
    print("Completed before run:", completed_count)
    print("Target milestone:", TARGET_MILESTONE)
    print("New cases planned:", len(selected_tests))

    if selected_tests:
        print("First case:", selected_tests[0]["id"])
        print("Last case:", selected_tests[-1]["id"])

    for index, test in enumerate(selected_tests, start=1):

        test_id = test["id"]

        print("\n" + "=" * 75)
        print(
            f"CASE {index}/{len(selected_tests)}: {test_id}"
        )
        print("=" * 75)

        ground_truth = answer_by_id[test_id]

        run_single_case(
            test=test,
            ground_truth=ground_truth,
            adapter=adapter,
        )

        current_completed = len(get_completed_ids())

        print(
            f"\nCUMULATIVE PROGRESS: "
            f"{current_completed}/{TARGET_MILESTONE}"
        )

    print("\nBATCH FINISHED")
    print("Completed evaluations:", len(get_completed_ids()))
    print("Results:", RESULTS_FILE)


# =============================================================================
# STEP 9 — FINAL SUMMARY
# =============================================================================

def print_summary():

    records = read_jsonl(RESULTS_FILE)

    evaluations = [
        x for x in records
        if x.get("record_type") == "evaluation"
    ]

    attempts = [
        x for x in records
        if x.get("record_type") == "attempt"
    ]

    valid = sum(
        x.get("checker_valid") is True
        for x in evaluations
    )

    invalid = sum(
        x.get("checker_valid") is False
        for x in evaluations
    )

    print("\n" + "=" * 75)
    print("EXPERIMENT 1 — CURRENT RESULTS SUMMARY")
    print("=" * 75)

    print("Model:", MODEL_NAME)
    print("Category:", CATEGORY)
    print("Completed evaluations:", len(evaluations))
    print("BFCL valid:", valid)
    print("BFCL invalid:", invalid)
    print("Inference attempts:", len(attempts))

    if evaluations:
        print(
            "BFCL pass rate:",
            f"{100 * valid / len(evaluations):.2f}%"
        )

    print("Results file:", RESULTS_FILE)


# =============================================================================
# MAIN
# =============================================================================

if __name__ == "__main__":

    print("=" * 75)
    print("EXPERIMENT 1 — BFCL SIMPLE PYTHON")
    print("=" * 75)

    if EXECUTE_TOOLS:
        raise RuntimeError("Tool execution is disabled for Experiment 1.")

    # Load benchmark data.
    tests = load_records(TEST_FILE)
    answers = load_records(ANSWER_FILE)

    validate_dataset(tests, answers)

    test_by_id = {
        record["id"]: record
        for record in tests
    }

    answer_by_id = {
        record["id"]: record
        for record in answers
    }

    print("\nDATASET INTEGRITY PASSED")
    print("Tests:", len(tests))
    print("Ground-truth records:", len(answers))
    print("BFCL version:", version("bfcl-eval"))

    print("\nVERIFYING EXISTING TRIALS")
    validate_existing_trials()

    # Initialize append-only result file.
    initialize_results()

    # Import the three previously evaluated cases.
    print("\nCONSOLIDATING EXISTING TRIALS")

    consolidate_existing_trials()

    # Instantiate the existing Agent-PPA adapter.
    adapter = LiteLLMAdapter(
        model=MODEL_NAME,
        num_retries=ADAPTER_RETRIES,
        temperature=TEMPERATURE,
        max_tokens=MAX_TOKENS,
    )

    print("\nADAPTER INITIALIZED")
    print("Model:", MODEL_NAME)
    print("Adapter retries:", ADAPTER_RETRIES)
    print("Temperature:", TEMPERATURE)
    print("Max tokens:", MAX_TOKENS)

    # Run only the cases needed to reach the cumulative target.
    run_batch(adapter)

    # Report current cumulative results.
    print_summary()
