#!/bin/bash
set -eu
cd -- "$(dirname -- "$0")"

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c 'import pgmpy, google_auth_oauthlib, googleapiclient, icalendar, tzdata' >/dev/null 2>&1; then
  .venv/bin/python -m pip install .
fi

exec .venv/bin/python -m study_planner web "$@"
