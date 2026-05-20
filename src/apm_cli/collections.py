"""Collection file parsing and resolution.

A collection is a curated external ``.yml`` file listing APM and MCP
dependencies to install together.  Collections can be referenced from
``apm.yml`` via the ``collections:`` key — either as local file paths
or as git references (``owner/repo#path/to/file.yml``).

Public API::

    parse_collection_file(path)              -- parse a .yml file into a CollectionReference
    is_local_collection(entry)               -- True if entry is a local path (not git ref)
    resolve_local_collection_path(raw, base) -- expand ~ and resolve relative to base
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models.dependency.mcp import MCPDependency
    from .models.dependency.reference import DependencyReference

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionReference:
    """Parsed representation of a collection ``.yml`` file."""

    entry: str
    resolved_path: Path | None
    name: str
    description: str | None
    apm_dependencies: list[DependencyReference]
    mcp_dependencies: list[MCPDependency]


def parse_collection_file(
    file_path: Path,
    *,
    entry: str = "",
) -> CollectionReference:
    """Parse a ``.yml`` collection file from disk.

    The file must contain a ``name`` field and an optional ``dependencies``
    mapping with ``apm`` and/or ``mcp`` lists — the same schema as the
    ``dependencies`` block in ``apm.yml``.

    Args:
        file_path: Absolute path to the collection ``.yml`` file.
        entry: Original entry string from ``apm.yml`` (for provenance).

    Returns:
        A :class:`CollectionReference` with parsed dependencies.

    Raises:
        FileNotFoundError: If *file_path* does not exist.
        ValueError: If the file is malformed or missing ``name``.
    """
    from .models.apm_package import APMPackage
    from .utils.yaml_io import load_yaml

    if not file_path.exists():
        raise FileNotFoundError(f"Collection file not found: {file_path}")

    data = load_yaml(file_path)
    if not isinstance(data, dict):
        raise ValueError(f"Collection file must contain a YAML mapping: {file_path}")

    if "name" not in data:
        raise ValueError(f"Collection file missing required 'name' field: {file_path}")

    dependencies: dict = {}
    raw_deps = data.get("dependencies")
    if raw_deps is not None:
        if not isinstance(raw_deps, dict):
            raise ValueError(
                f"Invalid 'dependencies' in collection {file_path}: "
                f"expected a mapping with 'apm:' and/or 'mcp:' keys, "
                f"got {type(raw_deps).__name__}"
            )
        dependencies = APMPackage._parse_dependency_dict(raw_deps, label="collection ")

    from .models.dependency.mcp import MCPDependency
    from .models.dependency.reference import DependencyReference

    apm_deps = [d for d in dependencies.get("apm", []) if isinstance(d, DependencyReference)]
    mcp_deps = [d for d in dependencies.get("mcp", []) if isinstance(d, MCPDependency)]

    return CollectionReference(
        entry=entry or str(file_path),
        resolved_path=file_path.resolve(),
        name=data["name"],
        description=data.get("description"),
        apm_dependencies=apm_deps,
        mcp_dependencies=mcp_deps,
    )


def is_local_collection(entry: str) -> bool:
    """Return ``True`` if *entry* is a local filesystem path, not a git ref.

    Local paths start with ``/``, ``./``, ``../``, or ``~``.  Everything
    else is treated as a git reference (``owner/repo#path``).
    """
    return entry.startswith(("/", "./", "../", "~"))


def resolve_local_collection_path(raw_path: str, base_dir: Path) -> Path:
    """Resolve a local collection path to an absolute ``Path``.

    Tilde (``~``) is expanded.  Relative paths are resolved against
    *base_dir* (typically the directory containing ``apm.yml``).

    Raises:
        FileNotFoundError: If the resolved path does not exist.
    """
    expanded = Path(raw_path).expanduser()
    if expanded.is_absolute():
        resolved = expanded
    else:
        resolved = (base_dir / expanded).resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Collection file not found: {resolved} (from '{raw_path}')")
    return resolved


def expand_collection_mcp_deps(apm_package) -> list:
    """Return MCP dependencies from local collections referenced in *apm_package*.

    Git-based collection MCP deps are not expanded here — they require the
    downloader which is only available during the resolve phase.
    """
    result: list = []
    base = apm_package.package_path or Path.cwd()
    for entry in apm_package.get_collection_entries():
        if not is_local_collection(entry):
            continue
        try:
            resolved = resolve_local_collection_path(entry, base)
            coll = parse_collection_file(resolved, entry=entry)
            result.extend(coll.mcp_dependencies)
        except (FileNotFoundError, ValueError) as exc:
            _logger.warning("Skipping MCP deps from collection %s: %s", entry, exc)
    return result


def add_collections_to_manifest(
    collection_entries,
    manifest_path: Path,
    dry_run: bool,
    logger,
    scope,
) -> None:
    """Persist ``--collection`` entries to ``apm.yml``'s ``collections:`` key.

    Validates local collection files upfront.  Git-based references are
    validated at resolve time.  Already-present entries are silently skipped.

    Raises:
        FileNotFoundError: If a local collection file does not exist.
        ValueError: If a local collection file is malformed.
        OSError: If writing to the manifest fails.
    """
    from .models.apm_package import clear_apm_yml_cache
    from .utils.yaml_io import dump_yaml, load_yaml

    data = load_yaml(manifest_path)
    if data is None:
        data = {}

    existing = list(data.get("collections") or [])
    added: list[str] = []

    for entry in collection_entries:
        if entry in existing:
            if logger:
                logger.verbose_detail(f"Collection already in manifest: {entry}")
            continue

        if is_local_collection(entry):
            base_dir = manifest_path.parent
            resolved = resolve_local_collection_path(entry, base_dir)
            parse_collection_file(resolved, entry=entry)

        existing.append(entry)
        added.append(entry)

    if not added:
        return

    if dry_run:
        if logger:
            for entry in added:
                logger.progress(f"Would add collection: {entry}")
        return

    data["collections"] = existing
    dump_yaml(data, manifest_path)
    if logger:
        logger.success(f"Updated apm.yml with {len(added)} collection(s)")

    clear_apm_yml_cache()
