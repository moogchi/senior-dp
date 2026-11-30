#!/usr/bin/env bash
# Step-by-step, paused walkthrough of the gittuf -> in-toto -> hardware chain.
#
#   PORT=/dev/ttyACM0 BIN=firmware/build/firmware.bin HASH=sha256 \
#   GITTUF_REPO=~/gittuf-demo/repo demo/walkthrough.sh
#
# PORT         serial port of the board (you press RESET when asked)
# BIN          firmware.bin that is flashed on the board
# HASH         sha256 | blake2s  (must match the bootloader build)
# GITTUF_REPO  optional: repo from demo/gittuf_repo.sh; without it the gittuf steps are skipped
# WORK         scratch dir for keys + envelopes (default ~/intoto-demo, kept outside the repo)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${PYTHON:-python3}"; S="$HERE/../python_scripts"
PORT="${PORT:?set PORT}"; BIN="${BIN:?set BIN}"; HASH="${HASH:-sha256}"
WORK="${WORK:-$HOME/intoto-demo}"; REPO="${GITTUF_REPO:-}"
mkdir -p "$WORK"; cd "$WORK"

B=$'\e[1m'; G=$'\e[32m'; R=$'\e[31m'; N=$'\e[0m'
step() { echo; echo "${B}=== STEP $1: $2${N}"; shift 2; for l in "$@"; do echo "  $l"; done; }
pause() { read -r -p "  [enter to run] " _ </dev/tty; }
run() { echo "  \$ $*"; "$@"; }
expect_fail() { echo "  \$ $*"; if "$@"; then echo "${R}  UNEXPECTED: accepted${N}"; exit 1; else echo "${G}  -> rejected, as it should be${N}"; fi; }

step 1 "Roles and keys" \
 "Three separate parties, three separate keys:" \
 "  builder         signs 'this binary came from this commit'" \
 "  policy-verifier signs 'gittuf verified that commit under policy'" \
 "  device          derived on the board from UDS + firmware hash (never stored)" \
 "The verifier trusts each public key explicitly; builder and policy keys must differ."
pause
[ -f builder.key ] || run "$PY" "$S/sign_statement.py" --gen-key builder.key builder.pub
[ -f policy.key ]  || run "$PY" "$S/sign_statement.py" --gen-key policy.key policy.pub

SRC_ARGS=(); POL_ARGS=(); EXPECT=0
if [ -n "$REPO" ]; then
  step 2 "gittuf: was the source commit authorized?" \
   "gittuf checks the commit against a signed policy (who may write main)." \
   "gittuf prints no machine-readable result, so a bridge runs verify-ref and" \
   "signs the outcome (+ commit id) as an in-toto Statement with the policy key."
  pause
  run "$PY" "$S/gittuf_attest.py" --repo "$REPO" --ref main --key policy.key -o policy.stmt.json
  run "$PY" "$S/sign_statement.py" --key policy.key policy.stmt.json -o policy.dsse.json
  "$PY" "$S/show_envelope.py" policy.dsse.json
  SRC_ARGS=(--source-repo "$REPO" --clean-paths firmware)
  POL_ARGS=(--policy-envelope policy.dsse.json --policy-pub policy.pub --expect-ref main)
else
  echo; echo "(GITTUF_REPO not set: skipping gittuf steps; chain will report source as NOT_VERIFIED)"
fi

step 3 "Describe the firmware (in-toto Statement)" \
 "Subjects: firmware.bin sha256, and the boot measurement = hash of the padded 480 KB slot" \
 "(exactly what the bootloader hashes). Predicate: slot geometry, device public key," \
 "and the source commit. This is the claim; nothing signed yet."
pause
echo "  (reading device public key: press RESET on the board)"
run "$PY" "$S/measure_descriptor.py" "$BIN" --device "$PORT" --hash "$HASH" "${SRC_ARGS[@]}" -o stmt.json
"$PY" -c "import json;print(json.dumps(json.load(open('stmt.json')),indent=2))"

step 4 "Sign it (DSSE envelope)" \
 "The builder signs PAE('DSSEv1', type, payload), so the payload type is bound to the signature."
pause
run "$PY" "$S/sign_statement.py" --key builder.key stmt.json -o stmt.dsse.json
"$PY" "$S/show_envelope.py" stmt.dsse.json | head -8

step 5 "Challenge the live device and verify everything" \
 "Fresh nonce -> board returns measurement, device pubkey, Ed25519 signature over measurement||nonce." \
 "Checks: envelope sig from pinned builder; subjects match local file; device measurement matches;" \
 "device key matches the one in the statement; signature fresh; (+ gittuf policy link if present)."
pause
echo "  PRESS RESET ON THE BOARD when the verifier waits."
V=("$PY" "$S/verify_chain.py" --builder-pub builder.pub "${POL_ARGS[@]}" --bin "$BIN" --hash "$HASH")
run "${V[@]}" "$PORT" stmt.dsse.json

step 6 "Attack 1: statement signed by an untrusted builder" \
 "Attacker signs a statement with their own key. The verifier pins builder.pub, so it must reject."
pause
[ -f evil.key ] || "$PY" "$S/sign_statement.py" --gen-key evil.key evil.pub >/dev/null
"$PY" "$S/sign_statement.py" --key evil.key stmt.json -o evil.dsse.json
echo "  PRESS RESET when prompted."
expect_fail "${V[@]}" "$PORT" evil.dsse.json

step 7 "Attack 2: tampered statement payload" \
 "Flip the payload after signing; the DSSE signature no longer verifies."
pause
"$PY" - <<'PYEOF'
import json, base64
e = json.load(open("stmt.dsse.json"))
p = bytearray(base64.b64decode(e["payload"])); p[-10] ^= 1
e["payload"] = base64.b64encode(bytes(p)).decode()
json.dump(e, open("tamper.dsse.json", "w"))
PYEOF
echo "  PRESS RESET when prompted."
expect_fail "${V[@]}" "$PORT" tamper.dsse.json

echo; echo "${B}Done.${N} Chain: gittuf policy -> source commit -> builder statement -> firmware hash -> device-derived key."
echo "Keys and envelopes are in $WORK (outside the repo). Delete with: rm -rf $WORK"
