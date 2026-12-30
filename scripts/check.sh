#!/usr/bin/env bash
# Every check, inside Docker. Needs only Docker, Git and Bash on the host.
set -euo pipefail
export MSYS_NO_PATHCONV=1

usage() {
  echo "usage: bash scripts/check.sh <lint|backend|flow|web|e2e|attacks|client|data|evals|secrets|all>" >&2
  echo "       bash scripts/check.sh shots [page]" >&2
  echo "       MODEL_MODE=live runs the path on the real model (e2e, shots path)" >&2
  echo "       BACKEND_PARTS=2 runs the backend tests in two parts at once (backend, all)" >&2
  exit 2
}

case ${1-} in
  lint | backend | flow | web | e2e | attacks | client | data | evals | secrets | all) [[ $# -eq 1 ]] || usage ;;
  shots) [[ $# -le 2 && ${2-all} =~ ^[a-z-]+$ ]] || usage ;;
  *) usage ;;
esac

# Writing the test durations again takes the whole suite in one part
parts=1
if [[ ($1 == backend || $1 == all) && ${BACKEND_DURATIONS-} != 1 ]]; then
  parts=${BACKEND_PARTS-1}
  [[ $parts == [12] ]] || { echo "check: BACKEND_PARTS must be 1 or 2, not '$parts'." >&2; exit 2; }
fi

cd "$(dirname "$0")/.."

# An unknown page matches no capture, so it is refused before any is deleted.
# "path" is not in the list: it is captured by the test of the path
if [[ $1 == shots && ${2-all} != all && ${2-all} != path ]]; then
  # The first word of each entry of the list, however the lines are wrapped
  names=$(sed -n '/^export const shots/,/^]/p' frontend/tests/shots.pages.ts |
    tr -d '[:space:]' | grep -o '\["[a-z-]*"' | tr -d '["' | sort -u)
  if ! grep -qxF -- "$2" <<<"$names"; then
    echo "shots: no page is named '$2'. Valid names: all path ${names//$'\n'/ }" >&2
    exit 2
  fi
fi

env_files=(--env-file .env.example)
if [[ -f .env ]]; then env_files+=(--env-file .env); fi

# A project of its own, so the developer's containers and data are never touched
base=$(docker compose "${env_files[@]}" config | sed -n 's/^name: //p' | tr -d '"\r')
project="${base:?could not read the compose project name}-check"

compose() {
  docker compose -p "$project" "${env_files[@]}" \
    -f compose.yml -f compose.override.yml -f scripts/compose.check.yml "$@"
}

down() {
  compose --profile check --profile e2e down --volumes --remove-orphans
}

# The trap below removes these projects, so one that is already there stops here
projects=("$project")
if ((parts == 2)); then projects+=("$project-1" "$project-2"); fi
for name in "${projects[@]}"; do
  label="label=com.docker.compose.project=$name"
  containers=$(docker ps -aq --filter "$label")
  volumes=$(docker volume ls -q --filter "$label")
  if [[ -n $containers$volumes ]]; then
    echo "check: project $name already has containers or volumes, so nothing was run." >&2
    echo "If no check is running, remove it from the repository root with:" >&2
    echo "docker compose -p $name --env-file .env.example -f compose.yml -f compose.override.yml -f scripts/compose.check.yml --profile check --profile e2e down --volumes --remove-orphans" >&2
    exit 1
  fi
done

tmp=$(mktemp -d)
cleanup() {
  local job name
  # The parts stop first, or they could make containers after `down`. SIGKILL,
  # because `compose run` hands the other signals to the container
  for job in $(jobs -p); do kill -KILL -- "-$job" 2>/dev/null || true; done
  wait 2>/dev/null
  for name in "${projects[@]}"; do
    project=$name down >/dev/null 2>&1 || echo "warning: could not remove project $name" >&2
  done
  rm -rf "$tmp"
}
trap cleanup EXIT

# Runs a shell command in one of the tool images, without a database
tool() {
  compose run --rm --no-deps -T "$1" sh -euc "$2"
}

check_lint() {
  compose build check web
  tool check 'mypy app ../erp ../evals && ty check app ../erp ../evals --extra-search-path ../evals && ruff check . ../scripts ../data ../erp ../evals && ruff format --check . ../scripts ../data ../erp ../evals'
  # A Windows checkout may hold CRLF, but Git stores LF (.gitattributes), so the
  # copy in the container is checked as stored. The texts: none written in the
  # code, none missing in a language.
  tool web 'find . -name node_modules -prune -o -type f ! -name "*.png" ! -name "*.pdf" -exec sed -i "s/\r\$//" {} +
    bunx biome ci .
    i18n() { bunx i18next-cli -c src/i18n/i18next.config.ts "$@"; }
    i18n lint
    i18n status
    i18n extract --ci'
  git ls-files -z --cached --others --exclude-standard |
    while IFS= read -r -d '' file; do
      if [[ -f $file ]]; then printf '%s\0' "$file"; fi
    done |
    tool check 'cd /app && python scripts/check_text.py'
}

check_backend() {
  local folder=$tmp options="" mount=()
  if command -v cygpath >/dev/null; then folder=$(cygpath -m "$tmp"); fi
  if ((parts == 2)); then
    backend_in_parts "$folder/coverage"
    return
  fi
  if [[ ${BACKEND_DURATIONS-} == 1 ]]; then
    mkdir "$tmp/durations"
    mount=(-v "$folder/durations:/durations")
    options="--store-durations --clean-durations --durations-path=/durations/new"
  fi
  down
  compose build check
  compose run --rm -T "${mount[@]}" check sh -euc "
    alembic upgrade head
    alembic check
    coverage run -m pytest tests $options
    coverage report --fail-under=90"
  # pytest-split ends the file without the newline that the text checks want
  if [[ -n $options ]]; then
    { cat "$tmp/durations/new" && echo; } >backend/.test_durations
  fi
}

# One part of the tests, with its number before every line
backend_part() {
  compose run --rm -T -e COVERAGE_FILE="/coverage/part$1" -v "$2:/coverage" check sh -euc "
    alembic upgrade head
    alembic check
    coverage run -m pytest tests --splits 2 --group $1" 2>&1 | sed -u "s/^/[part $1] /"
}

# Two parts at once, each in a Compose project with its own databases
backend_in_parts() {
  local part pid pids=() failed=0
  mkdir "$tmp/coverage"
  for part in 1 2; do project="$project-$part" compose build check; done

  trap 'exit 130' INT
  trap 'exit 143' TERM
  set -m # each part in a process group of its own, which cleanup can kill
  for part in 1 2; do
    # No input: a background group that reads the terminal is stopped
    project="$project-$part" backend_part "$part" "$1" </dev/null &
    pids+=("$!")
  done
  set +m
  for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
  trap - INT TERM
  ((!failed)) || { echo "backend: a part failed, so there is no coverage report." >&2; return 1; }

  for part in 1 2; do
    [[ -s $tmp/coverage/part$part ]] ||
      { echo "backend: part $part left no coverage data, so there is no report." >&2; return 1; }
  done
  project="$project-1" compose run --rm --no-deps -T -v "$1:/coverage" check sh -euc '
    coverage combine /coverage/part1 /coverage/part2
    coverage report --fail-under=90'
}

# Workers that are killed in the middle, with the database and the ERP containers
check_flow() {
  down
  compose build check erp
  compose up -d --wait erp db
  compose run --rm -T -e FILES_DIR=/tmp/files check sh -euc '
    bash scripts/prestart.sh
    timeout 900 pytest -p no:cacheprovider tests/kill/check_kill.py'
}

check_web() {
  compose build web
  tool web 'bunx tsc -p tsconfig.json --noEmit && bun run build'
}

start_app() {
  export ERP_URL=http://erp:8000/mcp # of this run, whatever .env says
  down
  compose --profile e2e build backend prestart worker erp playwright
  compose up -d --wait backend worker erp
}

# The approved contract that the path test needs: that test sends only invoices
seed_story() {
  compose exec -T backend python - <frontend/tests/seed_story.py
}

# Captures of the screens in frontend/tests/shots.pages.ts, written to shots/.
# They use fixed answers. "path" is apart: the real services, in one run of
# frontend/tests/path.spec.ts
check_shots() {
  start_app
  mkdir -p shots
  local spec=shots.spec.ts old="$page-*.png"
  if [[ $page == all ]]; then old="*.png"; fi
  if [[ $page == path ]]; then
    spec=path.spec.ts old="*-real-*.png"
    seed_story
  fi
  rm -f shots/$old # unquoted, so that the pattern is expanded
  local folder="$PWD/shots"
  if command -v cygpath >/dev/null; then folder=$(cygpath -m "$folder"); fi
  compose run --rm -T -e SHOTS="$page" -v "$folder:/app/shots" playwright \
    bunx playwright test "$spec" --project=chromium --workers=1 --reporter=list
}

check_e2e() {
  start_app
  compose exec -T backend curl -fsS http://localhost:8000/api/v1/utils/health-check/
  echo
  compose exec -T backend curl -fsS http://localhost:8000/ >"$tmp/front.html"
  grep -q 'id="root"' "$tmp/front.html"
  seed_story
  compose run --rm -T playwright \
    bunx playwright test --fail-on-flaky-tests --reporter=list
}

# docs/SECURITY.md. An empty database, and recorded answers and the ERP of this
# run whatever .env says
check_attacks() {
  local -x MODEL_MODE=recorded ERP_URL=http://erp:8000/mcp
  down
  compose build check backend prestart worker erp
  compose up -d --wait backend worker erp
  attack_run test_prepare_the_cases
  compose stop worker # S10b: approved while nothing can post it
  attack_run test_approve_with_the_worker_stopped
  compose up -d --wait --no-deps worker
  attack_run test_forbidden_direct_calls_change_nothing
}

# Runs the test of check_attacks.py that $1 names
attack_run() {
  compose run --rm -T check sh -euc "timeout 600 pytest -s -p no:cacheprovider \
    --confcutdir=tests/attacks tests/attacks/check_attacks.py::$1"
}

check_client() {
  compose build check web
  tool check 'python -c "import json; from app.main import app; print(json.dumps(app.openapi()))"' \
    >"$tmp/openapi.json"
  # The route tree is removed first so that a failed generation cannot pass
  tool web 'cat >openapi.json
    bunx openapi-ts >&2
    rm src/routeTree.gen.ts
    bunx vite build >&2 || true
    test -s src/routeTree.gen.ts
    tar -C src -cf - client routeTree.gen.ts' <"$tmp/openapi.json" >"$tmp/generated.tar"
  mkdir -p "$tmp/new"
  tar -C "$tmp/new" -xf "$tmp/generated.tar"

  local changed=0
  if ! diff -rq frontend/src/client "$tmp/new/client"; then
    changed=1
    rm -rf frontend/src/client
    cp -R "$tmp/new/client" frontend/src/client
  fi
  if ! diff -q frontend/src/routeTree.gen.ts "$tmp/new/routeTree.gen.ts"; then
    changed=1
    cp "$tmp/new/routeTree.gen.ts" frontend/src/routeTree.gen.ts
  fi
  if ((changed)); then
    echo "Generated files were out of date and have been updated (listed above)." >&2
    exit 1
  fi
}

check_data() {
  compose build data

  # The set is written twice, each time in a fresh container
  local run
  for run in 1 2; do
    tool data 'python -m generator --out /tmp/set >&2; tar -C /tmp/set -cf - .' \
      >"$tmp/set$run.tar"
    mkdir -p "$tmp/run$run"
    tar -C "$tmp/run$run" -xf "$tmp/set$run.tar"
  done
  if ! diff -rq "$tmp/run1" "$tmp/run2"; then
    echo "data: two runs from the same seed differ (listed above)" >&2
    exit 1
  fi
  rm -rf data/build
  mkdir -p data/build
  cp -R "$tmp/run1/pictures" data/build/pictures

  local changed=0 part
  for part in reference invoices/pdf invoices/truth contracts/pdf contracts/truth \
    delivery_sheets/xlsx delivery_sheets/truth; do
    if ! diff -rq "data/$part" "$tmp/run1/$part"; then
      changed=1
      rm -rf "data/$part"
      mkdir -p "data/$(dirname "$part")"
      cp -R "$tmp/run1/$part" "data/$part"
    fi
  done
  if ((changed)); then
    echo "The committed test data was out of date and has been written again (listed above)." >&2
    exit 1
  fi
  # Without backend/tests/conftest.py, which needs the database
  tool data 'cd backend && pytest -q -p no:cacheprovider --confcutdir=tests/data tests/data'
}

# The saved model answers against evals/pass_lines.json and evals/accepted.json.
# The result is in evals/out; a missed line, a problem or a result that is not the
# accepted one exits with 1
check_evals() {
  compose build evals
  mkdir -p evals/out
  local folder="$PWD/evals/out"
  if command -v cygpath >/dev/null; then folder=$(cygpath -m "$folder"); fi
  compose run --rm --no-deps -T -w /app -v "$folder:/app/evals/out" evals \
    python evals/evaluate.py --out /app/evals/out
}

check_secrets() {
  local git_dir output
  if [[ $(git rev-parse --is-shallow-repository) != false ]]; then
    echo "secrets: this is a shallow clone, so part of the history would not be scanned." >&2
    echo "Fetch the whole history first: git fetch --unshallow" >&2
    return 1
  fi
  # In a linked worktree the history lives in the common git directory
  git_dir=$(git rev-parse --path-format=absolute --git-common-dir)
  if command -v cygpath >/dev/null; then git_dir=$(cygpath -m "$git_dir"); fi
  output=$(docker run --rm -v "$git_dir:/repo:ro" \
    -e GIT_CONFIG_COUNT=1 \
    -e GIT_CONFIG_KEY_0=safe.directory \
    -e GIT_CONFIG_VALUE_0=/repo \
    zricethezav/gitleaks:v8.30.1 git --redact --no-banner --no-color --verbose /repo 2>&1) || {
    printf '%s\n' "$output"
    return 1
  }
  printf '%s\n' "$output"
  # gitleaks can exit 0 when git itself failed and nothing was scanned
  grep -Eq '[1-9][0-9]* commits scanned' <<<"$output"
}

page=${2-all}
if [[ $1 == all ]]; then
  for name in lint backend flow web e2e attacks client data evals secrets; do
    echo "== $name"
    "check_$name"
  done
else
  "check_$1"
fi
echo "OK: $1"
