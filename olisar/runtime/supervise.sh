#!/bin/bash
# Keeps the Olisar bots in this account's home folder running, on a Mac that's their server.
# launchd starts it when the Mac starts up (see olisar/runtime/native.py), and the app replaces
# it here, in ~/.olisar-server, whenever it changes. One runs per account, for all of its bots.
#
# A bot is a folder called olisar or olisar-<id> with a server.json, and it's meant to be on
# unless there's a file called off in it. Written for bash 3.2, the newest macOS has.
umask 077
here="$(cd "$(dirname "$0")" && pwd)" || exit 1
base="$(dirname "$here")"
cd "$base" || exit 1

on() { [ -f "$1/server.json" ] && [ ! -e "$1/off" ]; }

pause() { sleep "$1" & wait $!; }  # unlike a plain sleep, a signal ends it

keep() {  # keep <folder>: run its bot, again each time it exits, for as long as it's on
  local child="" tag exe began
  trap 'trap "" TERM INT; [ -n "$child" ] && kill -TERM "$child" 2>/dev/null && wait "$child"; exit 0' TERM INT
  while on "$1"; do
    began=$SECONDS
    tag="$(sed -n 's/.*"tag": *"\([^"]*\)".*/\1/p' "$1/server.json")"
    exe="$1/app/$tag/backend/olisar-backend"
    if [ -n "$tag" ] && [ -x "$exe" ]; then
      mkdir -p "$1/logs"
      cp "$1/logs/console.log" "$1/logs/console-before.log" 2>/dev/null  # why the last run ended
      "$exe" --server-run "$1" </dev/null >"$1/logs/console.log" 2>&1 &
      child=$!
      wait "$child"
      child=""
    fi
    while on "$1" && [ $((SECONDS - began)) -lt 10 ]; do pause 1; done
  done
}

dirs=(); pids=(); awake=""

stop_all() {
  trap "" TERM INT
  kill -TERM ${pids[@]+"${pids[@]}"} $awake 2>/dev/null
  wait
  exit 0
}
trap stop_all TERM INT

while :; do
  any=""
  for d in "$base"/olisar "$base"/olisar-*; do
    on "$d" || continue
    any=1
    i=0
    while [ $i -lt ${#dirs[@]} ] && [ "${dirs[$i]}" != "$d" ]; do i=$((i + 1)); done
    if [ $i -eq ${#dirs[@]} ] || ! kill -0 "${pids[$i]}" 2>/dev/null; then
      keep "$d" &
      dirs[$i]="$d"; pids[$i]=$!
    fi
  done
  # The display can still sleep. -w: it doesn't outlive this script, however that ends.
  if [ -n "$any" ] && { [ -z "$awake" ] || ! kill -0 "$awake" 2>/dev/null; }; then
    caffeinate -is -w $$ &
    awake=$!
  elif [ -z "$any" ] && [ -n "$awake" ]; then
    kill "$awake" 2>/dev/null
    awake=""
  fi
  pause 2
done
