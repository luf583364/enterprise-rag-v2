#!/bin/bash
# Finder opens a login shell; load nvm when Node is not already on PATH.
if ! command -v node >/dev/null 2>&1 && [ -s "$HOME/.nvm/nvm.sh" ]; then
    . "$HOME/.nvm/nvm.sh"
fi
script_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
for candidate in python3.12 python3.11 python3.13 python3.14 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        "$candidate" "$script_dir/start_local.py" "$@"
        result=$?
        if [ "$result" -ne 0 ] && [ "$result" -ne 130 ] && [ -t 0 ]; then
            read -r -p '启动失败，按回车关闭窗口……'
        fi
        exit "$result"
    fi
done
echo '需要 Python 3.11+，请安装后重新运行。' >&2
if [ -t 0 ]; then read -r -p '按回车关闭窗口……'; fi
exit 1
