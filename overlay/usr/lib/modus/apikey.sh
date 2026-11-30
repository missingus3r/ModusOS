#!/bin/sh
# apiKeyHelper: prints the key saved at sign-in. $1 = claude | codex
exec cat "${XDG_CONFIG_HOME:-$HOME/.config}/modus/keys/$1"
