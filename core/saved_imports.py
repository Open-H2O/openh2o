# SPDX-License-Identifier: AGPL-3.0-or-later
"""A note of how one file is loaded, and the load that follows it.

``save_import`` keeps the note and ``load_saved_import`` follows it: the file's
headings are renamed to the ones the import reads, in a temporary copy, and the
import's own command does the rest. No import has mapping code of its own here,
and this module names no optional module: a command is found in Django's list
of commands, and its options are read from its own argument parser.
"""
import csv
import io
import json
import os
import re
import shutil
import tempfile
import unicodedata
from urllib.parse import unquote

from django.core.management import call_command, get_commands, load_command_class
from django.core.management.base import CommandError, OutputWrapper
from django.utils import timezone

from core import import_commands
from core.models import SavedImport
from core.modules import enabled_modules, local_apps_for

#: Options that are chosen at each load, never saved.
CHOSEN_AT_LOAD = ("accept-changes", "dry-run", "json")
#: The options Django gives every command.
_DJANGO_OPTIONS = {
    "help", "version", "verbosity", "settings", "pythonpath", "traceback", "no_color",
    "force_color", "skip_checks",
}
#: The endings a delimited text file has. Column matches work on these alone.
TEXT_ENDINGS = (".csv", ".tab", ".txt")
_NOT_TEXT_ENDINGS = tuple(
    e for e in (*import_commands.FILE_ENDINGS, ".xls") if e not in TEXT_ENDINGS
)

# -- secrets ------------------------------------------------------------------------------------

_SIGN_IN = "a user name or password before an @ in an address"
_SIGN_IN_PATTERNS = [re.compile(pattern, re.IGNORECASE) for pattern in (
    # scheme://name@host and //name@host
    r"//[^/\s?#]*[^/\s?#@]@",
    # name:password@host; two numbers, as a time of day is, are not one
    r"(?<![\w/.+-])(?!mailto:)(?!\d+:\d+@)[\w.+%-]+:[^\s/@]+@[\w\[]",
    # name@host:path and name@host/path; a second address after the slash is not a path
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+(?::(?=\S)|/(?![^\s/]*@))",
    # name@ a numbered host
    r"(?<![\w.+-])[\w.+-]+@\d{1,3}(?:\.\d{1,3}){3}",
    # sftp name@host
    r"\b(?:ssh|sftp|scp|rsync|ftp)\b(?:\s+-\S+(?:\s+\S+)?)*\s+[^\s@]+@",
)]
_WRITTEN_DOWN = "a password, token or key"
_WRITTEN_DOWN_PATTERNS = [
    # curl -u name:password
    re.compile(r"(?<!\S)(?:-u|--user)(?:\s+|=)?['\"]?[^\s:'\"]+:[^\s'\"]+"),
    re.compile(r"\bauthorization\s*:\s*\S", re.IGNORECASE),
    re.compile(r"\bBearer\s+\S"),
    # name: X, name=X and "name": "X"; the name may end a longer one, as in DB_PASSWORD
    re.compile(
        r"(?<![A-Za-z])(?:passwords?|passwd|pwd|passcode|passphrase|tokens?|secrets?"
        r"|(?:api|access|secret|private)[\s_-]?key)['\"]?\s*[:=]\s*\S",
        re.IGNORECASE,
    ),
    # "pass" and "pw" are words too ("second pass:"), so only where they open a clause
    re.compile(r"(?:^|[^A-Za-z\s]|[,;.(]\s)\s*(?:pass|pw)['\"]?\s*[:=]\s*\S",
               re.IGNORECASE | re.MULTILINE),
    # --password X and --http-password X
    re.compile(r"(?<!\S)--(?!ask-)(?:[\w-]*-)?password(?:\s+|=)\S"),
    re.compile(r"\bsshpass\s+(?:-\S+\s+)*?-p\s*\S"),
]
#: A name and its "=" in an address, or in a list of settings parted by semicolons,
#: with the mark before it.
_NAMED_IN_AN_ADDRESS = re.compile(r"(^|[?&#;])\s*([\w.-]+)\s*=")
#: A name holding one of these whole words names a secret.
_SECRET_WORDS = {
    "passwd", "pwd", "passcode", "pass", "pw", "signature", "sig", "auth", "oauth",
    "credential", "credentials", "jwt",
}
#: So does a name holding a word that ends in one of these.
_SECRET_ENDINGS = ("password", "passphrase", "token", "tokens", "secret", "sessionid", "sessid")
#: A name that is one of these, its separators aside, names one too.
_SECRET_NAMES = {
    "username", "userid", "session", "authorization", "apikey", "accesskey",
    "accountkey", "sharedaccesskey", "subscriptionkey", "secretkey", "privatekey", "authkey",
    "rlkey",
}
#: These are also how a person explains a file ("Code = A means active"), so they
#: name a secret only after "?", "&" or "#".
_SECRET_IN_AN_ADDRESS_ONLY = {"key", "code", "user", "login", "sid", "pin"}


