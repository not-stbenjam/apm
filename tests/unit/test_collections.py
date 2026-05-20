"""Unit tests for the collections feature.

Covers:
- Collection file parsing (parse_collection_file)
- Local collection path resolution (resolve_local_collection_path, is_local_collection)
- APMPackage.collections field and get_collection_entries()
- LockedCollection serialization in lockfile
- Lockfile semantic equivalence with collections
"""

from pathlib import Path

import pytest
import yaml

from apm_cli.collections import (
    CollectionReference,
    add_collections_to_manifest,
    expand_collection_mcp_deps,
    is_local_collection,
    parse_collection_file,
    resolve_local_collection_path,
)
from apm_cli.models.dependency.reference import DependencyReference
from apm_cli.deps.lockfile import LockedCollection, LockFile
from apm_cli.models.apm_package import APMPackage, clear_apm_yml_cache


def _write_yaml(path: Path, data: dict) -> Path:
    path.write_text(yaml.dump(data), encoding="utf-8")
    return path


# ---------------------------------------------------------------
# parse_collection_file
# ---------------------------------------------------------------


class TestParseCollectionFile:
    def test_minimal_collection(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "dev-tools.yml",
            {
                "name": "dev-tools",
                "dependencies": {
                    "apm": ["owner/repo-a", "owner/repo-b"],
                },
            },
        )
        ref = parse_collection_file(coll_path, entry="./dev-tools.yml")

        assert ref.name == "dev-tools"
        assert ref.entry == "./dev-tools.yml"
        assert ref.resolved_path == coll_path.resolve()
        assert len(ref.apm_dependencies) == 2
        urls = {d.repo_url for d in ref.apm_dependencies}
        assert urls == {"owner/repo-a", "owner/repo-b"}

    def test_collection_with_mcp_deps(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "mcp-tools.yml",
            {
                "name": "mcp-tools",
                "dependencies": {
                    "mcp": [
                        {"name": "io.github.test/server", "transport": "stdio"},
                    ],
                },
            },
        )
        ref = parse_collection_file(coll_path)

        assert ref.name == "mcp-tools"
        assert len(ref.mcp_dependencies) == 1
        assert ref.mcp_dependencies[0].name == "io.github.test/server"

    def test_collection_with_description(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "tools.yml",
            {
                "name": "tools",
                "description": "A curated set of tools",
                "dependencies": {"apm": ["org/tool"]},
            },
        )
        ref = parse_collection_file(coll_path)
        assert ref.description == "A curated set of tools"

    def test_collection_no_dependencies(self, tmp_path):
        coll_path = _write_yaml(tmp_path / "empty.yml", {"name": "empty"})
        ref = parse_collection_file(coll_path)
        assert ref.apm_dependencies == []
        assert ref.mcp_dependencies == []

    def test_missing_name_raises(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "bad.yml",
            {"dependencies": {"apm": ["owner/repo"]}},
        )
        with pytest.raises(ValueError, match="missing required 'name'"):
            parse_collection_file(coll_path)

    def test_non_dict_raises(self, tmp_path):
        path = tmp_path / "bad.yml"
        path.write_text("- item1\n- item2\n", encoding="utf-8")
        with pytest.raises(ValueError, match="YAML mapping"):
            parse_collection_file(path)

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            parse_collection_file(tmp_path / "missing.yml")

    def test_invalid_dependencies_type(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "bad.yml",
            {"name": "bad", "dependencies": "not-a-dict"},
        )
        with pytest.raises(ValueError, match="expected a mapping"):
            parse_collection_file(coll_path)

    def test_frozen_dataclass(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "frozen.yml",
            {"name": "frozen", "dependencies": {"apm": ["owner/repo"]}},
        )
        ref = parse_collection_file(coll_path)
        with pytest.raises(AttributeError):
            ref.name = "mutated"


# ---------------------------------------------------------------
# is_local_collection / resolve_local_collection_path
# ---------------------------------------------------------------


