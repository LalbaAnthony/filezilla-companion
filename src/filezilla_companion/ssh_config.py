import datetime
import os
import platform
import re
import shutil
from dataclasses import dataclass
from typing import List, Optional, Tuple

# The lines around the block this tool owns in the OpenSSH client configuration. Everything outside is left as is.
BEGIN_MARKER = "# BEGIN filezilla-companion"
END_MARKER = "# END filezilla-companion"
_HEADER = "# Written by `filezilla-companion --export-ssh-config`: the next export replaces this block."
_INDENT = "    "

# What an unquoted HostName or User value cannot hold, whatever the OpenSSH version: whitespace and quotes split or
# quote the value, `#` starts a comment and `%` a token (OpenSSH 8.7+ for `#`), and `\\` is an escape since 8.7.
_UNWRITABLE_VALUE = re.compile(r"[\s\"'#%]|\\\\")
# A `Host` line, not `HostName`, `HostKeyAlias`... The keyword is case-insensitive and may be followed by `=`.
_HOST_LINE = re.compile(r"^\s*host(?:\s*=\s*|\s+)(.*)$", re.IGNORECASE)
_PATTERN_CHARS = ("*", "?", "!")

class ManagedBlockError(Exception):
    """Raised when the markers of the managed block are not one BEGIN line followed by one END line."""

@dataclass
class HostEntry:
    """A `Host` section of the managed block."""
    alias: str
    hostname: str
    user: str
    port: int
    identity_file: Optional[str] = None

    def lines(self) -> List[str]:
        """Return the section's lines, without line endings."""
        lines = [
            f"Host {self.alias}",
            f"{_INDENT}HostName {self.hostname}",
            f"{_INDENT}User {self.user}",
            f"{_INDENT}Port {self.port}",
        ]
        if self.identity_file:
            # IdentityFile expands %-tokens. Always quoted: OpenSSH before 8.7 (Windows 10's) only understands
            # double quotes, so the path is written as is inside them.
            path = self.identity_file.replace("%", "%%")
            lines += [f'{_INDENT}IdentityFile "{path}"', f"{_INDENT}IdentitiesOnly yes"]
        return lines

