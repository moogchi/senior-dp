#!/usr/bin/env python3
"""Pretty-print a DSSE envelope: who signed it and what it says (for presenting).

  show_envelope.py statement.dsse.json
"""
import base64
import json
import sys

env = json.load(open(sys.argv[1]))
print("payloadType:", env["payloadType"])
for s in env["signatures"]:
    print("signed by key:", s["keyid"][:32] + "…")
print(json.dumps(json.loads(base64.b64decode(env["payload"])), indent=2))