class TestIsLocalCollection:
    @pytest.mark.parametrize(
        "entry",
        [
            "/absolute/path.yml",
            "./relative.yml",
            "../parent.yml",
            "~/home.yml",
        ],
    )
    def test_local_paths(self, entry):
        assert is_local_collection(entry) is True

    @pytest.mark.parametrize(
        "entry",
        [
            "owner/repo#collections/tools.yml",
            "org/repo#file.yml@v1.0",
            "github.com/org/repo",
        ],
    )
    def test_git_refs(self, entry):
        assert is_local_collection(entry) is False


class TestDeduplication:
    """Direct deps win over collection deps (mirrors pipeline.py logic)."""

    def test_direct_dep_wins_over_collection(self, tmp_path):
        clear_apm_yml_cache()
        coll_path = _write_yaml(
            tmp_path / "tools.yml",
            {
                "name": "tools",
                "dependencies": {
                    "apm": ["owner/repo-a", "owner/repo-b"],
                },
            },
        )
        ref = parse_collection_file(coll_path)
        collection_apm_deps = ref.apm_dependencies

        direct_dep = DependencyReference.parse("owner/repo-a")
        direct_keys = {direct_dep.get_identity()}
        deduped = [d for d in collection_apm_deps if d.get_identity() not in direct_keys]

        assert len(deduped) == 1
        assert deduped[0].repo_url == "owner/repo-b"

    def test_no_overlap_keeps_all(self, tmp_path):
        coll_path = _write_yaml(
            tmp_path / "tools.yml",
            {
                "name": "tools",
                "dependencies": {"apm": ["owner/repo-a"]},
            },
        )
        ref = parse_collection_file(coll_path)
        collection_apm_deps = ref.apm_dependencies

        direct_dep = DependencyReference.parse("owner/repo-b")
        direct_keys = {direct_dep.get_identity()}
        deduped = [d for d in collection_apm_deps if d.get_identity() not in direct_keys]

        assert len(deduped) == 1


class TestResolveLocalCollectionPath:
    def test_relative_path(self, tmp_path):
        coll = tmp_path / "tools.yml"
        coll.write_text("name: tools\n", encoding="utf-8")
        resolved = resolve_local_collection_path("./tools.yml", tmp_path)
        assert resolved == coll.resolve()

    def test_absolute_path(self, tmp_path):
        coll = tmp_path / "abs.yml"
        coll.write_text("name: abs\n", encoding="utf-8")
        resolved = resolve_local_collection_path(str(coll), tmp_path)
        assert resolved == coll.resolve()

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="Collection file not found"):
            resolve_local_collection_path("./missing.yml", tmp_path)


# ---------------------------------------------------------------
# APMPackage.collections field
# ---------------------------------------------------------------


