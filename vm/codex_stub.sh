#!/bin/bash
# stand-in for Codex in tests: follows the documented CLI contract
case "$1 $2" in
 "login status") [ -f ~/.codex/auth.json ] && echo "Logged in using an API key" && exit 0; echo "Not logged in" >&2; exit 1;;
 "login --with-api-key") read -r k; mkdir -p ~/.codex; [[ $k == sk-* ]] || { echo "bad key"; exit 1; }; echo "{\"k\":\"$k\"}" > ~/.codex/auth.json; echo "Successfully logged in"; exit 0;;
 "logout "*) rm -f ~/.codex/auth.json; exit 0;;
esac
if [ "$1" = exec ]; then echo "ARGS $*" >> /tmp/codex-args; p=$(cat)
 echo '{"type":"thread.started","thread_id":"t-1"}'; echo '{"type":"turn.started"}'
 echo '{"type":"item.started","item":{"id":"i1","type":"command_execution","command":"bash -lc '"'uname -a'"'","status":"in_progress"}}'; sleep 1
 echo '{"type":"item.completed","item":{"id":"i1","type":"command_execution","command":"bash -lc '"'uname -a'"'","status":"completed","aggregated_output":"Linux"}}'
 echo "{\"type\":\"item.completed\",\"item\":{\"id\":\"i2\",\"type\":\"agent_message\",\"text\":\"Codex here. You asked: $p\"}}"
 echo '{"type":"turn.completed","usage":{"input_tokens":1}}'; exit 0; fi
echo "codex interactive stub"; exec bash --norc
