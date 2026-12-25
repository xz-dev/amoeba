#!/bin/sh
# Run with the prepared Mermaid directory, or use TARGET=core|tools|python|lean alone.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
mermaid=${1:-}
case "$mermaid" in /*|'') ;; *) mermaid="$PWD/$mermaid" ;; esac
case "${TARGET:-all}" in
    all) targets='core tools python lean mermaid joint'; components='sdk core tools frontend cli python lean mermaid' ;;
    core|tools) targets=$TARGET; components="sdk $TARGET" ;;
    python|lean|mermaid) targets=$TARGET; components="sdk core tools frontend cli $TARGET" ;;
    *) echo 'unknown TARGET' >&2; exit 2 ;;
esac
lark=${LARK_WHEEL:-}
case "$lark" in /*|'') ;; *) lark="$PWD/$lark" ;; esac
lsp=${LSP_WHEELS:-$(dirname "$lark")}
case "$lsp" in /*) ;; *) lsp="$PWD/$lsp" ;; esac
work=$(mktemp -d /var/tmp/amoeba-review.XXXXXXXX)
echo "Evidence: $work"
unset PYTHONPATH VIRTUAL_ENV
export TMPDIR="$work" UV_OFFLINE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
cd "$work"
cp -R "$repo/examples" "$repo/tests" "$repo/self" .
discovery=docs/reports/12-structure-discovery
mkdir -p "$discovery"
cp "$repo/$discovery/workshop.al" "$repo/$discovery/caller.al" "$repo/$discovery/limits.al" "$discovery/"
mkdir packages dist
{
    uv --version
    python3 -IB -c 'import sys, setuptools; print(sys.version, setuptools.__version__)'
    for component in $components; do
        cp -R "$repo/packages/$component" "packages/$component"
        uv build --no-build-isolation --python "$(command -v python3)" --wheel \
            --out-dir "$work/dist" "packages/$component"
    done
    sha256sum dist/*.whl examples/retry/cases/*.json examples/retry/cases/*.al
} >build.log 2>&1

check_target() {
    target=$1
    uv venv --no-project --python "$(command -v python3)" "$work/$target"
    py="$work/$target/bin/python"
    if [ "$target" = tools ]; then
        uv pip install --no-index --find-links dist --python "$py" amoeba-tools
        uv pip check --python "$py"
        "$py" -IB - <<'PY'
from importlib.metadata import distributions
installed = {item.name for item in distributions()}
print('tools', sorted(installed))
assert installed == {'amoeba-tools', 'amoeba-sdk'}
PY
        "$work/tools/bin/amoeba" --help
        status=0
        "$work/tools/bin/amoeba" --json read examples/retry/cases/orders.al >tools.json || status=$?
        test "$status" = 2
        "$py" -IB -m json.tool tools.json
        return
    fi
    if [ "$target" = core ]; then
        uv pip install --no-index --python "$py" dist/amoeba_core-*.whl dist/amoeba_sdk-*.whl
        "$py" -IB -m unittest discover -v -s tests/consumer
        return
    fi
    echo "c629b661023a014c37da873b4ff58a817398d12635d3bbb2c5a03be7fe5d1e12  ${lark:?set LARK_WHEEL to the offline lark 1.3.1 wheel}" | sha256sum -c -
    if [ "$target" = joint ]; then
        "$py" -IB -m unittest discover -s tests/inventory -v
        status=0
        "$py" -IB tests/inventory/check_inventory.py dist || status=$?
        test "$status" = 1  # matching paths, explicitly unmodeled
    fi
    if [ "$target" = mermaid ] || [ "$target" = joint ]; then
        uv pip install --no-index --python "$py" --find-links "$(dirname "$lark")" \
            --require-hashes -r tests/toolchain/mermaid/requirements.txt
    fi
    if [ "$target" = joint ]; then
        uv pip install --no-index --python "$py" "$lark" dist/*.whl
        "$py" -IB -m unittest discover -v -s tests/cross_target
        sh tests/toolchain/dialects/run.sh "$work/dist" "$lark"
        documents="$work/documents.log"
        status=0
        sh tests/toolchain/dialects/documents.sh "$work/dist" "$lsp" "$lark" "$mermaid" >"$documents" 2>&1 || status=$?
        cat "$documents"
        test "$status" = 0
        IFS= read -r header <"$documents"
        dialects=${header#Documents: }
        test "$dialects" != "$header"
        status=0
        (cd "$repo" && "$py" -BS -m self.inventory "$work" "$dialects" --json) >inventory.json || status=$?
        test "$status" = 1  # discovery complete, models still outstanding
        # Collect cursor evidence separately. Browsing the index never replays it.
        cmp packages/core/amoeba_core/simulation.py "$("$py" -IB -c 'from amoeba_core import simulate; print(simulate.__code__.co_filename)')"
        failed_probe=0
        (cd "$repo" && "$py" -B -m self.collect "$work" "$dialects" --all) >probes.json || failed_probe=$?
        status=0
        (cd "$repo" && "$py" -B -m self.index "$work" "$dialects" --coverage) >coverage.json || status=$?
        test "$status" = 1  # Current evidence is local, not release coverage.
        (cd "$repo" && "$py" -B -m self.index "$work" "$dialects") >index.md
        test "$failed_probe" = 0
        AMOEBA_ROOT="$repo" AMOEBA_BUILD="$work" AMOEBA_DIALECTS="$dialects" \
            "$py" -IB -m unittest discover -s tests/toolchain/inventory -v
        uv pip install --no-index --find-links "$lsp" --python "$py" --require-hashes -r tests/toolchain/dialects/requirements.txt
        uv pip check --python "$py"
        mkdir scoped
        cp tests/toolchain/dialects/editor.lua examples/dialects/neovim.lua scoped/
        (cd scoped && AMOEBA="$work/joint/bin/amoeba" AMOEBA_CASE=scoped HOME="$work" \
            XDG_STATE_HOME="$work/state" XDG_CACHE_HOME="$work/cache" timeout 60s nvim --headless -u NONE -i NONE -n -l editor.lua)
        return
    fi
    uv pip install --no-index --find-links dist --python "$py" "$lark" amoeba-cli dist/amoeba_"$target"-*.whl
    uv pip check --python "$py"
    "$py" -IB - "$target" <<'PY'
import sys
from importlib.metadata import distributions
installed = {item.name for item in distributions()}
print(sys.argv[1], sorted(installed))
expected = {'amoeba-' + n for n in ['sdk','core','tools','frontend','cli',sys.argv[1]]} | {'lark'}
if sys.argv[1] == 'mermaid':
    expected |= {'mermaid-graph', 'networkx'}
assert installed == expected
PY
    "$py" -IB -m unittest discover -v -s examples/retry/cases
    "$py" -IB -m unittest discover -v -s packages/frontend/tests
    "$py" -IB -m unittest discover -v -s tests/integration
    "$py" -IB -m unittest discover -v -s "packages/$target/tests"
    "$work/$target/bin/amoeba" --json generate examples/retry/cases/orders.al --entry 本月订单 \
        --external 客户端.查询 --timeout-field 超时 --target "$target" --out "$target.out"
    case "$target" in
        python)
            "$py" -IB -m unittest discover -s tests/toolchain/python -v
            "$py" -IBS python.out < examples/retry/timeout-success.json ;;
        lean)
            "$py" -IB -m unittest discover -s tests/toolchain/lean -v
            "$py" -IB -m unittest discover -v -s tests/proofs ;;
        mermaid)
            sh tests/toolchain/mermaid/run.sh check "$mermaid"
            HOME="$work" BUN_INSTALL_CACHE_DIR="$work/cache" bun --no-install \
                packages/mermaid/tests/check.mjs "$mermaid" "$work/mermaid.out" ;;
    esac
}

# A missing target tool must not hide the results for the other installations.
failed=0
for target in $targets; do
    set +e
    (set -e; check_target "$target") >"$target.log" 2>&1
    status=$?
    set -e
    echo "$target: $status ($work/$target.log)"
    if [ "$status" != 0 ]; then failed=1; fi
done
exit "$failed"
