from pathlib import Path
import bfcl_eval

root = Path(bfcl_eval.__file__).resolve().parent
path = root / "constants" / "model_config.py"

lines = path.read_text(encoding="utf-8").splitlines()

for i, line in enumerate(lines[:100]):
    print(f"{i + 1:4}: {line}")