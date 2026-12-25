#!/bin/sh
# Rehearse the local 0.1.0 launcher transfer. Never modify the caller's environment.
set -eu
old=$(cd "${1:?old wheel directory}" && pwd)
new=$(cd "${2:?new wheel directory}" && pwd)
lark=${LARK_WHEEL:?set LARK_WHEEL to the offline Lark wheel}
case "$lark" in /*) ;; *) lark="$PWD/$lark" ;; esac
work=$(mktemp -d /var/tmp/amoeba-launcher.XXXXXXXX)
echo "Launcher: $work"
cp examples/retry/cases/orders.al examples/retry/timeout-success.json "$work/"
cd "$work"
unset VIRTUAL_ENV PYTHONPATH
export TMPDIR="$work" UV_OFFLINE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
uv venv --no-project --python "$(command -v python3)" env
pip_in_env() {
    uvx --offline --from 'pip==26.3.1' pip --python "$work/env/bin/python" "$@"
}
verify() {
    pip_in_env check
    env/bin/amoeba simulate orders.al --entry 本月订单 --external 客户端.查询 --timeout-field 超时 \
        --scenario timeout-success.json --json >"$1.json"
    env/bin/python -IB - "$1" <<'PY'
from importlib.metadata import distributions
import json
from pathlib import Path
import sys

expected = sys.argv[1]
report = json.loads(Path(expected + '.json').read_bytes())
assert report['result'] == 'S' and not report['remaining']
assert [event['response'] for event in report['events']] == ['T', 'S']
launcher = Path('env/bin/amoeba').resolve(strict=True)
owners = [d.name for d in distributions() for f in d.files if f.name == 'amoeba' and f.locate().resolve() == launcher]
assert owners == [expected], owners
print('launcher owner:', expected)
PY
}
pip_in_env install --no-index --find-links "$old" "$lark" amoeba-cli
verify amoeba-cli
pip_in_env install --no-index --find-links "$new" --force-reinstall "$lark" amoeba-cli
# pip can remove the replacement script when it processes the old CLI's RECORD.
if [ ! -x env/bin/amoeba ]; then echo 'Old uninstall removed the replacement launcher'; fi
pip_in_env install --no-index --find-links "$new" --force-reinstall --no-deps amoeba-tools
verify amoeba-tools
# Remove the new owner first when reverting to the former owner in this scratch environment.
pip_in_env uninstall -y amoeba-tools
pip_in_env install --no-index --find-links "$old" --force-reinstall "$lark" amoeba-cli
verify amoeba-cli
