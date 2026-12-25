#!/bin/sh
# Install the independent reader without a factory, then test the optional derived configuration.
set -eu
dist=$(cd "${1:?wheel directory}" && pwd)
lsp=${2:-}
case "$lsp" in /*|'') ;; *) lsp="$PWD/$lsp" ;; esac
lark=${3:-}
mermaid=${4:-}
case "$mermaid" in /*|'') ;; *) mermaid="$PWD/$mermaid" ;; esac
if [ -n "$mermaid" ] && [ -z "$lark" ]; then echo 'supply Lark first' >&2; exit 2; fi
case "$lark" in /*|'') ;; *) lark="$PWD/$lark" ;; esac
if [ -n "$lark" ] && [ -z "$lsp" ]; then echo 'supply LSP wheels first' >&2; exit 2; fi
work=$(mktemp -d /var/tmp/amoeba-documents.XXXXXXXX)
echo "Documents: $work"
unset PYTHONPATH VIRTUAL_ENV
export TMPDIR="$work" UV_OFFLINE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
mkdir "$work/python" "$work/independent"
cp examples/dialects/python/pyproject.toml examples/dialects/personal_python.py "$work/python/"
cp tests/toolchain/dialects/test_document_cli.py "$work/independent/"
if [ -n "$lsp" ]; then
    mkdir "$work/editor"
    cp tests/toolchain/dialects/editor.lua tests/toolchain/dialects/requirements.txt examples/dialects/neovim.lua "$work/editor/"
fi
if [ -n "$lark" ]; then
    echo "c629b661023a014c37da873b4ff58a817398d12635d3bbb2c5a03be7fe5d1e12  $lark" | sha256sum -c -
    mkdir "$work/c" "$work/check"
    cp tests/toolchain/dialects/test_derived_cli.py "$work/check/"
    cp examples/dialects/c/pyproject.toml examples/dialects/personal_c.py "$work/c/"
fi
if [ -n "$mermaid" ]; then
    cp tests/toolchain/mermaid/requirements.txt "$work/mermaid.txt"
    cp packages/mermaid/tests/check.mjs "$work/"
    for lang in python c factory; do
        mkdir "$work/test-$lang"
        cp tests/toolchain/dialects/test_semantics.py "$work/test-$lang/"
    done
fi
cd "$work"
uv build --no-build-isolation --python "$(command -v python3)" --wheel --out-dir dist python
uv venv --no-project --python "$(command -v python3)" env
uv pip install --no-index --find-links "$dist" --python env/bin/python amoeba-core amoeba-tools dist/amoeba_example_python-*.whl
uv pip check --python env/bin/python
env/bin/python -IB - <<'PY'
from importlib.metadata import distributions
installed = {item.name for item in distributions()}
print('documents', sorted(installed))
assert installed == {'amoeba-tools', 'amoeba-core', 'amoeba-sdk', 'amoeba-example-python'}
PY
(cd independent && "$work/env/bin/python" -IB -m unittest discover -v)
if [ -n "$lsp" ]; then
    uv pip install --no-index --find-links "$lsp" --python env/bin/python --require-hashes -r editor/requirements.txt
    uv pip check --python env/bin/python
    export AMOEBA="$work/env/bin/amoeba" HOME="$work" XDG_STATE_HOME="$work/state" XDG_CACHE_HOME="$work/cache"
    (cd editor && AMOEBA_CASE=python timeout 60s nvim --headless -u NONE -i NONE -n -l editor.lua)
fi
if [ -n "$lark" ]; then
    uv build --no-build-isolation --python "$(command -v python3)" --wheel --out-dir dist c
    uv venv --no-project --python "$(command -v python3)" derived
    uv pip install --no-index --find-links "$lsp" --python derived/bin/python --require-hashes -r editor/requirements.txt
    uv pip install --no-index --find-links "$dist" --python derived/bin/python "$lark" \
        amoeba-tools amoeba-core amoeba-frontend dist/amoeba_example_c-*.whl
    uv pip check --python derived/bin/python
    (cd check && "$work/derived/bin/python" -IB -m unittest discover -v)
    export AMOEBA="$work/derived/bin/amoeba"
    for lang in c factory; do
        (cd editor && AMOEBA_CASE="$lang" timeout 60s nvim --headless -u NONE -i NONE -n -l editor.lua)
    done
fi
if [ -n "$mermaid" ]; then
    for env in env derived; do
        uv pip install --no-index --find-links "$(dirname "$lark")" --python "$env/bin/python" --require-hashes -r mermaid.txt
        uv pip install --no-index --find-links "$dist" --python "$env/bin/python" amoeba-python amoeba-lean amoeba-mermaid
        uv pip check --python "$env/bin/python"
    done
    for lang in python c factory; do
        env=derived
        if [ "$lang" = python ]; then env=env; fi
        (cd "test-$lang" && AMOEBA_CASE="$lang" "$work/$env/bin/python" -IB -m unittest discover -v)
    done
    for name in control direct; do
        cmp "test-factory/$name.mmd" "test-python/$name.mmd"
        cmp "test-factory/$name.mmd" "test-c/$name.mmd"
    done
    BUN_INSTALL_CACHE_DIR="$work/cache" bun --no-install check.mjs "$mermaid" test-*/*.mmd
fi