@dataclass
class SshConfig:
    """
    The OpenSSH client configuration file, kept as its lines (endings included) so that everything outside the managed
    block is written back byte for byte.
    """
    # The file actually written: a symlinked config (dotfiles) is followed, not replaced by a regular file.
    path: str
    lines: List[str]
    exists: bool
    # Line indexes of the BEGIN and END markers, or None without a managed block.
    block: Optional[Tuple[int, int]] = None

    @property
    def has_block(self) -> bool:
        return self.block is not None

    def block_hosts(self) -> List[str]:
        """Return the hosts the managed block defines, lowercased, in file order."""
        if self.block is None:
            return []
        start, end = self.block
        return _hosts(self.lines[start + 1:end])

    def hosts_outside_block(self) -> List[str]:
        """Return the hosts named literally (no wildcard or negation) outside the managed block, lowercased."""
        if self.block is None:
            return _hosts(self.lines)
        start, end = self.block
        return _hosts(self.lines[:start] + self.lines[end + 1:])

    def render(self, entries: List[HostEntry]) -> str:
        """
        Return the file's text with the managed block holding the entries: the existing block is replaced where it
        is, or a new one is appended at the end of the file.
        """
        newline = "\r\n" if self.lines and self.lines[0].endswith("\r\n") else "\n"
        block = [line + newline for line in _block_lines(entries)]
        if self.block is not None:
            start, end = self.block
            return "".join(self.lines[:start] + block + self.lines[end + 1:])
        lines = list(self.lines)
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        if lines and lines[-1].strip():
            lines.append(newline)
        return "".join(lines + block)

    def save(self, entries: List[HostEntry]) -> Optional[str]:
        """
        Write the file with the managed block holding the entries, after copying the file to a timestamped backup
        next to it when it exists, and return the backup path, or None when the file did not exist. Raises OSError
        when the backup or the write fails; the file is then unchanged, as after a KeyboardInterrupt, and no partial
        backup or temporary file is left.
        """
        # Bytes that are not UTF-8 were decoded as surrogates, which encode back to the same bytes.
        data = self.render(entries).encode("utf-8", "surrogateescape")
        backup = None
        if self.exists:
            backup = _backup_path(self.path)
            try:
                shutil.copy2(self.path, backup)
            except BaseException:
                # A partial copy, left by Ctrl+C or a full disk, must not pass for a backup.
                if os.path.exists(backup):
                    os.remove(backup)
                raise
        else:
            directory = os.path.dirname(self.path)
            if directory:
                # The mode OpenSSH expects for ~/.ssh. Ignored on Windows.
                os.makedirs(directory, mode=0o700, exist_ok=True)
        # Written aside then moved over the file, so an interrupted write never leaves a truncated config.
        tmp = f"{self.path}.filezilla-companion.tmp"
        try:
            # A leftover would keep its mode: a new file is created private, as OpenSSH wants it.
            if os.path.exists(tmp):
                os.remove(tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            # A replaced file keeps its own mode. Windows files take the folder's permissions instead.
            if self.exists and platform.system() != "Windows":
                shutil.copymode(self.path, tmp)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        return backup

def config_path() -> str:
    """Return the path of the user's OpenSSH client configuration."""
    return os.path.expanduser(os.path.join("~", ".ssh", "config"))

def load_config(path: str) -> SshConfig:
    """
    Read the configuration file, following symlinks; a missing file reads as empty. Raises OSError when it cannot be
    read, and ManagedBlockError when its markers are inconsistent, since replacing a block whose end is unknown could
    delete the user's own lines.
    """
    real_path = os.path.realpath(path)
    try:
        with open(real_path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return SshConfig(real_path, [], exists=False)
    lines = data.decode("utf-8", "surrogateescape").splitlines(keepends=True)
    return SshConfig(real_path, lines, exists=True, block=_find_block(real_path, lines))

def is_writable_value(value: str) -> bool:
    """Tell whether the value can be written unquoted as a HostName or User and read back unchanged."""
    return bool(value) and _UNWRITABLE_VALUE.search(value) is None

def is_writable_path(path: str) -> bool:
    """Tell whether the path can be written as a quoted IdentityFile: nothing escapes a double quote before OpenSSH 8.7."""
    return bool(path) and '"' not in path

def _find_block(path: str, lines: List[str]) -> Optional[Tuple[int, int]]:
    begins = [index for index, line in enumerate(lines) if line.strip() == BEGIN_MARKER]
    ends = [index for index, line in enumerate(lines) if line.strip() == END_MARKER]
    if not begins and not ends:
        return None
    if len(begins) == 1 and len(ends) == 1 and begins[0] < ends[0]:
        return begins[0], ends[0]
    raise ManagedBlockError(
        f"{path} must hold one `{BEGIN_MARKER}` line followed by one `{END_MARKER}` line. Fix or remove them by hand."
    )

def _block_lines(entries: List[HostEntry]) -> List[str]:
    lines = [BEGIN_MARKER, _HEADER]
    for index, entry in enumerate(entries):
        if index:
            lines.append("")
        lines += entry.lines()
    lines.append(END_MARKER)
    return lines

def _hosts(lines: List[str]) -> List[str]:
    hosts = []
    for line in lines:
        match = _HOST_LINE.match(line.rstrip("\r\n"))
        if match is None:
            continue
        for pattern in match.group(1).split():
            if pattern.startswith("#"):
                break
            pattern = pattern.strip("\"'")
            if pattern and not any(char in pattern for char in _PATTERN_CHARS):
                hosts.append(pattern.lower())
    return hosts

def _backup_path(path: str) -> str:
    """Return an unused `<file>.<timestamp>.bak` path next to the file."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"{path}.{stamp}.bak"
    counter = 1
    while os.path.exists(backup):
        counter += 1
        backup = f"{path}.{stamp}-{counter}.bak"
    return backup
