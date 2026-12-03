# 01 · Environment: a Linux lab on a Mac

## Goal

Get a machine that can run a whole network of routers. The project needs **real Linux** because the
routers rely on Linux kernel features (MPLS forwarding, tunnels, traffic shaping) that macOS does not
have and that sandboxed environments like Google Colab do not allow.

## Concepts

### Virtual machine (VM)
A complete computer emulated in software, running as an app. Here, an Ubuntu Linux VM runs inside
the Mac. Everything else lives inside that VM.

### Container
A very lightweight isolated compartment inside Linux. Each container gets its own **network
namespace**: its own interfaces, IP addresses and routing table, exactly as if it were a separate
machine. That is what lets one container behave like one router. Containers are far lighter than
VMs, so dozens fit comfortably.

### containerlab
A tool that reads one YAML file ("these routers exist, wired like this") and builds the whole
network in seconds: it starts the containers and joins them with **veth pairs** — virtual Ethernet
cables with one end in each container. It tears everything down just as fast.

### FRRouting (FRR)
Open-source routing software used in production networks. It is a suite of separate programs
(daemons), one per protocol: `ospfd`, `bgpd`, `isisd`, `ldpd`, `bfdd`, plus `zebra`, which installs
routes into the Linux kernel. Its command line, `vtysh`, looks and feels like a Cisco router CLI.

### Kernel modules
Optional pieces of the Linux kernel that can be loaded on demand. MPLS forwarding and GRE/IP-in-IP
tunnels live in the kernel, so their modules must be loaded on the VM itself — containers cannot
load modules. The routing software *decides*; the kernel *forwards*.

**To go deeper:** the [containerlab documentation](https://containerlab.dev/),
the [FRR user guide](https://docs.frrouting.org/), and video searches such as
*"Linux network namespaces explained"* and *"veth pairs Linux"*.

## Topology

```mermaid
flowchart TB
    mac["macOS · MacBook Air M4 · 24 GB"]
    utm["UTM (hypervisor)"]
    ubuntu["Ubuntu Server (ARM64) · 12 GB RAM · 6 cores · 80 GB disk"]
    docker["Docker + containerlab"]
    routers["FRR routers, hosts, DNS/DHCP server (one container each)"]
    mac --> utm --> ubuntu --> docker --> routers
```

## What I built

| Step | Command / action | What it does |
|---|---|---|
| Hypervisor | Installed **UTM** | Free, open-source app that runs the Linux VM. VMware Fusion was the alternative; UTM won on setup simplicity. |
| OS | Ubuntu Server for ARM64, OpenSSH enabled | ARM64 because the M4 chip is ARM; SSH so the Mac's Terminal can control the VM (copy/paste works there). |
| Access | `ssh chubbi@192.168.64.2` | Controls the VM from the Mac's own Terminal. |
| MPLS modules | `sudo modprobe -a mpls_router mpls_iptunnel` + a file in `/etc/modules-load.d/` | Loads the kernel's MPLS support now and on every boot. |
| Tooling | `sudo apt install -y docker.io git python3-venv python3-pip golang-go` | Docker (containers), Git, Python tooling, Go. |
| Permissions | `sudo usermod -aG docker $USER`, `sudo usermod -aG clab_admins $USER` | Run Docker and containerlab without `sudo` each time. |
| containerlab | `bash -c "$(curl -sL https://get.containerlab.dev)"` | Installed version 0.82.0. |
| Git | SSH key (`ssh-keygen -t ed25519`) added to GitHub; commits use the GitHub "noreply" email | The VM can push to GitHub; a real email address never appears publicly in commits. |
| Router image | Pinned a specific FRR version tag instead of `latest` | The lab behaves identically every time it is rebuilt. |

## Verification

```text
$ lsmod | grep mpls
mpls_gso               12288  0
mpls_iptunnel          16384  0
mpls_router            49152  1 mpls_iptunnel
ip_tunnel              36864  1 mpls_router

$ docker run --rm hello-world
Hello from Docker!  ... (arm64v8)
```

Both MPLS modules are loaded, and Docker works on the ARM architecture.

## What went wrong

**Only one of two kernel modules loaded.** The first attempt used
`modprobe mpls_router mpls_iptunnel`. Without the `-a` flag, `modprobe` loads only the *first* module
and treats the following words as settings for it, so `mpls_iptunnel` was silently skipped.
The fix was `modprobe -a`. See the [troubleshooting log](troubleshooting-log.md#1-only-one-kernel-module-loaded).

## Lessons

- Check every prerequisite that could sink the project **before** building on it. MPLS support was
  verified on day one.
- Pin versions (FRR image tag, tools). A lab that silently changes underneath you cannot produce
  reproducible measurements later.
