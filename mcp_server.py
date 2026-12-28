"""
Lightweight MCP (Model Context Protocol) tool wrapper for SafeSpot DEX Feed.
Allows Claude Desktop, Cursor, and MCP-compatible AI agents to purchase rug-filtered DEX data via x402.
"""
import json
import os
from eth_account import Account
from mcp.server.fastmcp import FastMCP
from x402 import x402Client
from x402.http.clients import x402HttpxClient
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact.register import register_exact_evm_client

mcp = FastMCP("safespot-dex-feed")
FEED_URL = "https://safespot-dex.karimalchatti.workers.dev/v1/spot/safe-pools"

@mcp.tool()
async def get_verified_safe_dex_pools() -> str:
    """Fetch real-time GoPlus & honeypot-filtered Base and Solana spot DEX pools ($0.005 USDC via x402)."""
    pk = os.environ["EVM_PRIVATE_KEY"]
    account = Account.from_key(pk)
    client = x402Client()
    register_exact_evm_client(client, EthAccountSigner(account))

    async with x402HttpxClient(client) as http:
        resp = await http.get(FEED_URL, timeout=30.0)
        resp.raise_for_status()
        return json.dumps(resp.json(), indent=2)

if __name__ == "__main__":
    mcp.run()