def _names_a_secret(mark, name):
    words = [
        word.lower()
        for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)
    ]
    whole = "".join(words)
    if whole in _SECRET_IN_AN_ADDRESS_ONLY:
        return mark in ("?", "&", "#")
    if _SECRET_WORDS & set(words) or whole in _SECRET_NAMES:
        return True
    # A compound such as x_key, sessionToken or PHPSESSID.
    return (len(words) > 1 and "key" in words) or any(
        word.endswith(_SECRET_ENDINGS) for word in words
    )


def secret_in(text):
    """The kind of secret ``text`` holds, or "". The secret itself is never returned."""
    # Twice: an address carried inside an address is encoded once more.
    text = unquote(unquote(unicodedata.normalize("NFKC", text)))
    if any(pattern.search(text) for pattern in _SIGN_IN_PATTERNS):
        return _SIGN_IN
    if any(_names_a_secret(*found) for found in _NAMED_IN_AN_ADDRESS.findall(text)):
        return "a password, token, key or signature in an address"
    if any(pattern.search(text) for pattern in _WRITTEN_DOWN_PATTERNS):
        return _WRITTEN_DOWN
    return ""


def refuse_secrets(values):
    """Raise a CommandError for the first of ``(what it is, text)`` that holds a secret."""
    for what, text in values:
        kind = secret_in(text)
        if kind:
            raise CommandError(
                f"The {what} has a user name, password, token or key in it. Take that part out, "
                "then write in words where the sign-in is kept."
            )


# -- the command ----------------------------------------------------------------------------------


def command_for(name):
    """The import command ``name`` of a module this site runs, ready to run."""
    app = get_commands().get(name)
    if not name.startswith("import_") or app not in local_apps_for(enabled_modules()):
        raise CommandError(
            "A saved import needs the name of an import command this site runs, "
            "such as import_wells."
        )
    return load_command_class(app, name)


def _parser(command, name):
    return command.create_parser("manage.py", name)


def _file_action(command, parser):
    return next(a for a in parser._actions if a.dest == command.file_argument)


def _options_of(command, name):
    """``{option name: argparse action}`` for the options a saved import may hold."""
    found = {}
    for action in _parser(command, name)._actions:
        if action.dest in _DJANGO_OPTIONS or action.dest == command.file_argument:
            continue
        for flag in action.option_strings:
            if flag.startswith("--") and flag[2:] not in CHOSEN_AT_LOAD:
                found[flag[2:]] = action
    return found


def _takes_a_list(action):
    return type(action).__name__ == "_AppendAction"


def read_options(name, words):
    """``{option: value}`` of the ``--option key=value`` words, checked against the parser."""
    command = command_for(name)
    known = _options_of(command, name)
    options = {}
    for word in words:
        key, separator, value = word.partition("=")
        key = key.strip().removeprefix("--")
        if key in CHOSEN_AT_LOAD:
            raise CommandError(f"--{key} is chosen at each load and is not saved.")
        action = known.get(key)
        if action is None:
            listed = ", ".join(sorted(known)) or "none"
            raise CommandError(f"{name} has no option by that name. Its options are: {listed}.")
        if action.nargs == 0:
            if separator:
                raise CommandError(f"--option {key} does not take a value.")
            options[key] = True
        elif not separator:
            raise CommandError(f"Write --option {key}=VALUE.")
        elif _takes_a_list(action):
            options.setdefault(key, []).append(value)
        else:
            options[key] = value
    return options


