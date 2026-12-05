import io
import os
import tempfile
import unittest
from typing import List
from unittest import mock

from filezilla_companion import prompts, ssh_config
from filezilla_companion.commands.export_ssh_config import ExportSshConfigCommand, HostExport
from filezilla_companion.filezilla.server import Server
from tests.helpers import make_context

_HEADER = "# Written by `filezilla-companion --export-ssh-config`: the next export replaces this block.\n"


def _block(*sections: str) -> str:
    return "# BEGIN filezilla-companion\n" + _HEADER + "\n".join(sections) + "# END filezilla-companion\n"


def _section(alias: str, host: str, user: str = "deploy", port: int = 22, extra: str = "") -> str:
    return f"Host {alias}\n    HostName {host}\n    User {user}\n    Port {port}\n{extra}"


class ExportSshConfigCommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.path = os.path.join(self.dir, ".ssh", "config")

        patches = [
            mock.patch("sys.stdout", new_callable=io.StringIO),
            mock.patch.object(ssh_config, "config_path", return_value=self.path),
            mock.patch.object(prompts, "select_exports", side_effect=lambda exports: list(exports)),
            mock.patch("builtins.input", return_value="y"),
        ]
        self.stdout, self.config_path, self.select_exports, self.input = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def _run(self, servers: List[Server]) -> int:
        return ExportSshConfigCommand().run(make_context(servers))

    def _offered(self) -> List[HostExport]:
        return self.select_exports.call_args.args[0]

    def _write(self, content: str) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(content)

    def _file(self) -> str:
        with open(self.path, encoding="utf-8", newline="") as f:
            return f.read()

    def _key(self, name: str, content: bytes) -> str:
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def test_writes_the_checked_sftp_sites_to_a_new_file(self):
        servers = [
            Server("Prod Web", "example.com", 22, 1, "deploy"),
            Server("files", "ftp.example.com", 21, 0, "deploy"),
            Server("", "10.0.0.5", 2222, 1, "root"),
        ]

        self.assertEqual(self._run(servers), 0)

        self.assertEqual([export.server for export in self._offered()], [servers[0], servers[2]])
        self.assertEqual(
            self._file(),
            _block(_section("prod-web", "example.com"), _section("10.0.0.5", "10.0.0.5", "root", 2222)),
        )
        output = self.stdout.getvalue()
        self.assertIn("1 site(s) not offered: not SFTP.", output)
        self.assertIn("The hosts will be added in a block at the end of", output)
        self.assertIn(f"2 host(s) written to {self.path}.", output)
        self.assertNotIn("Backup:", output)

    def test_unchecked_sites_are_not_written(self):
        servers = [Server("alpha", "a.example", 22, 1, "deploy"), Server("bravo", "b.example", 22, 1, "deploy")]
        self.select_exports.side_effect = lambda exports: [exports[1]]

        self.assertEqual(self._run(servers), 0)

        self.assertEqual(self._file(), _block(_section("bravo", "b.example")))

    def test_aliases_are_slugs_kept_unique(self):
        servers = [
            Server("Prod", "a.example", 22, 1, "deploy"),
            Server("prod", "b.example", 22, 1, "deploy"),
            Server("prod-2", "c.example", 22, 1, "deploy"),
            Server("Préprod / Client_A", "d.example", 22, 1, "deploy"),
            Server("★", "E.Example", 22, 1, "deploy"),
            Server("prod", "f.example", 22, 1, "deploy"),
        ]

        self._run(servers)

        self.assertEqual(
            [export.entry.alias for export in self._offered()],
            ["prod", "prod-3", "prod-2", "preprod-client-a", "e.example", "prod-4"],
        )

    def test_aliases_do_not_depend_on_the_checked_sites(self):
        servers = [Server("prod", "a.example", 22, 1, "deploy"), Server("prod", "b.example", 22, 1, "deploy")]
        self.select_exports.side_effect = lambda exports: [exports[1]]

        self._run(servers)

        self.assertEqual(self._file(), _block(_section("prod-2", "b.example")))

    def test_menu_labels_show_the_alias_and_the_site(self):
        self._run([Server("Prod Web", "example.com", 2222, 1, "deploy")])

        self.assertEqual([export.label for export in self._offered()], ["prod-web: Prod Web (deploy@example.com:2222)"])

    def test_key_file_logon_writes_the_key(self):
        key = self._key("id_ed25519", b"-----BEGIN OPENSSH PRIVATE KEY-----\n")
        server = Server("prod", "example.com", 22, 1, "deploy", keyfile=key, logontype=5)

        self.assertEqual(self._run([server]), 0)

        self.assertEqual(
            self._file(),
            _block(_section("prod", "example.com", extra=f'    IdentityFile "{key}"\n    IdentitiesOnly yes\n')),
        )
        self.assertNotIn("exported without IdentityFile", self.stdout.getvalue())

    def test_key_file_of_another_logon_type_is_ignored(self):
        key = self._key("id_ed25519", b"-----BEGIN OPENSSH PRIVATE KEY-----\n")

        self._run([Server("prod", "example.com", 22, 1, "deploy", password="secret", keyfile=key, logontype=1)])

        self.assertEqual(self._file(), _block(_section("prod", "example.com")))

    def test_unusable_key_file_is_exported_without_it(self):
        ppk = self._key("prod.ppk", b"PuTTY-User-Key-File-3: ssh-ed25519\n")
        missing = os.path.join(self.dir, "missing")
        servers = [
            Server("ppk", "a.example", 22, 1, "deploy", keyfile=ppk, logontype=5),
            Server("missing", "b.example", 22, 1, "deploy", keyfile=missing, logontype=5),
            Server("unset", "c.example", 22, 1, "deploy", logontype=5),
        ]

        self.assertEqual(self._run(servers), 0)

        self.assertEqual(
            self._file(),
            _block(_section("ppk", "a.example"), _section("missing", "b.example"), _section("unset", "c.example")),
        )
        output = self.stdout.getvalue()
        self.assertIn(f"ppk: exported without IdentityFile, OpenSSH cannot read the PuTTY key {ppk}", output)
        self.assertIn(f"missing: exported without IdentityFile, {missing} not found.", output)
        self.assertIn("unset: exported without IdentityFile, no key file set.", output)

    def test_sites_ssh_config_cannot_hold_are_skipped(self):
        servers = [Server("ok", "a.example", 22, 1, "deploy"), Server("bad", "b.example", 22, 1, "my user")]

        self._run(servers)

        self.assertEqual([export.server for export in self._offered()], [servers[0]])
        self.assertIn("bad (my user@b.example:22): skipped", self.stdout.getvalue())

    def test_no_sftp_site_is_an_error(self):
        self.assertEqual(self._run([Server("files", "ftp.example.com", 21, 0, "deploy")]), 1)

        self.assertIn("No SFTP site to export.", self.stdout.getvalue())
        self.select_exports.assert_not_called()
        self.assertFalse(os.path.exists(self.path))

    def test_appends_to_an_existing_file_with_a_backup(self):
        self._write("Host *\n    ServerAliveInterval 30\n")

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 0)

        self.assertEqual(self._file(), "Host *\n    ServerAliveInterval 30\n\n" + _block(_section("prod", "example.com")))
        backups = [name for name in os.listdir(os.path.dirname(self.path)) if name.endswith(".bak")]
        self.assertEqual(len(backups), 1)
        self.assertIn("Backup:", self.stdout.getvalue())

    def test_replaces_the_previous_export(self):
        self._write("Host before\n\n" + _block(_section("old", "old.example"), _section("prod", "x.example")) + "Host after\n")

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 0)

        self.assertEqual(self._file(), "Host before\n\n" + _block(_section("prod", "example.com")) + "Host after\n")
        output = self.stdout.getvalue()
        self.assertIn(f"No longer exported, removed from {self.path}: old.", output)
        self.assertIn("The block of the previous export", output)

    def test_warns_about_aliases_defined_elsewhere(self):
        self._write("Host prod other\n    User me\n")

        self._run([Server("prod", "example.com", 22, 1, "deploy")])

        self.assertIn(f"Also defined elsewhere in {self.path}: prod.", self.stdout.getvalue())

    def test_inconsistent_markers_abort_before_the_menu(self):
        self._write("# BEGIN filezilla-companion\nHost mine\n")

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 1)

        self.assertIn("must hold one `# BEGIN filezilla-companion` line", self.stdout.getvalue())
        self.select_exports.assert_not_called()
        self.assertEqual(self._file(), "# BEGIN filezilla-companion\nHost mine\n")

    def test_unreadable_config_is_an_error(self):
        os.makedirs(self.path)

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 1)

        self.assertIn(f"Cannot read {self.path}", self.stdout.getvalue())
        self.select_exports.assert_not_called()

    def test_empty_selection_writes_nothing(self):
        self.select_exports.side_effect = None
        self.select_exports.return_value = []

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 0)

        self.assertIn("No server selected", self.stdout.getvalue())
        self.input.assert_not_called()
        self.assertFalse(os.path.exists(self.path))

    def test_lists_the_selection_before_asking(self):
        output_at_question = []
        self.input.side_effect = lambda question: output_at_question.append(self.stdout.getvalue()) or "n"

        self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 0)

        self.assertIn("  prod: prod (deploy@example.com:22)", output_at_question[0])
        self.assertIn(f"Write 1 host(s) to {self.path}?", self.input.call_args.args[0])
        self.assertIn("left unchanged", self.stdout.getvalue())
        self.assertFalse(os.path.exists(self.path))

    def test_write_failure_is_an_error(self):
        with mock.patch.object(ssh_config.SshConfig, "save", side_effect=PermissionError("denied")):
            self.assertEqual(self._run([Server("prod", "example.com", 22, 1, "deploy")]), 1)

        self.assertIn(f"Cannot write {self.path}: denied", self.stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
