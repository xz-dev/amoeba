#!/bin/sh
# Use only the supplied wheels and the example files. Run from the distribution root.
set -eu
dist=$(cd "$1" && pwd)
lark=$2
case "$lark" in /*) ;; *) lark="$PWD/$lark" ;; esac
echo "c629b661023a014c37da873b4ff58a817398d12635d3bbb2c5a03be7fe5d1e12  $lark" | sha256sum -c -
work=$(mktemp -d /var/tmp/amoeba-languages.XXXXXXXX)
echo "Dialects: $work"
unset PYTHONPATH VIRTUAL_ENV
export TMPDIR="$work" UV_OFFLINE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
mkdir "$work/independent" "$work/combined"
cp examples/dialects/personal_python.py examples/dialects/test_python.py "$work/independent/"
cp examples/dialects/*.py examples/dialects/choose.c "$work/combined/"
cd "$work"
python3 -V
cc --version
for stage in independent combined; do
    uv venv --no-project --python "$(command -v python3)" "$stage/env"
    py="$work/$stage/env/bin/python"
    set -- "$dist"/amoeba_sdk-*.whl
    if [ "$stage" = combined ]; then
        set -- "$@" "$dist"/amoeba_frontend-*.whl "$lark"
    fi
    uv pip install --no-index --python "$py" "$@"
    "$py" -IB - "$stage" <<'PY'
import sys
from importlib.metadata import distributions
expected = {'amoeba-sdk'}
if sys.argv[1] == 'combined':
    expected.update({'amoeba-frontend', 'lark'})
installed = {p.name for p in distributions()}
print(sys.argv[1], sorted(installed))
assert installed == expected
PY
    (cd "$stage" && "$py" -IB -m unittest discover -v)
done
