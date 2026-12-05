import os
import stat
import sys
import tempfile
import unittest
from typing import List
from unittest import mock

from filezilla_companion import ssh_config
from filezilla_companion.ssh_config import HostEntry, ManagedBlockError

_PROD = HostEntry("prod", "example.com", "deploy", 22)
_PROD_LINES = "Host prod\n    HostName example.com\n    User deploy\n    Port 22\n"
_BLOCK = (
    "# BEGIN filezilla-companion\n"
    "# Written by `filezilla-companion --export-ssh-config`: the next export replaces this block.\n"
    f"{_PROD_LINES}"
    "# END filezilla-companion\n"
)


class HostEntryTest(unittest.TestCase):
    def test_lines_without_key_file(self):
        self.assertEqual(
            _PROD.lines(),
            ["Host prod", "    HostName example.com", "    User deploy", "    Port 22"],
        )

    def test_key_file_is_quoted_with_its_percent_signs_doubled(self):
        entry = HostEntry("prod", "example.com", "deploy", 2222, r"C:\Users\Me 100%\.ssh\id_ed25519")

        self.assertEqual(
            entry.lines()[3:],
            [
                "    Port 2222",
                r'    IdentityFile "C:\Users\Me 100%%\.ssh\id_ed25519"',
                "    IdentitiesOnly yes",
            ],
        )


class WritableTest(unittest.TestCase):
    def test_values_that_read_back_unchanged(self):
        for value in ("example.com", "192.168.1.10", "2001:db8::1", "deploy", "user@domain", r"DOMAIN\user"):
            with self.subTest(value=value):
                self.assertTrue(ssh_config.is_writable_value(value))

    def test_values_ssh_would_split_quote_expand_or_unescape(self):
        for value in ("", "my host", "tab\there", 'say"', "it's", "a#b", "%h", r"a\\b"):
            with self.subTest(value=value):
                self.assertFalse(ssh_config.is_writable_value(value))

    def test_paths(self):
        self.assertTrue(ssh_config.is_writable_path(r"C:\Users\Me\.ssh\id_ed25519"))
        self.assertTrue(ssh_config.is_writable_path("/home/me/my keys/id_rsa"))
        self.assertFalse(ssh_config.is_writable_path('/home/me/"key"'))
        self.assertFalse(ssh_config.is_writable_path(""))


class ConfigPathTest(unittest.TestCase):
    def test_is_under_the_home_directory(self):
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.assertEqual(ssh_config.config_path(), os.path.join(home, ".ssh", "config"))


class LoadConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.path = os.path.join(self.dir, "config")

    def _write(self, content: str) -> None:
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(content)

    def test_missing_file_reads_as_empty(self):
        config = ssh_config.load_config(self.path)

        self.assertEqual((config.path, config.lines, config.exists, config.block), (self.path, [], False, None))

    def test_finds_the_block(self):
        self._write("Host *\n    ServerAliveInterval 30\n\n" + _BLOCK + "Host after\n")

        config = ssh_config.load_config(self.path)

        self.assertTrue(config.exists)
        self.assertEqual(config.block, (3, 9))
        self.assertTrue(config.has_block)

    def test_rejects_inconsistent_markers(self):
        begin, end = ssh_config.BEGIN_MARKER + "\n", ssh_config.END_MARKER + "\n"
        for content in (begin, end, end + begin, begin + end + begin + end, begin + begin + end):
            with self.subTest(content=content):
                self._write(content)
                with self.assertRaises(ManagedBlockError) as raised:
                    ssh_config.load_config(self.path)
                self.assertIn(self.path, str(raised.exception))

    def test_unreadable_file_raises(self):
        os.mkdir(self.path)

        with self.assertRaises(OSError):
            ssh_config.load_config(self.path)

    def test_lists_the_literal_hosts_inside_and_outside_the_block(self):
        self._write(
            "Host Alpha beta *.example !gamma # comment\n"
            "Hostname not-a-host\n"
            "  host=delta\n"
            'Host "Quoted"\n'
            "Match host epsilon\n"
            + _BLOCK.replace("Host prod", "Host prod other")
        )

        config = ssh_config.load_config(self.path)

        self.assertEqual(config.hosts_outside_block(), ["alpha", "beta", "delta", "quoted"])
        self.assertEqual(config.block_hosts(), ["prod", "other"])

    def test_without_a_block_every_host_is_outside(self):
        self._write("Host alpha\n")

        config = ssh_config.load_config(self.path)

        self.assertEqual(config.hosts_outside_block(), ["alpha"])
        self.assertEqual(config.block_hosts(), [])


