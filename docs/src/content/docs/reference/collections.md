---
title: "Collections"
description: "Curated external dependency lists — install sets of packages from shared .yml files, tracked in apm.yml."
sidebar:
  order: 8
---

<dl>
<dt>Status</dt><dd>Implemented (v1 — local collections)</dd>
<dt>Date</dt><dd>2026-05-20</dd>
<dt>Repository</dt><dd>https://github.com/microsoft/apm</dd>
</dl>

## Summary

Collections let you reference external `.yml` files that define sets of APM
and MCP dependencies to install together. A team lead can maintain an
`openshift-developer.yml` collection in a shared repo; individual developers
install it with one command and stay in sync as the collection evolves.

Collection references are tracked in `apm.yml` so their content is fully
managed — installed, updated, and cleaned up on removal — but individual
packages from a collection do not appear as standalone entries in the
`dependencies:` section.

---

## Motivation

Today, sharing a curated set of agent packages across projects requires
manually copying dependency entries between `apm.yml` files. There is no
mechanism to say "install everything from this list" and keep that
relationship tracked. Collections solve this by introducing a layer of
indirection: a `.yml` file listing packages, referenced by path or git URL.

### Use cases

- **Team toolkits**: A platform team publishes `platform-tools.yml` in a
  shared repo. Every project that references it gets the same set of skills,
  instructions, and MCP servers.
- **Role-based setups**: `openshift-developer.yml`,
  `security-reviewer.yml` — install globally with `--global` to get
  role-specific agent context on your workstation.
- **Starter kits**: A collection file in a template repo bootstraps new
  projects with the right dependencies.

---

## Collection File Format

A collection file is a simplified `apm.yml` with only dependency metadata.
The `name` field is required for identification; `description` is optional.
No `version`, `targets`, or `scripts` fields are needed.

```yaml
# openshift-developer.yml
name: openshift-developer
description: Agent packages for OpenShift development

dependencies:
  apm:
    - redhat/openshift-skills
    - redhat/kubernetes-prompts
    - redhat/oc-cli-instructions
  mcp:
    - name: openshift-mcp
      transport: stdio
```

The `dependencies` block uses the exact same format as `apm.yml` — both
string shorthand (`owner/repo`) and structured dict forms are supported.

---

## Referencing Collections in apm.yml

Add a top-level `collections:` key listing collection sources:

```yaml
name: my-project
version: 1.0.0

dependencies:
  apm:
    - owner/direct-dep
  mcp: []

collections:
  - myorg/team-collections#openshift-developer.yml       # git reference
  - myorg/team-collections#security-tools.yml@v2.0       # pinned to tag
  - ~/local-overrides.yml                                 # local file path
```

### Source types

| Format | Example | Description |
|--------|---------|-------------|
| Git reference | `owner/repo#path/to/file.yml` | Fetched from git, SHA-pinned in lockfile |
| Git reference with ref | `owner/repo#path/to/file.yml@v2.0` | Pinned to a specific branch or tag |
| Local absolute path | `/team/shared/tools.yml` | Resolved as-is |
| Local relative path | `./collections/dev.yml` | Relative to the directory containing `apm.yml` |
| Home-relative path | `~/my-collection.yml` | Tilde expanded |

Git-based collections are recommended for team use — they are shareable,
versionable, and their resolved commit SHA is recorded in `apm.lock.yaml`
for reproducible installs.

---

## CLI Usage

### Installing a collection

```bash
# Add a git-based collection to the project
apm install --collection myorg/team-collections#openshift-developer.yml

# Add a local collection
apm install --collection ~/openshift-developer.yml

# Install globally (adds to ~/.apm/apm.yml)
apm install --collection ~/dev-tools.yml --global

# Multiple collections in one command
apm install --collection myorg/repo#frontend.yml --collection myorg/repo#backend.yml

# Combine with regular package installs
apm install owner/some-package --collection myorg/repo#tools.yml
```

The `--collection` flag:
1. Validates the collection file (parses it, checks `name` is present)
2. Adds the reference to `apm.yml`'s `collections:` section (if not already
   present)
3. Installs all packages from the collection through the standard pipeline

### Removing a collection

Remove the entry from `apm.yml`'s `collections:` list and re-run
`apm install`. Orphan detection will clean up packages that were only
contributed by the removed collection.

```bash
# Edit apm.yml to remove the collection entry, then:
apm install
```

### Updating collections

```bash
# Re-resolve git-based collections to latest refs
apm update
```

Git-based collections re-resolve to the latest commit on their ref (branch
or tag) when `apm update` runs, just like regular dependencies.

---

## How It Works

### Install pipeline integration

Collection dependencies are expanded into the standard install pipeline
alongside direct dependencies. They go through the same phases:

1. **Resolve** — transitive dependency resolution
2. **Policy gate** — governance enforcement
3. **Download** — fetch from git hosts
4. **Lockfile** — record resolved SHAs and deployed files
5. **Integrate** — deploy to target directories
6. **Cleanup** — remove orphaned files

There is no separate code path for collection-sourced packages.

### Deduplication

When a package appears in both a direct dependency and a collection, the
direct dependency takes precedence. The collection's copy is silently
skipped. This lets you override a collection's version pin for a specific
package without removing the collection.

### Orphan cleanup

When a collection reference is removed from `apm.yml`, its packages drop
out of the intended dependency set. On the next `apm install`, the standard
orphan detection removes their deployed files — the same mechanism that
cleans up individually removed dependencies.

### Lockfile tracking

Git-based collections record their resolved commit SHA in `apm.lock.yaml`
under a `collections:` section:

```yaml
# apm.lock.yaml (excerpt)
collections:
  - entry: myorg/team-collections#openshift-developer.yml
    repo_url: myorg/team-collections
    resolved_commit: abc123def456...
    resolved_ref: main
    name: openshift-developer
    packages:
      - redhat/openshift-skills
      - redhat/kubernetes-prompts
```

This enables:
- **`apm install --frozen`** — verifies collection SHAs match the lockfile
- **`apm update`** — re-resolves to latest refs
- **Reproducible installs** — pinned to exact commits

---

## Interaction with Other Features

| Feature | Behavior |
|---------|----------|
| `--global` | Collection ref added to `~/.apm/apm.yml`; packages deployed to user scope |
| `--frozen` | Validates collection deps and git SHAs against lockfile |
| `--dry-run` | Shows collection-sourced packages in the preview |
| `apm update` | Re-resolves git-based collection refs to latest |
| `apm audit` | Audits collection-sourced packages like any other |
| Policy (`apm-policy.yml`) | Collection packages are subject to policy enforcement |
| MCP servers | Collection MCP deps go through the same install and policy paths |

---

## Naming: Why "Collections" and Not "Bundles"

The term "bundle" already has three established meanings in APM:

1. **Bundle artifact** — a distributable package created by `apm pack`
2. **SKILL_BUNDLE** — a package type for repos with nested `skills/<name>/SKILL.md`
3. **Local bundle** — the `apm install ./path` mechanism for deploying pack artifacts

"Collections" avoids this overloading. A collection is a curated list of
dependencies — conceptually different from a deployable artifact.

---

## Limitations (v1)

- **No `apm uninstall --collection`** — remove from `apm.yml` manually and
  re-run `apm install`
- **No transitive collections** — a collection file cannot reference other
  collections
- **No URL-based collections** — only local paths and git references
- **No content hashing for local files** — changes to a local collection
  file are picked up on the next `apm install`, but there is no lockfile
  entry to pin local file content