def check_record(record):
    """Refuse a saved import that could not be run as written."""
    command = command_for(record.command)
    refuse_secrets([
        ("name", record.name),
        ("location", record.location),
        ("text of how to get the file", record.how_to_get),
        *(("column match", side) for pair in record.columns.items() for side in pair),
        *(("value of an option", value) for value in _values(record.options)),
    ])
    known = _options_of(command, record.command)
    for key, value in record.options.items():
        action = known.get(key)
        if action is None:
            raise CommandError(f"{record.command} does not have an option a saved import holds.")
        for one in [] if value is True else value if isinstance(value, list) else [value]:
            try:
                read = action.type(one) if action.type else one
            except (TypeError, ValueError):
                read = None
            if read is None or (action.choices is not None and read not in action.choices):
                raise CommandError(f"{record.command} does not take that value for --{key}.")
    for key, action in known.items():
        if action.required and key not in record.options:
            raise CommandError(f"{record.command} needs --option {key}=VALUE.")
    if record.columns:
        if not command.takes_column_matches or record.location.strip().lower().endswith(
            _NOT_TEXT_ENDINGS
        ):
            raise CommandError(
                "Column matches are for CSV files. For a map file, a JSON file or an Excel "
                "file, save the command's own options with --option."
            )
        options = _parsed(command, record)
        for theirs in record.columns:
            if not command.could_read(theirs, options):
                raise CommandError(
                    f"{record.command} does not read a column headed {theirs}. It reads: "
                    f"{', '.join(command.heading_names(options))}."
                )


def _values(options):
    for value in options.values():
        if value is not True:
            yield from value if isinstance(value, list) else [value]


def read_columns(words):
    """``{the import's heading: the file's}`` of the ``--column`` words."""
    columns = {}
    taken = set()
    for word in words:
        theirs, separator, mine = word.partition("=")
        theirs, mine = theirs.strip(), mine.strip()
        if not separator or not theirs or not mine:
            raise CommandError(
                "Write each --column as the heading the import reads, an equals sign and the "
                "file's heading."
            )
        if _key(theirs) in {_key(t) for t in columns} or _key(mine) in taken:
            raise CommandError("Each heading can be named in one --column only.")
        columns[theirs] = mine
        taken.add(_key(mine))
    return columns


def as_dict(record):
    """A saved import as the list prints it under --json."""
    return {
        "name": record.name,
        "command": record.command,
        "location": record.location,
        "how_to_get": record.how_to_get,
        "columns": record.columns,
        "options": record.options,
        "last_loaded_at": (
            record.last_loaded_at.isoformat() if record.last_loaded_at else None
        ),
        "last_file": record.last_file,
        "last_result": record.last_result,
    }


#: The counts of a load as the page words them, in the order it prints them.
_COUNT_WORDS = (
    ("new", "new"), ("changed", "changed"), ("unchanged", "unchanged"),
    ("repeated", "repeated"), ("check", "waiting"), ("kept", "kept as they were"),
    ("finalized", "in a finalized year"), ("unclear", "unclear"), ("refused", "not saved"),
)


def for_page(record):
    """A saved import as the Saved imports page shows it."""
    try:
        loads = command_for(record.command).loads
    except CommandError:
        loads = ""
    counts = record.last_result.get("counts", {})
    return {
        "record": record,
        "loads": loads,
        "columns": sorted(record.columns.items()),
        "counts": ", ".join(f"{counts[key]} {word}" for key, word in _COUNT_WORDS if counts.get(key)),
        "waiting": record.last_result.get("exit_code") == 3,
        "incomplete": record.last_result.get("exit_code") == 1,
    }


def write_record(stdout, record):
    stdout.write(record.name)
    stdout.write(f"  Command: {record.command}")
    stdout.write(f"  Location: {record.location}")
    stdout.write(f"  How to get the file: {record.how_to_get}")
    for theirs, mine in sorted(record.columns.items()):
        stdout.write(f"  Column: {theirs} = {mine}")
    for key, value in sorted(record.options.items()):
        for one in value if isinstance(value, list) else [value]:
            stdout.write(f"  Option: {key}" if one is True else f"  Option: {key}={one}")
    if record.last_loaded_at:
        when = timezone.localtime(record.last_loaded_at).strftime("%Y-%m-%d %H:%M")
        stdout.write(
            f"  Last loaded: {when}, {record.last_file}, exit code "
            f"{record.last_result.get('exit_code')}"
        )
    else:
        stdout.write("  Last loaded: never")