class TestAPMPackageCollections:
    def test_parse_collections_from_yml(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": [
                    "myorg/team-collections#openshift.yml",
                    "./local-tools.yml",
                ],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        assert pkg.collections == [
            "myorg/team-collections#openshift.yml",
            "./local-tools.yml",
        ]

    def test_get_collection_entries(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": ["org/repo#tools.yml"],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        assert pkg.get_collection_entries() == ["org/repo#tools.yml"]

    def test_no_collections(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        pkg = APMPackage.from_apm_yml(yml)
        assert pkg.collections is None
        assert pkg.get_collection_entries() == []

    def test_empty_collections_list(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0", "collections": []},
        )
        pkg = APMPackage.from_apm_yml(yml)
        assert pkg.collections is None

    def test_invalid_collections_type(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0", "collections": "not-a-list"},
        )
        with pytest.raises(ValueError, match="expected a list"):
            APMPackage.from_apm_yml(yml)

    def test_collections_whitespace_stripped(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": ["  org/repo#tools.yml  ", " "],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        assert pkg.collections == ["org/repo#tools.yml"]


# ---------------------------------------------------------------
# LockedCollection
# ---------------------------------------------------------------


class TestLockedCollection:
    def test_to_dict_minimal(self):
        lc = LockedCollection(entry="./tools.yml", name="tools")
        d = lc.to_dict()
        assert d == {"entry": "./tools.yml", "name": "tools"}

    def test_to_dict_full(self):
        lc = LockedCollection(
            entry="org/repo#tools.yml@v1",
            name="tools",
            repo_url="org/repo",
            resolved_commit="abc123",
            resolved_ref="v1",
            packages=["org/dep-b", "org/dep-a"],
        )
        d = lc.to_dict()
        assert d["entry"] == "org/repo#tools.yml@v1"
        assert d["name"] == "tools"
        assert d["repo_url"] == "org/repo"
        assert d["resolved_commit"] == "abc123"
        assert d["resolved_ref"] == "v1"
        assert d["packages"] == ["org/dep-a", "org/dep-b"]  # sorted

    def test_roundtrip(self):
        original = LockedCollection(
            entry="org/repo#tools.yml",
            name="tools",
            repo_url="org/repo",
            resolved_commit="abc123",
            packages=["org/dep-a"],
        )
        restored = LockedCollection.from_dict(original.to_dict())
        assert restored.entry == original.entry
        assert restored.name == original.name
        assert restored.repo_url == original.repo_url
        assert restored.resolved_commit == original.resolved_commit
        assert restored.packages == original.packages


# ---------------------------------------------------------------
# LockFile collections serialization
# ---------------------------------------------------------------


class TestLockFileCollections:
    def test_to_yaml_includes_collections(self):
        lf = LockFile()
        lf.collections.append(
            LockedCollection(
                entry="./tools.yml",
                name="tools",
                packages=["owner/repo"],
            )
        )
        yaml_str = lf.to_yaml()
        data = yaml.safe_load(yaml_str)
        assert "collections" in data
        assert len(data["collections"]) == 1
        assert data["collections"][0]["entry"] == "./tools.yml"

    def test_from_yaml_reads_collections(self):
        yaml_str = yaml.dump(
            {
                "lockfile_version": "1",
                "generated_at": "2024-01-01T00:00:00",
                "dependencies": [],
                "collections": [
                    {
                        "entry": "org/repo#tools.yml",
                        "name": "tools",
                        "repo_url": "org/repo",
                        "resolved_commit": "abc123",
                        "packages": ["org/dep-a"],
                    }
                ],
            }
        )
        lf = LockFile.from_yaml(yaml_str)
        assert len(lf.collections) == 1
        assert lf.collections[0].entry == "org/repo#tools.yml"
        assert lf.collections[0].resolved_commit == "abc123"

    def test_empty_collections_not_serialized(self):
        lf = LockFile()
        yaml_str = lf.to_yaml()
        data = yaml.safe_load(yaml_str)
        assert "collections" not in data

    def test_semantic_equivalence_with_collections(self):
        lf1 = LockFile()
        lf1.collections.append(
            LockedCollection(entry="./a.yml", name="a", packages=["x/y"])
        )
        lf2 = LockFile()
        lf2.collections.append(
            LockedCollection(entry="./a.yml", name="a", packages=["x/y"])
        )
        assert lf1.is_semantically_equivalent(lf2)

    def test_semantic_nonequivalence_different_collections(self):
        lf1 = LockFile()
        lf1.collections.append(
            LockedCollection(entry="./a.yml", name="a")
        )
        lf2 = LockFile()
        lf2.collections.append(
            LockedCollection(entry="./b.yml", name="b")
        )
        assert not lf1.is_semantically_equivalent(lf2)

    def test_roundtrip_via_yaml(self):
        lf = LockFile()
        lf.collections.append(
            LockedCollection(
                entry="org/repo#tools.yml@v2",
                name="tools",
                repo_url="org/repo",
                resolved_commit="deadbeef",
                resolved_ref="v2",
                packages=["org/dep-a", "org/dep-b"],
            )
        )
        yaml_str = lf.to_yaml()
        restored = LockFile.from_yaml(yaml_str)
        assert len(restored.collections) == 1
        c = restored.collections[0]
        assert c.entry == "org/repo#tools.yml@v2"
        assert c.repo_url == "org/repo"
        assert c.resolved_commit == "deadbeef"
        assert c.resolved_ref == "v2"
        assert c.packages == ["org/dep-a", "org/dep-b"]


# ---------------------------------------------------------------
# expand_collection_mcp_deps
# ---------------------------------------------------------------


class TestExpandCollectionMcpDeps:
    def test_returns_mcp_deps(self, tmp_path):
        clear_apm_yml_cache()
        coll_path = _write_yaml(
            tmp_path / "mcp-tools.yml",
            {
                "name": "mcp-tools",
                "dependencies": {
                    "mcp": [
                        {"name": "io.github.test/server", "transport": "stdio"},
                    ],
                },
            },
        )
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": [f"./{coll_path.name}"],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        mcp_deps = expand_collection_mcp_deps(pkg)
        assert len(mcp_deps) == 1
        assert mcp_deps[0].name == "io.github.test/server"

    def test_skips_git_refs(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": ["org/repo#tools.yml"],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        mcp_deps = expand_collection_mcp_deps(pkg)
        assert mcp_deps == []

    def test_swallows_missing_file(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": ["./missing.yml"],
            },
        )
        pkg = APMPackage.from_apm_yml(yml)
        mcp_deps = expand_collection_mcp_deps(pkg)
        assert mcp_deps == []

    def test_no_collections(self, tmp_path):
        clear_apm_yml_cache()
        yml = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        pkg = APMPackage.from_apm_yml(yml)
        mcp_deps = expand_collection_mcp_deps(pkg)
        assert mcp_deps == []


# ---------------------------------------------------------------
# add_collections_to_manifest
# ---------------------------------------------------------------


class TestAddCollectionsToManifest:
    def test_adds_local_collection(self, tmp_path):
        clear_apm_yml_cache()
        coll_path = _write_yaml(
            tmp_path / "tools.yml",
            {"name": "tools", "dependencies": {"apm": ["owner/repo"]}},
        )
        manifest = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        add_collections_to_manifest(
            [f"./{coll_path.name}"], manifest, dry_run=False, logger=None, scope=None
        )
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        assert f"./{coll_path.name}" in data["collections"]

    def test_skips_duplicate(self, tmp_path):
        clear_apm_yml_cache()
        _write_yaml(
            tmp_path / "tools.yml",
            {"name": "tools"},
        )
        manifest = _write_yaml(
            tmp_path / "apm.yml",
            {
                "name": "test-project",
                "version": "1.0.0",
                "collections": ["./tools.yml"],
            },
        )
        add_collections_to_manifest(
            ["./tools.yml"], manifest, dry_run=False, logger=None, scope=None
        )
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        assert data["collections"].count("./tools.yml") == 1

    def test_dry_run_does_not_write(self, tmp_path):
        clear_apm_yml_cache()
        manifest = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        add_collections_to_manifest(
            ["org/repo#tools.yml"], manifest, dry_run=True, logger=None, scope=None
        )
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        assert "collections" not in data

    def test_invalid_local_collection_raises(self, tmp_path):
        clear_apm_yml_cache()
        manifest = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        with pytest.raises(FileNotFoundError):
            add_collections_to_manifest(
                ["./missing.yml"], manifest, dry_run=False, logger=None, scope=None
            )

    def test_adds_git_ref_without_validation(self, tmp_path):
        clear_apm_yml_cache()
        manifest = _write_yaml(
            tmp_path / "apm.yml",
            {"name": "test-project", "version": "1.0.0"},
        )
        add_collections_to_manifest(
            ["org/repo#tools.yml@v1"], manifest, dry_run=False, logger=None, scope=None
        )
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        assert "org/repo#tools.yml@v1" in data["collections"]
