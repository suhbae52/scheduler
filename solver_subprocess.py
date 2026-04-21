import sys
import json
import pickle
from algorithm import generate_schedule

input_data = sys.stdin.buffer.read()
data = pickle.loads(input_data)

employees = data["employees"]
requirements = data["requirements"]
weights = data.get("weights", None)

result = generate_schedule(employees, requirements, weights)

print("===JSON_START===")
if result and isinstance(result, dict):
    print(json.dumps(result))
elif result:
    print(json.dumps({"schedule": result}))
else:
    print(json.dumps(None))