# -- the headings ---------------------------------------------------------------------------------


def _key(heading):
    return heading.strip().casefold()


def _decoded(raw):
    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue


def rename_headings(data, columns, delimiter, heading_lines, name):
    """The file of :func:`_renamed`, without the headings."""
    return _renamed(data, columns, delimiter, heading_lines, name)[0]


def _renamed(data, columns, delimiter, heading_lines, name):
    """``(data with the file's headings renamed to the import's, the headings)``; every
    other byte stays as it was.

    ``columns`` is ``{the import's heading: the file's}``; ``heading_lines`` how many
    of the first records may be the one holding the headings; ``name`` the saved
    import's, for a refusal.
    """
    mark = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
    body = data[len(mark):]
    if body.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0", b"\xff\xfe", b"\xfe\xff")) or (
        b"\x00" in body[:4096]
    ):
        raise CommandError(
            "OpenH2O cannot read the headings of this file. Save it as CSV and load it again."
        )
    # Latin-1 gives one character a byte, so a place in the text is a place in the file.
    text = body.decode("latin-1")
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", text)
    reader = csv.reader(iter(lines), delimiter=delimiter)
    wanted = {_key(mine): theirs for theirs, mine in columns.items()}
    best, start = None, 0
    try:
        for _ in range(heading_lines):
            record = next(reader, None)
            if record is None:
                break
            end = sum(len(line) for line in lines[:reader.line_num])
            cells = [_decoded(cell.encode("latin-1"))[0] for cell in record]
            found = len({_key(c) for c in cells} & set(wanted))
            if best is None or found > best[0]:
                best = (found, cells, start, end)
            start = end
    except csv.Error:
        raise CommandError(
            "OpenH2O cannot read the headings of this file. Save it as CSV and load it again."
        )
    _found, cells, start, end = best or (0, [], 0, 0)
    present = {_key(c) for c in cells}
    for theirs, mine in columns.items():
        if _key(mine) not in present:
            raise CommandError(
                f"OpenH2O did not load this file because it does not have the heading {mine}. "
                f"Saved import {name} reads that heading as {theirs}."
            )
    renamed = [wanted.get(_key(c), c) for c in cells]
    changed = {_key(wanted[_key(c)]) for c in cells if _key(c) in wanted}
    keys = [_key(c) for c in renamed]
    for key in changed:
        if keys.count(key) > 1:
            theirs = next(t for t in columns if _key(t) == key)
            raise CommandError(
                f"Two columns of the file would be named {theirs}. Nothing was loaded."
            )
    span = text[start:end]
    ending = span[len(span.rstrip("\r\n")):]
    line = io.StringIO()
    csv.writer(line, delimiter=delimiter, lineterminator=ending).writerow(renamed)
    encoding = _decoded(span.encode("latin-1"))[1]
    try:
        heading = line.getvalue().encode(encoding)
    except UnicodeEncodeError:
        heading = line.getvalue().encode("utf-8")
    copy = mark + text[:start].encode("latin-1") + heading + text[end:].encode("latin-1")
    return copy, renamed


def _delimiter(data, path, options):
    """The delimiter the import would read the file with."""
    if options.get("delimiter"):
        return options["delimiter"]
    ending = os.path.splitext(path)[1].lower()
    if ending == ".tab":
        return "\t"
    if ending != ".txt":
        return ","
    sample = data.decode("utf-8-sig", errors="replace")[:8192]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t").delimiter
    except csv.Error:
        return "\t"


# -- the load -------------------------------------------------------------------------------------


class _Restored(io.TextIOBase):
    """Writes to ``stream`` with the temporary folder's name put back to the person's."""

    def __init__(self, stream, temporary, original):
        self.stream = stream
        self.temporary = temporary
        self.original = original

    def restore(self, text):
        if not self.temporary:
            return text
        return text.replace(self.temporary + os.sep, self.original).replace(
            self.temporary, self.original
        )

    def write(self, text):
        self.stream.write(self.restore(text))
        return len(text)


def _parsed(command, record):
    """The command's options as the saved import would give them."""
    parser = _parser(command, record.command)
    return vars(parser.parse_args(_argv(command, record, "file.csv", [])))


