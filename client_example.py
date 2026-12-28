import asyncio
import os
from eth_account import Account
from x402 import x402Client
from x402.http.clients import x402HttpxClient
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact.register import register_exact_evm_client

URL = "https://safespot-dex.karimalchatti.workers.dev/v1/spot/safe-pools"

async def main():
    private_key = os.environ.get("EVM_PRIVATE_KEY")
    if not private_key:
        raise RuntimeError("Set EVM_PRIVATE_KEY with Base Mainnet USDC to pay $0.005/call")

    account = Account.from_key(private_key)
    client = x402Client()
    register_exact_evm_client(client, EthAccountSigner(account))

    async with x402HttpxClient(client) as http:
        resp = await http.get(URL, timeout=30.0)
        resp.raise_for_status()
        data = resp.json()
        print(f"Updated at: {data['updated_at']} | Verified pools: {data['total_verified_pools']}")
        for pool in data["pools"][:5]:
            print(f"- [{pool['network']}] {pool['pool_name']} | Liq: ${pool['liquidity_usd']:,.0f} | Vol24h: ${pool['volume_24h_usd']:,.0f}")

if __name__ == "__main__":
    asyncio.run(main())
