"""Read project manifests and enforce bundle path semantics."""
from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
import unicodedata
from typing import Optional

from config import read_config


def relative_path(value: object, field: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError(f"{field} expects a non-empty relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{field} path escapes project: {value}")
    return path


def check_spelling(root: Path, path: PurePosixPath, field: str, names: dict[Path, set[str]], optional: bool = False) -> None:
    parent = root
    for part in path.parts:
        if part == "..":
            parent = parent / part
            continue
        if parent not in names:
            try:
                names[parent] = set(os.listdir(parent))
            except PermissionError:
                if field != "source":
                    raise
                # A CLI source can be reached through an ancestor with search permission only.
                parent = parent / part
                continue
            except (NotADirectoryError, FileNotFoundError):
                if optional:
                    return
                raise
        if part not in names[parent]:
            folded = unicodedata.normalize("NFC", part).casefold()
            matches = sorted(n for n in names[parent] if unicodedata.normalize("NFC", n).casefold() == folded)
            if matches:
                raise ValueError(f"{field} path {path}: case mismatch for {part!r}; on disk: {', '.join(matches)}")
            if optional:
                return
            raise ValueError(f"missing {field} path: {path}")
        parent = parent / part
        if field != "source" and parent.is_symlink():
            # Include traversal enforces symlink policy. Never inspect an excluded symlink target.
            break


def contains_php_tag(path: Path) -> bool:
    with path.open("rb") as stream:
        tail = b""
        while chunk := stream.read(65536):
            data = tail + chunk
            if re.search(rb"<\?(?:php(?=[^a-z0-9_])|=)", data, re.I):
                return True
            tail = data[-5:]
        return tail.lower().endswith(b"<?php")


ROOT_EXPRESSIONS = {"BUNDLE": "'app://bundle'", "BINARY_DIR": "dirname(PHP_BINARY)"}


@dataclass(frozen=True)
class Manifest:
    entry: str
    files: dict[str, Path]
    directories: set[str]
    roots: dict[str, str]
    protected: dict[str, str]


def collect(source: Path, output: Optional[Path] = None) -> Manifest:
    if source.suffix.lower() != ".json":
        return Manifest(source.name, {source.name: source}, {""}, {}, {})

    config = read_config(source)
    if not isinstance(config, dict) or set(config) - {"entry", "include", "exclude", "root_constants", "protect"}:
        raise ValueError("expected entry, include and optional exclude, root_constants or protect")
    roots = config.get("root_constants", {})
    if not isinstance(roots, dict):
        raise ValueError("root_constants must be an object")
    for name, origin in roots.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"invalid root constant name: {name!r}")
        if not isinstance(origin, str) or origin not in ROOT_EXPRESSIONS:
            raise ValueError(f"root_constants.{name} must be BUNDLE or BINARY_DIR")
    root = source.parent
    names = {}
    def manifest_path(value, field):
        path = relative_path(value, field)
        # visit() checks existence after applying exclusions, including optional inputs.
        check_spelling(root, path, field, names, optional=field in ("include", "exclude"))
        return path

    entry = str(manifest_path(config.get("entry"), "entry"))
    includes = config.get("include")
    excludes = config.get("exclude", [])
    if not isinstance(includes, list) or not isinstance(excludes, list):
        raise ValueError("include and exclude must be arrays of relative paths")
    excluded = {manifest_path(item, "exclude") for item in excludes}
    files = {}
    directories = {""}

    def visit(path):
        rel = path.relative_to(root)
        if rel in excluded or any(parent in excluded for parent in rel.parents):
            return
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"symlink in included path: {rel}")
        if path.is_dir():
            directories.add(rel.as_posix() if rel.parts else "")
            for child in sorted(path.iterdir()):
                visit(child)
        elif path.is_file():
            files[rel.as_posix()] = path
        else:
            raise ValueError(f"missing or unsupported input: {rel}")

    for item in includes:
        included = manifest_path(item, "include")
        if output is not None and output.is_relative_to(root / included):
            rel = output.relative_to(root)
            if rel not in excluded and not any(parent in excluded for parent in rel.parents):
                raise ValueError(f"output is included by the manifest: {rel}")
        visit(root / included)
    if entry not in files:
        raise ValueError(f"entry is missing from included files: {entry}")
    rules = config.get("protect", {})
    if not isinstance(rules, dict):
        raise ValueError("protect must map included paths to PRIVATE or DECLARATIONS")
    policies = {}
    included = {PurePosixPath(name) for name in directories | files.keys()}
    included.update(parent for path in list(included) for parent in path.parents)
    for name, mode in rules.items():
        path = manifest_path(name, "protect")
        if path not in included or path in policies or mode not in ("PRIVATE", "DECLARATIONS"):
            raise ValueError(f"invalid or unmatched protect rule: {name!r} ({mode!r})")
        policies[path] = mode

    protected = {}
    for name, source_file in files.items():
        path = PurePosixPath(name)
        rule = next((p for p in (path, *path.parents) if p in policies), None)
        if rule is None:
            continue
        # Explicit file rules support arbitrary suffixes. Only sniff extensionless scripts.
        if path == rule or path.suffix.lower() in (".php", ".inc", ".phtml") or (
            not path.suffix and contains_php_tag(source_file)
        ):
            protected[name] = policies[rule]
    if policies and not protected:
        raise ValueError("protect rules selected no files to protect")
    return Manifest(entry, files, directories, roots, protected)
