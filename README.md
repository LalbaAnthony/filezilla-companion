# FileZilla Companion

FileZilla Companion is a smoll tool that enhances the user experience of FileZilla by providing quick access to the sites saved in the FileZilla site manager. Its main command lets users select a server and automatically opens a terminal window to connect via SSH, copying the password to the clipboard for convenience. It can also clean up the site manager by finding duplicated, broken or ambiguous sites, import FTP and SFTP sites from a Bitwarden vault, deploy an SSH key to the servers of your choice, and export SFTP sites to `~/.ssh/config`.

## Requirements

- Python 3.9+
- An OpenSSH client (`ssh`)
- FileZilla with at least one saved site, except for the Bitwarden import
- The [Bitwarden CLI](https://bitwarden.com/help/cli/) (`bw`) on PATH, only for the Bitwarden import

## Installation

The package is installed in editable mode from the cloned repository, so a `git pull` is enough to update it, unless it changes `pyproject.toml` (a new dependency or command): run the install command again then.

### Windows

1. Install Python if not already installed. You can download it from [python.org](https://www.python.org/downloads/). Ensure that Python is added to your system's PATH during installation.

2. Install pip if not already installed:
    ```sh
    python -m ensurepip --upgrade --user
	# OR
	python -m pip install --upgrade pip
    ```

3. Install the package:
    ```sh
    cd filezilla-companion
    python -m pip install -e .
    ```
    This installs the `filezilla-companion` command in Python's `Scripts` directory. If pip warns that this directory is not on PATH, add it, or run `python -m filezilla_companion` instead.

### Debian

Debian 11 (bullseye) and later. Debian has no `python` command and blocks system-wide `pip install` (PEP 668), so the package goes in a virtual environment.

Install and run it as the user whose FileZilla sites you manage, not as root: `sitemanager.xml` and the keys of `--deploy-key` are looked up in the home directory of the user running the command, `/root` for root. A `pip install` run as root in your clone also leaves root-owned files in the repository and in `.venv` that make your next one fail; `sudo chown -R "$USER": .` from the repository root repairs it. Only the link of step 3 needs `sudo`.

1. Install the system packages:
    ```sh
    sudo apt install python3 python3-venv openssh-client xclip
    ```
    `xclip` copies the password to the clipboard. On a Wayland session, `wl-clipboard` works too. Without either, the password is not copied and everything else works.

2. Create a virtual environment and install the package:
    ```sh
    cd filezilla-companion
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e .
    ```
    Upgrading pip is required on Debian 11: its pip 20.3 cannot install a `pyproject.toml`-only package in editable mode.

3. Optionally, make the command available from any directory. Run this from the repository root, as in step 2: from anywhere else, `$PWD` points to the wrong directory and the link leads nowhere (`filezilla-companion: command not found`).
    ```sh
    sudo ln -s "$PWD/.venv/bin/filezilla-companion" /usr/local/bin/filezilla-companion
    ```
    The link runs the virtual environment's Python from anywhere and keeps working after a `git pull`; recreating or moving `.venv` breaks it. Without `sudo`, put the link in `~/.local/bin` instead: Debian's default `~/.profile` adds that directory to PATH at login once it exists.

## Usage

```sh
# Windows
filezilla-companion
# Debian, from the repository root
.venv/bin/filezilla-companion
# Debian, from anywhere once linked (installation step 3)
filezilla-companion
```

Without argument, a menu asks which command to run. Pass a command's flag to skip the menu:

| Flag                  | Command                                                                                                          |
| --------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `--connect`           | Select a server, copy its password to the clipboard and open an SSH session to it in a new terminal window.      |
| `--copy-password`     | Select a server among those with a saved password (FTP servers included) and copy its password to the clipboard. |
| `--deploy-key`        | Add an SSH public key to the servers you select, then switch their sites to it. See below.                      |
| `--list`              | Print every saved server as `name (user@host:port)`.                                                             |
| `--export-ssh-config` | Write the SFTP sites you keep checked to `~/.ssh/config`, so `ssh <alias>` reaches them. See below.              |
| `--clean`             | Find duplicated, broken or ambiguous sites and remove or rename the ones you confirm. See below.                 |
| `--import-bitwarden`  | Add the FTP and SFTP sites of your Bitwarden vault, or update the ones added before. See below.                  |

`filezilla-companion --help` lists the available flags. Without `sitemanager.xml`, or without any valid site in it, the menu only offers the commands that work without saved sites, i.e. the Bitwarden import.

### Cleaning up the site manager

`--clean` asks which criteria to apply (all checked by default), analyzes every site, prints a report, then lists the proposed changes in one checklist where you check or uncheck each change. Nothing is written until you confirm. The previous file is then saved next to it as `sitemanager.<timestamp>.xml.bak`.

| Criterion            | Finds                                                                                         | Proposes                                                                                                 |
| -------------------- | --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Duplicates           | Sites with the same host, user, password, port and key file.                                  | Removing all copies but the most complete one (most settings filled in).                                 |
| Failed connection    | Sites whose saved credentials do not log in (rejected, timeout, unknown host, refused...).    | Removing them; unchecked for private addresses. Sites that cannot be tested are only reported.           |
| Divergent passwords  | Sites with the same host, user and port but different passwords.                              | Removing those that fail to log in, checked only when another site of the group logs in.                 |
| Missing key file     | Key file logons whose file does not exist.                                                    | Removing them.                                                                                           |
| No credentials       | Normal logons without password or key file.                                                   | Removing them.                                                                                           |
| Duplicate names      | Sites sharing a name while pointing to different servers.                                     | Renaming them to `name (user@host)`, or `name (user@host:port)` when needed.                             |
| Private addresses    | Sites on `localhost` or a private IP address.                                                 | Nothing: report only.                                                                                    |

Before checking connections, keep in mind:

- The failed connection test logs in to every site with its saved password or key, up to 16 servers at a time and one site at a time per host, with a 10 second timeout per step. These logins appear in the servers' logs, and repeated failures may trigger fail2ban or lock an account.
- SFTP host keys and FTPS certificates are not verified: the test sends the saved credentials to whatever answers at the address. Like FileZilla, FTP sites set to "use explicit FTP over TLS if available" fall back to plain FTP, where the password travels unencrypted.
- PuTTY `.ppk` keys and keys protected by a passphrase cannot be tested; such sites are reported as not testable.

Close FileZilla before writing the changes: its Site Manager may overwrite `sitemanager.xml` and undo them. The command warns when it detects FileZilla running.

On Debian, the SSH session opens in the desktop's default terminal (`x-terminal-emulator`), falling back to gnome-terminal, konsole, xfce4-terminal, then xterm. Without a graphical session (e.g. when logged in over SSH), it runs in the current terminal.

FileZilla's `sitemanager.xml` is read from `%APPDATA%\FileZilla` on Windows. On Debian, it is looked up in `~/.filezilla`, then `$XDG_CONFIG_HOME/filezilla` (default `~/.config/filezilla`), then `~/.config/filezilla` when `XDG_CONFIG_HOME` points elsewhere, then the Flatpak config directory.

### Importing from Bitwarden

`--import-bitwarden` adds the FTP and SFTP sites stored in your Bitwarden vault to the site manager, and updates the ones it added before. It never removes a site. It needs the Bitwarden CLI and an unlocked vault, whose session key is read from the `BW_SESSION` environment variable.

Run `bw login` once. Then, for each import, unlock the vault and run the command in the same terminal. `bw unlock --raw` asks for the master password and prints only the session key, which goes straight into the variable.

PowerShell:

```powershell
$env:BW_SESSION = bw unlock --raw
python -m filezilla_companion --import-bitwarden

# Afterwards: invalidate the session key and remove it from the terminal
bw lock
Remove-Item Env:BW_SESSION
```

Bash (`.venv/bin/filezilla-companion` from the repository root if the command is not linked):

```bash
export BW_SESSION="$(bw unlock --raw)"
python -m filezilla_companion --import-bitwarden

# Afterwards: invalidate the session key and remove it from the terminal
bw lock
unset BW_SESSION
```

In Bash, the variable can also be set for the import alone:

```bash
BW_SESSION="$(bw unlock --raw)" python -m filezilla_companion --import-bitwarden
```

With a session key you already have, use `$env:BW_SESSION = "<session key>"` in PowerShell or `export BW_SESSION="<session key>"` in Bash. The key then stays in the shell history, and it gives access to the vault until the next `bw lock` or `bw unlock`.

The command first syncs the vault; when that fails (e.g. offline), it warns and uses the CLI's local copy.

Every Login item with an FTP or SFTP URI is imported:

| Item                    | Site                                                                                                                                                                                                                                                                                                                                               |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| URI                     | The first URI with a `sftp://`, `ssh://`, `ftp://`, `ftps://` or `ftpes://` scheme gives the host, port and protocol: SFTP (port 22) for `sftp` and `ssh`, FTP over TLS if available (21) for `ftp`, implicit TLS (990) for `ftps`, explicit TLS (21) for `ftpes`. A port in the URI wins. Items without such a URI, like web logins, are ignored. |
| URI path                | Default remote directory: `sftp://host/var/www` starts in `/var/www`. No path, or `/`, leaves it empty.                                                                                                                                                                                                                                            |
| Name                    | Site name.                                                                                                                                                                                                                                                                                                                                         |
| Username                | User. When empty, the user of the URI (`sftp://deploy@host`).                                                                                                                                                                                                                                                                                      |
| Password                | Saved password, in base64 like FileZilla does: anyone who can read `sitemanager.xml` can read it.                                                                                                                                                                                                                                                  |
| `protocol` custom field | Overrides the protocol of the URI scheme, with the same names, e.g. `ftpes` on an `ftp://` URI.                                                                                                                                                                                                                                                    |
| `keyfile` custom field  | Path to a private key, for a key file logon (SFTP only). `~` and environment variables are expanded. A password is saved too.                                                                                                                                                                                                                      |

Items without a username, without a password or key file, with a key file on an FTP site, or with an unknown `protocol` value are skipped with a warning.

An imported site has a `bitwarden-id: <item id>` line in its comments, which links it to its item: the next imports update every site linked to an item, wherever it is in the site manager. An item without a linked site adopts the sites with the same host, user and port that are not linked to another imported item, adding the line to their comments, or else it is added at the top level of the site manager. Items without a linked site whose host, user and port are already covered by another item are skipped with a warning; when several such items compete, the oldest one wins. The settings that do not come from Bitwarden, like the local directory, the colour or the rest of the comments, are kept.

The changes are listed in one checklist, all checked, with the old and new value of each changed setting (the password is only named). Nothing is written until you confirm. The previous file is then saved next to it as `sitemanager.<timestamp>.xml.bak`, or, without any `sitemanager.xml` yet, the file is created (on Debian, readable by you only).

Keep in mind:

- FileZilla does not keep a password under a key file logon: once it rewrites `sitemanager.xml`, the next import proposes to save the password again.
- A password encrypted by FileZilla's master password cannot be compared: such a site always shows a password change, which saves the Bitwarden password in base64.
- Bitwarden's master password re-prompt does not apply to the CLI: such items are imported like the others.
- Close FileZilla before writing the changes, as with `--clean`.

### Deploying an SSH key

`--deploy-key` adds one of your public keys to `.ssh/authorized_keys` on the servers you select, logging in with what their sites save, then switches the sites where the key logs in to a key file logon.

1. Select a key among the `.pub` files of `~/.ssh`. The first one proposed is `id_ed25519`, `id_ecdsa` or `id_rsa`, in that order; the other keys follow by algorithm (ed25519, ECDSA, RSA, others), the most recent first.
2. Select the servers: type to search, `tab` to toggle a line, `enter` to confirm. Without any toggled line, `enter` selects the current one. Only the SFTP sites with a saved password or a readable key file are offered, except those already using this key.
3. Confirm the selected servers. On each one, the key is added unless it is already there, then a login with the key alone is tested: up to 16 hosts at a time, one site at a time per host.
4. Check the result of each site, then confirm the write. The sites where the login worked get the key file logon with the private key's path, and lose their saved password. Refusing leaves `sitemanager.xml` unchanged, with the key on the servers. The previous file is saved next to it as `sitemanager.<timestamp>.xml.bak`, password included.

A site on which anything failed keeps its logon, and the command then exits with an error, after writing the changes of the other sites.

Keep in mind:

- The login test goes through paramiko, not FileZilla, so it does not prove that FileZilla accepts the key file: it was not verified that FileZilla can use an OpenSSH private key written directly in `sitemanager.xml`, and it may ask to convert it to a `.ppk`. Try with one site first; the backup restores the password.
- After a failed login, the line that was added is removed, along with `.ssh` and `authorized_keys` if they were created by this run. A key that was already there is never removed. Removing a line replaces the file with a rename (OpenSSH's `posix-rename` extension): on a server without it, the file is left intact and the key stays, which the result says.
- A key that cannot be tested (protected by a passphrase, unreadable by paramiko, without its private file, or whose private file belongs to another key) is still added, but no site switches to it.
- A site already on a key file logon adds the new key by logging in with its current one. It then moves to the new key, and the previous key stays authorized on the server.
- `.ssh` gets mode `0700` and `authorized_keys` `0600` only when created here. Existing modes are left alone: when they are too open, `sshd` refuses the key, the login test fails and the line is removed.
- `authorized_keys` is looked up from the directory the SFTP session starts in. On a chrooted account or with a custom `AuthorizedKeysFile`, the login test fails and the line is removed.
- SFTP host keys are not verified: the saved credentials go to whatever answers at the address, like the failed connection test of `--clean`.
- Ctrl+C during the deployment stops at once: a server may keep a key that was added but not tested. `sitemanager.xml` is not changed.
- Close FileZilla before writing the changes, as with `--clean`.

### Exporting to ~/.ssh/config

`--export-ssh-config` writes your SFTP sites to the OpenSSH client configuration, `~/.ssh/config` (`%USERPROFILE%\.ssh\config` on Windows), so `ssh`, `scp` or `git` reach them by alias without FileZilla.

1. Every SFTP site is listed in one checklist, all checked, as `alias: name (user@host:port)`. Uncheck the ones to leave out. FTP sites are not offered.
2. Check the recap, then confirm. Nothing is written until you confirm. The previous file is then saved next to it as `config.<timestamp>.bak`, or, without any `~/.ssh/config` yet, the file is created (on Debian, readable by you only).

Each site becomes a `Host` section:

| Setting                              | Value                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Host`                               | The alias: the site name lowercased, accents removed, and every run of characters other than letters, digits and dots replaced by `-`, so `Prod Web` becomes `prod-web`. A site without a name uses its host. When several sites get the same alias, the next ones get `-2`, `-3`... Aliases are computed over every SFTP site, so unchecking one does not rename the others. |
| `HostName`, `User`, `Port`           | The site's host, user and port.                                                                                                                                                                                                                                                                                                                                               |
| `IdentityFile`, `IdentitiesOnly yes` | For a key file logon: the key file, which ssh then offers alone. A PuTTY `.ppk` key, which OpenSSH cannot read, or a missing key file is left out with a warning, and ssh falls back to your default keys and agent.                                                                                                                                                          |

Passwords are not exported: `~/.ssh/config` cannot hold them, so ssh asks for them. `--connect` copies one to the clipboard.

The sections are written between a `# BEGIN filezilla-companion` and a `# END filezilla-companion` line, in a block appended at the end of the file. The next export replaces that block where it is, and only it: a site no longer exported leaves the block, which the recap lists, and your own lines are never changed. Edits inside the block are lost at the next export.

Keep in mind:

- For each option, ssh keeps the first value it reads: sections placed before the block, like a `Host *` that sets `User`, take precedence over the exported values. The recap warns when an exported alias is also defined elsewhere in the file.
- Sites whose host or user holds a space, a quote, `#`, `%` or `\\` are skipped with a warning: the OpenSSH versions in use read such values differently.
- A symlinked `~/.ssh/config`, e.g. from a dotfiles repository, is written through the link: the file it points to changes, and its backup is saved next to it.
- When the file holds a `# BEGIN filezilla-companion` line without its `# END` line, or several blocks, the command stops before the checklist: fix the markers by hand.

## Tests

The tests import the installed package, so run them after the installation above, from the repository root:

```sh
# Windows
python -m unittest
# Debian
.venv/bin/python -m unittest
```
