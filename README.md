# ModusOS

**Software is dead. Just ask.** · [Español](README.es.md)

For fifty years we adapted to programs: find one, install it, learn it, live with what it can't do.
That made sense when writing software was hard. It isn't anymore. An AI can build what you need, when you need it,
the way you want it.

What was missing is a computer **prepared for that**. ModusOS is that computer. It starts almost empty. You say what you
need, and an agent (Claude Code or Codex) installs it, builds it, or changes the system itself while you watch.

![Asking for a widget and watching it appear](docs/img/demo.gif)

## How it works

```mermaid
flowchart LR
    You(["You ask"]) --> Agent["Agent<br/>Claude Code or Codex"]
    Agent -->|"your desktop and files"| Desktop["Desktop<br/>changes live"]
    Agent -->|"system changes"| Guard{"Guard"}
    Guard -->|"you approve"| System["System<br/>apps, services, settings"]
    Guard -.->|"always refused"| Kernel["Kernel<br/>and boot"]
    Desktop --> Undo["Undo"]
    System --> Undo
```

1. **You ask.** Press `Super + Space` and write it in your own words.
2. **The agent does it.** The whole desktop is plain, editable code that reloads as it is saved.
3. **You stay in control.** Anything that touches the system needs your approval, and can be undone.

Underneath is a stock Debian 13 kernel. The agent can change everything except that.

## A look around

| | |
|---|---|
| ![](docs/img/welcome.png) **Hello.** Boots in seconds to a short welcome | ![](docs/img/engine.png) **Choose your agent.** Downloaded straight from its maker |
| ![](docs/img/signin.png) **Sign in** with a plan or an API key. Without one, there is no desktop | ![](docs/img/request.png) **Ask.** This weather card did not exist a moment ago |
| ![](docs/img/parallel.png) **Several at once.** Each request is its own window, up to six in parallel | ![](docs/img/approval.png) **You approve.** A dialog the agent cannot click |
| ![](docs/img/activity.png) **Undo anything.** One change, or the whole system | ![](docs/img/terminal.png) **Full terminal** for interactive sessions |
| ![](docs/img/system.png) **Your computer** at a glance | ![](docs/img/kernel.png) **Kernel updates by hand**, with a button or `modus kernel update` |

<sub>Captured in a virtual machine. The desktop, the agent program and the approvals are real; the model's answers were scripted for the test.</sub>

## Is it safe?

An AI with control of a computer needs limits that do not depend on the AI behaving well:

- The agent is a normal user. It has no administrator password and no sudo.
- System changes go through a guard that classifies them, asks you, takes a snapshot, and runs them in a sandbox.
- The approval dialog belongs to a different user and needs a real key press or click. Simulated ones are rejected.
- Kernel, boot files, raw disks and the guard itself are read-only to the agent, even for something you approved.
- If it breaks the desktop, the desktop restores itself.

It is not magic: what you approve runs as administrator, and services it installs keep running outside the sandbox. Read before you approve.

## Try it

**[Download the ISO](https://github.com/missingus3r/ModusOS/releases/latest)** and start it in a virtual machine or from a USB stick
(4 GB of memory recommended).

Or build it yourself on Debian or Ubuntu (no root needed for the build itself):

```bash
sudo apt install mmdebstrap debian-archive-keyring mtools xorriso squashfs-tools dosfstools python3-cairo
build/base.sh && build/image.sh        # out/modusos-1.0.iso
vm/create-libvirt.sh                   # optional: a ready virtual machine in virt-manager
```

Boots on UEFI (Secure Boot included) and BIOS. Use it live or press **Install on this computer** (this erases the disk you pick).

| Keys | |
|---|---|
| `Super + Space` | new request |
| `Super + Enter` | panel: terminal, activity, apps, settings |
| `Super + A` / `L` / `Q` | apps / lock / close window |

## Status

An experiment, version 1.0. Tested in virtual machines, not yet on many real computers. Claude Code has been tested with its real
program against a scripted API; signing in with a plan has been tested up to the login page. Codex follows its published
documentation and has only been tested with a stand-in. NVIDIA cards run with basic graphics.

More detail in [docs/DESIGN.md](docs/DESIGN.md). 

## License

[MIT](LICENSE) for ModusOS itself. The ISO also contains Debian packages, each under its own license. Not affiliated with Anthropic, OpenAI or Debian.