class RenderTest(unittest.TestCase):
    def _config(self, content: str) -> ssh_config.SshConfig:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "config")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        return ssh_config.load_config(path)

    def test_new_file_holds_only_the_block(self):
        config = ssh_config.SshConfig("config", [], exists=False)

        self.assertEqual(config.render([_PROD]), _BLOCK)

    def test_appends_the_block_after_a_blank_line(self):
        self.assertEqual(self._config("Host *\n    User me\n").render([_PROD]), "Host *\n    User me\n\n" + _BLOCK)

    def test_ends_the_last_line_before_appending(self):
        self.assertEqual(self._config("Host *\n    User me").render([_PROD]), "Host *\n    User me\n\n" + _BLOCK)

    def test_does_not_add_a_second_blank_line(self):
        self.assertEqual(self._config("Host *\n\n").render([_PROD]), "Host *\n\n" + _BLOCK)

    def test_replaces_the_block_where_it_is(self):
        config = self._config("Host before\n\n" + _BLOCK.replace("prod", "old") + "\nHost after\n")
        other = HostEntry("other", "10.0.0.1", "root", 2222)

        self.assertEqual(
            config.render([_PROD, other]),
            "Host before\n\n"
            + _BLOCK.replace(
                "# END",
                "\nHost other\n    HostName 10.0.0.1\n    User root\n    Port 2222\n# END",
            )
            + "\nHost after\n",
        )

    def test_keeps_crlf_line_endings(self):
        rendered = self._config("Host *\r\n    User me\r\n").render([_PROD])

        self.assertEqual(rendered, "Host *\r\n    User me\r\n\r\n" + _BLOCK.replace("\n", "\r\n"))


class SaveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.path = os.path.join(self.dir, ".ssh", "config")

    def _write(self, content: bytes) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "wb") as f:
            f.write(content)

    def _read(self, path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    def _leftovers(self) -> List[str]:
        return [name for name in os.listdir(os.path.dirname(self.path)) if name.endswith(".tmp")]

    def test_creates_the_directory_and_the_file_without_backup(self):
        backup = ssh_config.load_config(self.path).save([_PROD])

        self.assertIsNone(backup)
        self.assertEqual(self._read(self.path), _BLOCK.encode("utf-8"))

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions")
    def test_creates_a_private_directory_and_file(self):
        ssh_config.load_config(self.path).save([_PROD])

        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode) & 0o077, 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_backs_up_the_previous_file(self):
        self._write(b"Host *\n")

        backup = ssh_config.load_config(self.path).save([_PROD])

        self.assertRegex(os.path.basename(backup), r"^config\.\d{8}-\d{6}\.bak$")
        self.assertEqual(os.path.dirname(backup), os.path.dirname(self.path))
        self.assertEqual(self._read(backup), b"Host *\n")
        self.assertEqual(self._read(self.path), b"Host *\n\n" + _BLOCK.encode("utf-8"))
        self.assertEqual(self._leftovers(), [])

    def test_backup_takes_a_free_name(self):
        self._write(b"Host *\n")
        config = ssh_config.load_config(self.path)

        first = config.save([_PROD])
        second = config.save([_PROD])

        self.assertNotEqual(first, second)
        self.assertTrue(os.path.exists(first))

    def test_keeps_bytes_that_are_not_utf8(self):
        self._write(b"# caf\xe9\nHost *\n")

        ssh_config.load_config(self.path).save([_PROD])

        self.assertEqual(self._read(self.path), b"# caf\xe9\nHost *\n\n" + _BLOCK.encode("utf-8"))

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions")
    def test_keeps_the_mode_of_the_replaced_file(self):
        self._write(b"Host *\n")
        os.chmod(self.path, 0o644)

        ssh_config.load_config(self.path).save([_PROD])

        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o644)

    def test_writes_through_a_symlink(self):
        target = os.path.join(self.dir, "dotfiles-config")
        with open(target, "wb") as f:
            f.write(b"Host *\n")
        os.makedirs(os.path.dirname(self.path))
        try:
            os.symlink(target, self.path)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"cannot create a symlink: {e}")

        config = ssh_config.load_config(self.path)
        backup = config.save([_PROD])

        self.assertEqual(config.path, target)
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(self._read(target), b"Host *\n\n" + _BLOCK.encode("utf-8"))
        self.assertEqual(os.path.dirname(backup), self.dir)

    def test_failed_write_leaves_the_file_and_no_temporary_file(self):
        self._write(b"Host *\n")
        config = ssh_config.load_config(self.path)

        with mock.patch.object(ssh_config.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                config.save([_PROD])

        self.assertEqual(self._read(self.path), b"Host *\n")
        self.assertEqual(self._leftovers(), [])

    def test_failed_backup_leaves_no_partial_backup(self):
        self._write(b"Host *\n")
        config = ssh_config.load_config(self.path)

        def partial_copy(src: str, dst: str) -> None:
            with open(dst, "wb") as f:
                f.write(b"Ho")
            raise KeyboardInterrupt

        with mock.patch.object(ssh_config.shutil, "copy2", side_effect=partial_copy):
            with self.assertRaises(KeyboardInterrupt):
                config.save([_PROD])

        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ["config"])


if __name__ == "__main__":
    unittest.main()
