# Presenting the chain: gittuf → in-toto → hardware

Two scripts, both in `demo/`. Neither touches this repo's git history; keys and envelopes go in `~/intoto-demo` and `~/gittuf-demo`.

## Setup (once)
```
demo/gittuf_repo.sh setup      # scratch repo, policy: only 'developer' may change main
demo/gittuf_repo.sh attack     # attacker-signed commit in a copy; verify-ref must FAIL
```
Requires `gittuf` on PATH. The gittuf commands follow its get-started guide but have **not** been run against a real binary yet; if a flag is rejected check `gittuf --help` and fix the script.

## Live run
```
PORT=/dev/ttyACM0 BIN=firmware/build/firmware.bin HASH=sha256 \
GITTUF_REPO=~/gittuf-demo/repo demo/walkthrough.sh
```
Without `GITTUF_REPO` the gittuf steps are skipped and the verifier reports the source as NOT_VERIFIED.

| Step | What it shows | What it proves |
|---|---|---|
| 1 | three roles, three keys | builder, policy verifier and device are separate trust anchors |
| 2 | gittuf `verify-ref` → signed Statement | the commit was authorized by repo policy |
| 3 | in-toto Statement | firmware hash, boot measurement, device pubkey, source commit are one claim |
| 4 | DSSE signature | a pinned builder vouches for that claim |
| 5 | live nonce challenge | the running board measured exactly that image and holds the matching derived key |
| 6–7 | untrusted builder, tampered payload | both are rejected |

## Honest limits to say out loud
- Source commit is builder-asserted unless the policy link (step 2) is present.
- UDS is readable over SWD while RDP is level 0.
- The flashed app must be rebuilt from the committed tree for "built from commit" to be literally true.
