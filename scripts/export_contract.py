"""Print the exact eight MCP declarations as JSON, one tool per line."""
import json
from shixing.contracts.v01 import TOOLS

print("[")
print(",\n".join(json.dumps(t, ensure_ascii=False, separators=(",", ":")) for t in TOOLS.values()))
print("]")
