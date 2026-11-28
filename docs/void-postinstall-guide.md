# Void Linux post-install fixes

Fixes for a fresh Void Linux install (runit + turnstiled + niri) on an Intel
Core Ultra laptop (SOF audio). Everything user-level is already applied via
`config/service/` in this repo; the root-level steps are in section 3.

## 1. Logging: socklog

Void ships with **no syslog daemon at all**, and `dmesg` is restricted to
root, so a fresh install has effectively no logs. The Void Handbook says:

> socklog(8) is a syslog implementation from the author of runit(8).
> **Use socklog if you're not sure which syslog implementation to use.**

— [Void Handbook: Logging](https://docs.voidlinux.org/config/services/logging.html)

(`rsyslog` and `metalog` are also packaged, but socklog integrates natively
with runit: one `socklog-unix` service for `/dev/log` + `svlogd` file
rotation, one `nanoklogd` service that drains `/dev/kmsg` into
`/var/log/socklog/kernel/current` — which is also how you get kernel logs
without root.)

Setup (needs root):

```sh
sudo xbps-install -S socklog-void   # daemon is 'socklog'; services live in -void
sudo ln -s /etc/sv/socklog-unix /var/service/
sudo ln -s /etc/sv/nanoklogd /var/service/
sudo usermod -aG socklog $USER      # read logs without root; re-login after
```

- Logs: `/var/log/socklog/<service>/current`, conveniently read with
  `svlogtail` (e.g. `svlogtail kernel`, `svlogtail everything` — without root
  once you're in the `socklog` group).
- Make sure no other syslog daemon is enabled alongside it.

## 2. Audio on Core Ultra (SOF) with PipeWire/turnstiled

The stack, bottom to top — each layer must work before the next one sees
anything:

```
sof-firmware ──► kernel SOF drivers ──► ALSA card ──► udev (node perms/ACLs)
      (snd_sof_pci_intel_mtl/lnl, soundwire)           ──► wireplumber
                                                          ──► pipewire
                                                            ──► pipewire-pulse ──► apps
```

On this machine the kernel side was **fine** (card registered, modules
loaded, `sof-firmware` + `alsa-ucm-conf` installed, kernel 6.18). The
breakage was entirely above ALSA:

### 2a. PipeWire was running without WirePlumber and pipewire-pulse

`pipewire` alone creates the media graph but **no session manager = no
devices**: `wpctl status` shows empty Devices/Sinks/Sources. PulseAudio
clients additionally need `pipewire-pulse`. Fixed by adding the user
services (see 2d).

### 2b. udev missed the sound card's hotplug at boot

Symptom: `/dev/snd/controlC0`, `pcmC0D0p`, ... owned `root:root` mode
`0600`, and `udevadm info -q property -n /dev/snd/controlC0` shows an empty
udev database (no `TAGS=:uaccess:` etc.). The virtual `seq`/`timer` nodes
are correct (`root:audio 0660` + ACL) — proving rules are fine, the card's
events were simply lost. WirePlumber discovers cards **via udev**, so with
an empty database it sees nothing even though the card exists.

Fix (needs root):

```sh
sudo udevadm trigger --subsystem-match=sound
```

Verify: `ls -l /dev/snd` → `crw-rw----+ root audio` (the `+` is the
elogind session ACL), and devices appear in `wpctl status` within a few
seconds (WirePlumber monitors udev; if not, `sv restart ~/.config/service/wireplumber`).
A full `sudo udevadm trigger` also repairs any other missed devices.

### 2c. Broken user services (details for other machines)

- `dbus` service used symlinks named `dbus.run`/`dbus.check` — runsv only
  accepts `run`/`check`, so the session bus never came up and
  `~/.config/service-env/` stayed empty (every service started without
  `DBUS_SESSION_BUS_ADDRESS`).
- `xdg-desktop-portal` ran `exec ... xdg-desktop-portal` via `PATH`, but
  the binary is in `/usr/libexec`, which turnstiled's minimal service PATH
  lacks → crash loop. Use the absolute path.

### 2d. The turnstiled user-service setup (now in `config/service/`)

Void's `turnstiled` uses its **runit backend** (`/etc/turnstile/turnstiled.conf`:
`backend = runit`): it spawns a per-user `runsvdir` over
`~/.config/service`, exposes `$TURNSTILE_ENV_DIR` (`~/.config/service-env`,
wired in via `chpst -e`), and decides login readiness via the
`turnstile-ready` service (`/etc/turnstile/backend/runit.conf`).

Services in this repo (runit-style `run` scripts, plus one `conf`):

| service             | role                                                        |
|---------------------|-------------------------------------------------------------|
| `dbus`              | session bus at `/run/user/<uid>/bus`; writes `DBUS_SESSION_BUS_ADDRESS` into the env dir so later services inherit it |
| `pipewire`          | media graph                                                 |
| `pipewire-pulse`    | PulseAudio-compatible socket for apps                       |
| `wireplumber`       | session/policy manager — creates devices/sinks/sources      |
| `xdg-desktop-portal`| portal frontend (absolute `/usr/libexec` path)              |
| `noctalia`          | desktop shell; waits for the bus + niri's IPC socket and derives `WAYLAND_DISPLAY` from it, so it only starts after the compositor |
| `gcr-ssh-agent`     | session SSH agent from the `gcr` package (gcr 4.4: a proxy around `/usr/bin/ssh-agent` with gcr-backed key storage and prompt UI); listens at `/run/user/<uid>/gcr/ssh`, waits for `DBUS_SESSION_BUS_ADDRESS` to land in the env dir before starting, then publishes `SSH_AUTH_SOCK` via the env dir and `dbus-update-activation-environment`. For apps spawned by niri, `SSH_AUTH_SOCK` is set directly in `config/niri/config.kdl` (`environment` block) — the env-dir import races the service on first login, and turnstile only imports the env dir once at readiness. Don't run `gcr-ssh-agent` manually with the same `-d` dir: it unlinks the service's socket file — `sv restart` the service to recover |
| `turnstile-ready`   | **only `conf` is tracked** (`core_services="dbus"`, so login blocks until the bus is up). The `run` script is (re)generated by turnstile at every login (`/usr/libexec/turnstile/runit`) — do not track it, and never symlink it into the repo or the backend will overwrite the repo file |

Manage with `sv status|start|restart ~/.config/service/<name>`.

`install.conf.yaml` links these with a files-only glob
(`config/service/*/*`, excluding `supervise/`) and excludes `config/service`
from the `~/.config/` glob, so no directory-level symlinks are created and
runsv `supervise/` runtime dirs never land in the repo. Adding a service is
just dropping `config/service/<name>/run` into the repo.

### 2e. Verify + troubleshooting

```sh
wpctl status                    # Audio → Devices/Sinks populated
pactl info                      # "Server Name: PulseAudio (on PipeWire ...)"
sudo dmesg | grep -iE 'sof|soundwire'   # firmware load (root, or use svlogtail kernel)
speaker-test -c 2               # alsa-utils
wpctl set-mute @DEFAULT_AUDIO_SINK@ 0   # SOF cards often come up muted
```

| symptom | cause | fix |
|---|---|---|
| no Devices in `wpctl`, `/dev/snd/*` is `root:root 600` | udev missed events | `sudo udevadm trigger --subsystem-match=sound` |
| no card in `/sys/class/sound`, dmesg: `Direct firmware load ... intel/sof/... failed` | `sof-firmware` missing | `sudo xbps-install sof-firmware`, reboot |
| Devices listed but "Unavailable" | perms | user in `audio` group, `elogind` service running, then re-trigger |
| Sinks exist, apps silent | `pipewire-pulse` down | `sv start ~/.config/service/pipewire-pulse` |
| sound at low level / nothing audible | ALSA muted | `alsamixer`, `wpctl set-mute @DEFAULT_AUDIO_SINK@ 0` |
| services die at logout | turnstile policy | `linger = yes` in `/etc/turnstile/turnstiled.conf` or `touch /var/lib/turnstiled/linger/$USER` |

## 3. Remaining root-level steps for this machine

```sh
sudo udevadm trigger --subsystem-match=sound
sudo xbps-install -S socklog-void
sudo ln -s /etc/sv/socklog-unix /var/service/
sudo ln -s /etc/sv/nanoklogd /var/service/
sudo usermod -aG socklog davi
```

Then re-login (group + full session re-setup) and check `wpctl status`,
`ls -l /dev/snd`, and `svlogtail everything`.

## 4. EFISTUB: sync kernel + initramfs to the ESP (kernel hooks)

This firmware only loads `*.efi` files from the ESP, while Void installs
kernels to `/boot`. The firmware boot entry loads
`\EFI\void\vmlinuz-<ver>.efi` with `initrd=\EFI\void\initramfs-<ver>.img`,
so the hooks keep `/boot/efi/EFI/void/` in sync. Kernel packages run
executable hooks in `/etc/kernel.d/{pre,post}-{install,remove}/` in name
order, with arguments `$1 pkgname` (e.g. `linux6.18`) and `$2 version`
(e.g. `6.18.59_1`). The dracut hook (`20-initramfs`) runs first, so the
initramfs exists by the time the copy hooks run. Hooks live in
`kernel-hooks/` in this repo:

- `post-install/40-efistub-copy` — copies `/boot/vmlinuz-<ver>` to
  `/boot/efi/EFI/void/vmlinuz-<ver>.efi` and the initramfs to the same
  directory (creates it if needed; skips safely if the ESP is not mounted).
- `post-install/50-efistub-nvram` — creates/recreates the firmware boot entry
  (`Void Linux with kernel <major>`) with loader
  `\EFI\void\vmlinuz-<ver>.efi` and `initrd=\EFI\void\initramfs-<ver>.img`,
  preserving its boot-order position even if its boot number changes. Skips
  NVRAM changes if the ESP or copied files are unavailable. Replaces the
  packaged `50-efibootmgr` hook, which would otherwise rewrite the entry on
  every kernel update to point at `/vmlinuz-<ver>` on the ESP root — wrong
  directory, no `.efi`. Reads `DISK`, `PART`, `OPTIONS` from
  `/etc/default/efibootmgr-kernel-hook`.
- `post-remove/40-efistub-copy` / `post-remove/50-efistub-nvram` — delete the
  ESP copies and update the firmware entry when a kernel package is removed.
  The NVRAM hook only touches an entry pointing at the removed version: it
  recreates the entry for the latest remaining kernel in the same series, or
  deletes it when none remain. Entries for other series are left alone, so old
  kernels can be removed safely after a major upgrade.

Install / update (needs root):

```sh
cd ~/projects/dotfiles
sudo install -Dm755 kernel-hooks/post-install/40-efistub-copy /etc/kernel.d/post-install/40-efistub-copy
sudo install -Dm755 kernel-hooks/post-install/50-efistub-nvram /etc/kernel.d/post-install/50-efistub-nvram
sudo install -Dm755 kernel-hooks/post-remove/40-efistub-copy /etc/kernel.d/post-remove/40-efistub-copy
sudo install -Dm755 kernel-hooks/post-remove/50-efistub-nvram /etc/kernel.d/post-remove/50-efistub-nvram
sudo sed -i 's/^MODIFY_EFI_ENTRIES=1/MODIFY_EFI_ENTRIES=0/' /etc/default/efibootmgr-kernel-hook
```

Apply to the currently installed kernel without reinstalling it:

```sh
sudo /etc/kernel.d/post-install/40-efistub-copy linux6.18 6.18.59_1
sudo /etc/kernel.d/post-install/50-efistub-nvram linux6.18 6.18.59_1
sudo rm -f /boot/efi/vmlinuz-6.18.59_1 /boot/efi/initramfs-6.18.59_1  # stale ESP-root copies
ls -l /boot/efi/EFI/void/
sudo efibootmgr -v                        # entry should point to \EFI\void\vmlinuz-...efi
```
