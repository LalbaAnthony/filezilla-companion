import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional
from filezilla_companion import prompts, ssh_config
from filezilla_companion.commands.base import Command, Context
from filezilla_companion.console import Console
from filezilla_companion.criteria.base import site_label
from filezilla_companion.filezilla.server import Server
from filezilla_companion.ssh_config import HostEntry, SshConfig

_PROTOCOL_SFTP = 1
_DEFAULT_PORT = 22
_PPK_HEADER = b"PuTTY-User-Key-File-"
# Used when neither the site name nor the host gives any alias character.
_FALLBACK_ALIAS = "site"

@dataclass
class HostExport:
    """A site offered for export, and the `Host` section it becomes."""
    server: Server
    entry: HostEntry
    # Why a key file logon is exported without its key file, or None.
    key_problem: Optional[str] = None

    @property
    def label(self) -> str:
        """Return the text shown in the selection menu and the recap."""
        return f"{self.entry.alias}: {site_label(self.server)}"

class ExportSshConfigCommand(Command):
    slug = "export-ssh-config"
    label = "Export servers to ~/.ssh/config"

    def run(self, context: Context) -> int:
        """Write the SFTP sites the user keeps checked to a managed block at the end of ~/.ssh/config."""
        sites = [srv for srv in context.servers if srv.protocol == _PROTOCOL_SFTP]
        excluded = len(context.servers) - len(sites)
        if excluded:
            Console.info(f"{excluded} site(s) not offered: not SFTP.")
        writable = []
        for srv in sites:
            if ssh_config.is_writable_value(srv.host.strip()) and ssh_config.is_writable_value(srv.user):
                writable.append(srv)
            else:
                Console.warning(
                    f"{site_label(srv)}: skipped, its host or user holds a character ~/.ssh/config cannot take "
                    "(space, quote, #, % or \\\\)."
                )
        if not writable:
            Console.error("No SFTP site to export.")
            return 1

        path = ssh_config.config_path()
        try:
            config = ssh_config.load_config(path)
        except ssh_config.ManagedBlockError as e:
            Console.error(str(e))
            return 1
        except OSError as e:
            Console.error(f"Cannot read {path}: {e}")
            return 1

        selected = prompts.select_exports(_exports(writable))
        if not selected:
            Console.info(f"No server selected, {config.path} left unchanged.")
            return 0

        _recap(selected, config)
        if not Console.confirm(f"Write {len(selected)} host(s) to {config.path}?"):
            Console.info(f"{config.path} left unchanged.")
            return 0
        try:
            backup = config.save([export.entry for export in selected])
        except OSError as e:
            Console.error(f"Cannot write {config.path}: {e}")
            return 1

        written = f"{len(selected)} host(s) written to {config.path}."
        Console.success(f"{written} Backup: {backup}" if backup else written)
        return 0

def _exports(servers: List[Server]) -> List[HostExport]:
    exports = []
    for srv, alias in zip(servers, _aliases(servers)):
        identity_file = None
        key_problem = None
        # FileZilla ignores the key file under any other logon type.
        if srv.uses_keyfile:
            key_problem = _key_problem(srv.keyfile)
            if key_problem is None:
                identity_file = srv.keyfile
        entry = HostEntry(alias, srv.host.strip(), srv.user, srv.port or _DEFAULT_PORT, identity_file)
        exports.append(HostExport(srv, entry, key_problem))
    return exports

def _aliases(servers: List[Server]) -> List[str]:
    """
    Return one alias per site: its name slugified, or its host when it has no name. A repeated alias gets the first
    free `-2`, `-3`... suffix, skipping the aliases other sites get as is, so a site named `prod-2` keeps that alias.
    Computed over every offered site, so unchecking one does not change the others' aliases.
    """
    bases = [_slug(srv.name) or _slug(srv.host) or _FALLBACK_ALIAS for srv in servers]
    taken = set(bases)
    given = set()
    aliases = []
    for base in bases:
        if base not in given:
            given.add(base)
            aliases.append(base)
            continue
        counter = 2
        while f"{base}-{counter}" in taken:
            counter += 1
        alias = f"{base}-{counter}"
        taken.add(alias)
        aliases.append(alias)
    return aliases

def _slug(text: str) -> str:
    """Return the text lowercased, accents removed, every run of other characters than [a-z0-9.] replaced by `-`."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9.]+", "-", ascii_text.lower()).strip("-.")

def _key_problem(keyfile: Optional[str]) -> Optional[str]:
    """Return why OpenSSH cannot use the site's key file, or None when it can."""
    if not keyfile:
        return "no key file set"
    if not ssh_config.is_writable_path(keyfile):
        return "its path holds a double quote"
    try:
        with open(keyfile, "rb") as f:
            header = f.read(len(_PPK_HEADER))
    except FileNotFoundError:
        return f"{keyfile} not found"
    except OSError as e:
        return f"cannot read {keyfile}: {e}"
    if header == _PPK_HEADER:
        return f"OpenSSH cannot read the PuTTY key {keyfile}, convert it with PuTTYgen (Conversions > Export OpenSSH key)"
    return None

def _recap(selected: List[HostExport], config: SshConfig) -> None:
    for export in selected:
        Console.info(f"  {export.label}")
    for export in selected:
        if export.key_problem:
            Console.warning(f"{export.entry.alias}: exported without IdentityFile, {export.key_problem}.")

    aliases = [export.entry.alias for export in selected]
    defined = set(config.hosts_outside_block())
    shadowed = [alias for alias in aliases if alias in defined]
    if shadowed:
        Console.warning(
            f"Also defined elsewhere in {config.path}: {', '.join(shadowed)}. For each option, ssh keeps the first "
            "value it reads."
        )
    if config.has_block:
        dropped = [host for host in config.block_hosts() if host not in aliases]
        if dropped:
            Console.warning(f"No longer exported, removed from {config.path}: {', '.join(dropped)}.")
        Console.info(f"The block of the previous export in {config.path} will be replaced.")
    else:
        Console.info(f"The hosts will be added in a block at the end of {config.path}.")
