#!/bin/sh
# POSIX launcher shared by cron and manual recovery runs.
set -eu

_ff_runtime_home=${FAMILYFUND_RUNTIME_HOME:-/home/ec2-user}
_ff_repo="$_ff_runtime_home/familyfund"
_ff_env="$_ff_runtime_home/familyfund.env"
_ff_log="$_ff_runtime_home/logs/push.log"

# Capture environment-loading failures as well as Python output.
exec >>"$_ff_log" 2>&1
set -a
. "$_ff_env"
set +a
cd "$_ff_repo"
exec timeout 660 "$_ff_runtime_home/familyfund-venv/bin/python" "$_ff_repo/scripts/daily_push.py"
