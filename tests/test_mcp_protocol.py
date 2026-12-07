"""Test MCP 2.3 modern and legacy negotiation through the plugin entry point."""
import asyncio
import json
from pathlib import Path
import sys
import unittest

from mcp import Client, StdioServerParameters


ROOT = Path(__file__).resolve().parent.parent


class MCPProtocolTests(unittest.TestCase):
    def test_stdio_protocols_discover_same_tools_and_reject_invalid_write(self):
        asyncio.run(self.check_wire_contract())

    async def check_wire_contract(self):
        # Point at the real stdio script, but use the interpreter running tests
        # so tests do not mutate the working copy's runtime or need a network.
        params = StdioServerParameters(
            command=sys.executable, args=["-B", str(ROOT / "finn_torget_mcp.py")], cwd=str(ROOT)
        )
        catalogs = []
        for mode, version in (("auto", "2026-07-28"), ("legacy", "2025-11-25")):
            with self.subTest(mode=mode):
                async with Client(params, mode=mode, read_timeout_seconds=8) as client:
                    self.assertEqual(client.protocol_version, version)
                    tools = (await client.list_tools()).tools
                    self.assertEqual(len(tools), 26)
                    self.assertTrue(all(t.input_schema and t.output_schema for t in tools))
                    catalogs.append([t.model_dump(by_alias=True, exclude_none=True) for t in tools])
                    invalid = await client.call_tool("update_listing", {"listing_id": "123", "price": True})
                    self.assertTrue(invalid.is_error)
                    self.assertIn("price", invalid.content[0].text)
                    # Valid JSON input, intentionally inverted range: tests
                    # domain errors survive the SDK change without a FINN call.
                    invalid_range = await client.call_tool(
                        "search_listings", {"query": "test", "price_from": 20, "price_to": 10}
                    )
                    self.assertTrue(invalid_range.is_error)
                    self.assertIn("price_from", invalid_range.content[0].text)
        self.assertEqual(len(catalogs), 2)
        self.assertEqual(json.dumps(catalogs[0], sort_keys=True), json.dumps(catalogs[1], sort_keys=True))