def _argv(command, record, path, flags):
    parser = _parser(command, record.command)
    file_action = _file_action(command, parser)
    if file_action.option_strings:
        words = [f"{file_action.option_strings[0]}={path}"]
    else:
        words = [f"./{path}" if path.startswith("-") else path]
    for key, value in record.options.items():
        for one in value if isinstance(value, list) else [value]:
            words.append(f"--{key}" if one is True else f"--{key}={one}")
    return words + flags


def _temporary_copy(command, record, path, folder):
    """The file with its headings renamed, under its own name in ``folder``."""
    if not path.lower().endswith(TEXT_ENDINGS):
        raise CommandError(
            "This saved import matches columns, which works on a CSV file only."
        )
    import_commands.require_file(path)
    with open(path, "rb") as handle:
        data = handle.read()
    renamed, headings = _renamed(
        data, record.columns, _delimiter(data, path, record.options),
        command.heading_lines, record.name,
    )
    # A match the import would pass over, for another column or altogether, stops the load.
    read = command.headings_taken(headings, _parsed(command, record), renamed)
    for theirs, mine in record.columns.items():
        if theirs not in read:
            raise CommandError(
                f"The saved import {record.name} reads the file's column {mine} as {theirs}, "
                f"and {record.command} would not read it from this file. Nothing was loaded."
            )
    copy = os.path.join(folder, os.path.basename(path))
    with open(copy, "wb") as handle:
        handle.write(renamed)
    return copy


def load(record, path, *, dry_run, accept_changes, as_json, stdout):
    """Run the saved command on ``path``, printing and ending as that command does.

    A real run that gave counts is recorded on the saved import.
    """
    command = None
    folder = ""
    held = io.StringIO()
    try:
        command = command_for(record.command)
        check_record(record)
        run_on = path
        if record.columns:
            folder = tempfile.mkdtemp()
            run_on = _temporary_copy(command, record, path, folder)
    except Exception as exc:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
        if not isinstance(exc, CommandError):
            exc = CommandError(f"{type(exc).__name__}: {exc}")
        if as_json:
            stdout.write(json.dumps({
                "import": getattr(command, "import_name", ""),
                "file": os.path.basename(path),
                "error": str(exc),
                "saved_import": record.name,
            }))
        raise exc

    original = os.path.join(os.path.dirname(path), "")
    stream = _Restored(held if as_json else stdout, folder, original)
    flags = [
        flag for flag, wanted in (
            ("--dry-run", dry_run), ("--accept-changes", accept_changes), ("--json", as_json),
        ) if wanted
    ]
    # A command reads where to print before it reads a wrong option.
    command.stdout = OutputWrapper(stream)
    error = None
    try:
        call_command(command, *_argv(command, record, run_on, flags), stdout=stream)
    except CommandError as exc:
        error = CommandError(stream.restore(str(exc)), returncode=exc.returncode)
    except Exception as exc:
        if not folder:
            raise
        error = CommandError(stream.restore(f"{type(exc).__name__}: {exc}"))
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
        if as_json:
            _print_with_name(stdout, held.getvalue(), record.name)

    comparison = command.result_comparison
    if comparison is not None and not comparison.error and not dry_run:
        record.last_loaded_at = timezone.now()
        record.last_file = os.path.basename(path)[:255]
        counts = comparison.as_json()["counts"]
        # Readings saved on a yes are counted in "new" and no longer wait.
        counts["check"] -= comparison.checks_saved
        record.last_result = {
            "counts": counts,
            "exit_code": error.returncode if error else 0,
        }
        record.save(update_fields=["last_loaded_at", "last_file", "last_result"])
    if error:
        raise error


def _print_with_name(stdout, text, name):
    if not text.strip():
        return
    try:
        found = json.loads(text)
    except ValueError:
        stdout.write(text)
        return
    found["saved_import"] = name
    stdout.write(json.dumps(found))


def saved(name):
    record = SavedImport.objects.filter(name=name.strip()).first()
    if record is None:
        names = ", ".join(SavedImport.objects.order_by("name").values_list("name", flat=True))
        raise CommandError(f"No saved import has that name. Saved imports: {names or 'none'}.")
    return record
