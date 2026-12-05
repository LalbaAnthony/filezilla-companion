from typing import TYPE_CHECKING, Any, Dict, List, Tuple, Union
from InquirerPy import inquirer
from InquirerPy.separator import Separator
from filezilla_companion.filezilla.server import Server

if TYPE_CHECKING:
    # Type-only imports: command modules import this one, so a runtime import would be circular.
    from filezilla_companion.commands.base import Command
    from filezilla_companion.commands.export_ssh_config import HostExport
    from filezilla_companion.criteria.base import Action, Criterion
    from filezilla_companion.ssh_keys import PublicKey

def _fuzzy_select(subject: str, choices: List[Dict[str, Any]]) -> Any:
    """Show a fuzzy search menu over the choices and return the value of the selected one."""
    return inquirer.fuzzy(
        message=f"Select a {subject}:",
        instruction="(use arrows to scroll and `enter` to confirm)",
        invalid_message=f"please select a {subject}",
        choices=choices,
        validate=lambda result: result is not None,
        max_height="100%"
    ).execute()

def select_server(servers: List[Server]) -> Server:
    """Prompt the user to select a server via a fuzzy search menu."""
    return _fuzzy_select("server", [{"name": srv.label, "value": srv} for srv in servers])

def select_servers(servers: List[Server]) -> List[Server]:
    """
    Prompt the user to select servers via a fuzzy search menu. Without any toggled, `enter` selects the current line;
    the result is empty when the search matches nothing.
    """
    # No validate: InquirerPy validates the toggled lines only, so it would refuse `enter` on the current line.
    return inquirer.fuzzy(
        message="Select the servers:",
        instruction="(type to search, `tab` to toggle and `enter` to confirm)",
        choices=[{"name": srv.label, "value": srv} for srv in servers],
        multiselect=True,
        max_height="100%"
    ).execute()

def select_key(keys: List["PublicKey"]) -> "PublicKey":
    """Prompt the user to select a public key via a fuzzy search menu, the first one being preselected."""
    return _fuzzy_select("public key", [{"name": key.label, "value": key} for key in keys])

def select_command(commands: List["Command"]) -> "Command":
    """Prompt the user to select a command via a fuzzy search menu, the first one being preselected."""
    # Showing the flag teaches how to skip this menu next time.
    return _fuzzy_select("command", [{"name": f"{cmd.label} (--{cmd.slug})", "value": cmd} for cmd in commands])

def select_criteria(criteria: List["Criterion"]) -> List["Criterion"]:
    """Prompt the user to check the criteria to apply, all checked by default."""
    return inquirer.checkbox(
        message="Select the criteria:",
        instruction="(use `space` to toggle and `enter` to confirm)",
        invalid_message="please select at least one criterion",
        choices=[{"name": criterion.label, "value": criterion, "enabled": True} for criterion in criteria],
        validate=lambda result: len(result) > 0,
        max_height="100%"
    ).execute()

def select_exports(exports: List["HostExport"]) -> List["HostExport"]:
    """Prompt the user to check the sites to export, all checked by default. The result may be empty."""
    # Dicts, not Choice objects, for the same reason as in select_actions().
    return inquirer.checkbox(
        message="Select the servers to export:",
        instruction="(use `space` to toggle and `enter` to confirm)",
        choices=[{"name": export.label, "value": export, "enabled": True} for export in exports],
        max_height="100%"
    ).execute()

def select_actions(sections: List[Tuple[str, List["Action"]]]) -> List["Action"]:
    """Prompt the user to check the changes to apply, listed under their section title and checked as proposed."""
    # Dicts, not InquirerPy Choice objects: InquirerPy turns a Choice into a dict with dataclasses.asdict(), which
    # also converts dataclass values recursively, so the prompt would return dicts instead of the Action objects.
    choices: List[Union[Dict[str, Any], Separator]] = []
    for title, actions in sections:
        choices.append(Separator(f"-- {title} --"))
        choices += [{"name": action.label, "value": action, "enabled": action.checked} for action in actions]
    return inquirer.checkbox(
        message="Select the changes to apply:",
        instruction="(use `space` to toggle and `enter` to confirm)",
        choices=choices,
        max_height="100%"
    ).execute()
