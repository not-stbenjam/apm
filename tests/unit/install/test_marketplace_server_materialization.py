"""Test marketplace server config materialization.

When a marketplace plugin defines mcpServers or lspServers inline in
marketplace.json (rather than in the plugin directory itself), those
configs need to be materialized to the plugin directory after download
so the plugin parser can discover them.
"""
import json
from unittest.mock import MagicMock

import pytest


class TestMarketplaceServerMaterialization:
    """Test _materialize_marketplace_servers function."""

    def test_materialize_mcp_servers(self, tmp_path):
        """MCP servers from marketplace.json are written to .mcp.json."""
        from apm_cli.install.template import _materialize_marketplace_servers

        # Create install_path
        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        # Create mock source and materialization
        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "discovered_via": "test-marketplace",
                "marketplace_plugin_name": "test-plugin",
                "mcp_servers": {
                    "my-server": {"command": "my-cmd", "args": ["--test"]}
                },
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        # Call the function
        _materialize_marketplace_servers(source, materialization)

        # Verify .mcp.json was written
        mcp_path = install_path / ".mcp.json"
        assert mcp_path.exists()
        content = json.loads(mcp_path.read_text())
        assert content == {
            "mcpServers": {
                "my-server": {"command": "my-cmd", "args": ["--test"]}
            }
        }

    def test_materialize_lsp_servers(self, tmp_path):
        """LSP servers from marketplace.json are written to .lsp.json."""
        from apm_cli.install.template import _materialize_marketplace_servers

        # Create install_path
        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        # Create mock source and materialization
        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "discovered_via": "test-marketplace",
                "marketplace_plugin_name": "test-plugin",
                "lsp_servers": {
                    "gopls": {
                        "command": "gopls",
                        "extensionToLanguage": {".go": "go"}
                    }
                },
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        # Call the function
        _materialize_marketplace_servers(source, materialization)

        # Verify .lsp.json was written
        lsp_path = install_path / ".lsp.json"
        assert lsp_path.exists()
        content = json.loads(lsp_path.read_text())
        assert content == {
            "gopls": {
                "command": "gopls",
                "extensionToLanguage": {".go": "go"}
            }
        }

    def test_materialize_both_servers(self, tmp_path):
        """Both MCP and LSP servers are materialized."""
        from apm_cli.install.template import _materialize_marketplace_servers

        # Create install_path
        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        # Create mock source and materialization
        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "discovered_via": "test-marketplace",
                "marketplace_plugin_name": "test-plugin",
                "mcp_servers": {"mcp-srv": {"command": "mcp-cmd"}},
                "lsp_servers": {"lsp-srv": {"command": "lsp-cmd", "extensionToLanguage": {".x": "x"}}},
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        # Call the function
        _materialize_marketplace_servers(source, materialization)

        # Verify both files were written
        assert (install_path / ".mcp.json").exists()
        assert (install_path / ".lsp.json").exists()

    def test_no_marketplace_provenance(self, tmp_path):
        """No files written when there's no marketplace provenance."""
        from apm_cli.install.template import _materialize_marketplace_servers

        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        source = MagicMock()
        source.ctx.marketplace_provenance = None
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        _materialize_marketplace_servers(source, materialization)

        assert not (install_path / ".mcp.json").exists()
        assert not (install_path / ".lsp.json").exists()

    def test_no_server_configs(self, tmp_path):
        """No files written when provenance has no server configs."""
        from apm_cli.install.template import _materialize_marketplace_servers

        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "discovered_via": "test-marketplace",
                "marketplace_plugin_name": "test-plugin",
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        _materialize_marketplace_servers(source, materialization)

        assert not (install_path / ".mcp.json").exists()
        assert not (install_path / ".lsp.json").exists()

    def test_does_not_overwrite_existing(self, tmp_path):
        """Existing .mcp.json and .lsp.json are not overwritten."""
        from apm_cli.install.template import _materialize_marketplace_servers

        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        # Pre-create files with different content
        (install_path / ".mcp.json").write_text('{"existing": true}')
        (install_path / ".lsp.json").write_text('{"existing": true}')

        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "discovered_via": "test-marketplace",
                "marketplace_plugin_name": "test-plugin",
                "mcp_servers": {"new": {"command": "new"}},
                "lsp_servers": {"new": {"command": "new", "extensionToLanguage": {}}},
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        _materialize_marketplace_servers(source, materialization)

        # Verify original content preserved
        assert json.loads((install_path / ".mcp.json").read_text()) == {"existing": True}
        assert json.loads((install_path / ".lsp.json").read_text()) == {"existing": True}

    def test_missing_provenance_entry(self, tmp_path):
        """No files written when dep identity is not in provenance."""
        from apm_cli.install.template import _materialize_marketplace_servers

        install_path = tmp_path / "test-plugin"
        install_path.mkdir()

        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "other/repo": {  # Different identity
                "mcp_servers": {"srv": {"command": "cmd"}},
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        _materialize_marketplace_servers(source, materialization)

        assert not (install_path / ".mcp.json").exists()
        assert not (install_path / ".lsp.json").exists()

    def test_install_path_does_not_exist(self, tmp_path):
        """No error when install_path doesn't exist."""
        from apm_cli.install.template import _materialize_marketplace_servers

        install_path = tmp_path / "nonexistent"

        source = MagicMock()
        source.dep_ref.get_identity.return_value = "owner/repo"
        source.ctx.marketplace_provenance = {
            "owner/repo": {
                "mcp_servers": {"srv": {"command": "cmd"}},
            }
        }
        source.ctx.logger = None

        materialization = MagicMock()
        materialization.install_path = install_path

        # Should not raise
        _materialize_marketplace_servers(source, materialization)
