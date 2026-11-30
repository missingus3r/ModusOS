# ModusOS — design

An operating system you change by asking. A stock, untouched Debian kernel at the bottom, a small
native GUI on top, and a coding agent (Claude Code, or Codex) in between that can install, configure
and rewrite everything except the kernel.

## Goals
- Boot to a fluid, minimal GUI with nothing preinstalled but what is needed to sign in.
- No engine account, no desktop: sign-in (plan or API key) is the first step.
- Requests in their own windows (Super+Space), several in parallel, and a central panel with interactive
  terminals, history and settings.
- The agent can change the whole OS live, **safely**: least privilege, human approval that the agent
  cannot forge, automatic snapshots, one-click undo.
- Runs live from ISO and installs to disk. UEFI (Secure Boot, signed shim) and BIOS.

## Non-goals
- Writing a kernel, a package format or an app store. An office suite, media stack, etc. are things you ask for.

## Approaches considered
| Layer | Options | Choice |
|---|---|---|
| Base | Alpine (smaller, musl), Arch (rolling), **Debian 13** | Debian: stable signed kernel, widest software compatibility for an agent that must install anything |
| Compositor | labwc (no animations), sway (tiling), **Wayfire** | Wayfire: animations, live-reloaded config, JSON IPC |
| Shell | Web shell, Qt/QML, **GTK4 + Python** | Native speed, interpreted so it is editable live, CSS hot reload, small |
| Browser | Firefox (250 MB), **WebKitGTK minimal browser** | Only needed for login; the agent installs a full browser on request |
| Root access for the agent | sudo NOPASSWD, **broker** | Broker: policy + sandbox + snapshot + approval |

## Processes
```
 kernel (Debian signed, held)                     ── never modified
 systemd
  ├─ modusd            root   /run/modus/broker.sock   policy · sandbox · snapshots · approvals
  │    └─ modus-guard  uid _modusguard               approval dialog on the user's Wayland display
  └─ greetd → modus-session (user)
       └─ wayfire
            ├─ modus-agentd  user   $XDG_RUNTIME_DIR/modus/agent.sock   runs `claude -p` / `codex exec`
            └─ modus-shell   user   ~/.modus/shell    bar · prompt · panel · onboarding  (hot-reloaded)
```

## Security model
1. The agent runs as the desktop user, never as root, and has no sudo.
2. Root work goes through `modus root -- <command>` → `modusd`:
   - `deny`   kernel, bootloader, module loading, raw disks, Modus's own guard files, policy
   - `ask`    anything that changes the system (default)
   - `allow`  read-only queries (and, on Autopilot, routine package/service work)
   Allowed commands run in a transient systemd unit with `/boot`, `/usr/lib/modules`, `/usr/lib/modus`,
   `/etc/modus`, … read-only, no module loading, no raw I/O, no block devices.
3. Approval dialogs are spawned by `modusd` under a *different uid*. The agent cannot click, ptrace or
   answer them; the answer travels on a pipe owned by root. Critical actions also need the user's password.
4. Tool calls made by the engine itself pass a root-owned PreToolUse hook (managed settings), which fails closed.
5. A btrfs snapshot is taken before each task that changes the system; `~/.modus` (the whole UI) is a git
   repository committed after each step of each request, so one request can be undone without touching others.
6. A shell the agent broke is rolled back automatically by the supervisor (3 crashes in 60 s).

Limits, stated plainly: this protects against mistakes and prompt injection, not against a determined
attacker to whom the human grants root. A command approved by the human runs as root.

## Live editability
`~/.modus/` — `theme.css`, `config.json`, `widgets/*.py` reload in place; `shell/*.py` restarts the shell in
under a second (tasks keep running in `modus-agentd`); `wayfire.ini` is reloaded by the compositor.
