#!/usr/bin/env bash
# Throwaway gittuf repo for the demo. Never touches senior-dp's own git history.
#
#   demo/gittuf_repo.sh setup    # policy: only 'developer' may change main; one signed commit
#   demo/gittuf_repo.sh attack   # in a COPY: a commit signed by 'attacker' -> verify-ref must FAIL
#   demo/gittuf_repo.sh clean    # delete the demo directory
#
# Commands follow gittuf's get-started guide; flag names can differ between gittuf
# versions, so check `gittuf --help` if one is rejected. Untested against a real
# gittuf binary at the time of writing.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${SRC_FIRMWARE:-$HERE/../firmware}"
DEMO_DIR="${DEMO_DIR:-$HOME/gittuf-demo}"
KEYS="$DEMO_DIR/keys"; REPO="$DEMO_DIR/repo"; ATTACK="$DEMO_DIR/repo-attack"

need() { command -v "$1" >/dev/null || { echo "missing tool: $1" >&2; exit 1; }; }
need git; need ssh-keygen; need gittuf

cmd_setup() {
  [ ! -e "$DEMO_DIR" ] || { echo "$DEMO_DIR exists; run '$0 clean' first" >&2; exit 1; }
  mkdir -p "$KEYS"
  for k in root policy developer attacker; do ssh-keygen -q -t ecdsa -N "" -f "$KEYS/$k"; done

  mkdir -p "$REPO"; cd "$REPO"
  git init -q -b main
  git config --local gpg.format ssh
  git config --local user.signingkey "$KEYS/developer"
  git config --local user.name "demo-developer"
  git config --local user.email "developer@example.com"

  mkdir firmware
  (cd "$SRC" && tar --exclude=./build --exclude='*.log' -cf - .) | tar -xf - -C firmware
  printf 'firmware/build/\n' > .gitignore

  echo ">> gittuf root of trust and policy"
  gittuf trust init -k "$KEYS/root"
  gittuf trust add-policy-key -k "$KEYS/root" --policy-key "$KEYS/policy.pub"
  gittuf policy init -k "$KEYS/policy" --policy-name targets
  gittuf policy add-person -k "$KEYS/policy" --person-ID developer --public-key "$KEYS/developer.pub"
  gittuf policy add-rule -k "$KEYS/policy" --rule-name protect-main \
      --rule-pattern git:refs/heads/main --authorize developer
  gittuf policy stage --local-only
  gittuf policy apply --local-only

  echo ">> signed commit by the authorized developer, recorded in the RSL"
  git add . && git commit -q -S -m "firmware v1"
  gittuf rsl record main --local-only

  echo ">> verify"
  gittuf verify-ref --verbose main
  echo "OK: $REPO is at $(git rev-parse HEAD) and gittuf verify-ref passes"
}

cmd_attack() {
  [ -d "$REPO" ] || { echo "run '$0 setup' first" >&2; exit 1; }
  rm -rf "$ATTACK"; cp -a "$REPO" "$ATTACK"; cd "$ATTACK"
  git config --local user.signingkey "$KEYS/attacker"
  git config --local user.name "attacker"
  echo "// backdoor" >> firmware/Core/Src/main.c
  git add . && git commit -q -S -m "totally legitimate change"
  gittuf rsl record main --local-only
  echo ">> gittuf verify-ref on the attacker's commit (must fail)"
  if gittuf verify-ref --verbose main; then
    echo "UNEXPECTED: verify-ref passed for an unauthorized commit" >&2; exit 1
  fi
  echo "REJECTED as expected: the commit is not signed by a key the policy authorizes for main"
}

cmd_clean() { read -r -p "delete $DEMO_DIR? [y/N] " a </dev/tty; [ "$a" = y ] && rm -rf "$DEMO_DIR"; }

case "${1:-}" in
  setup) cmd_setup ;; attack) cmd_attack ;; clean) cmd_clean ;;
  *) sed -n 2,9p "$0"; exit 2 ;;
esac
