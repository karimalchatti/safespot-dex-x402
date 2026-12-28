# SafeSpot DEX Feed (`x402` Autonomous Data Vending Machine)

A self-hosted, zero-trust **HTTP 402 (`x402` v2)** data vending machine running on **Kubernetes (`k3s`)** that serves real-time, rug-filtered **Base & Solana spot DEX liquidity pools** to autonomous AI agents and trading bots for **`$0.005` USDC per request** on **Base Mainnet (`eip155:8453`)**.

## Live Production Endpoints
* **Service Manifest (`/.well-known/x402`):** `https://safespot-dex.karimalchatti.workers.dev/.well-known/x402`
* **Paid Data Feed (`GET` — `$0.005` USDC):** `https://safespot-dex.karimalchatti.workers.dev/v1/spot/safe-pools`
* **Health Check:** `https://safespot-dex.karimalchatti.workers.dev/health`
* **OpenAPI Spec:** `https://safespot-dex.karimalchatti.workers.dev/openapi.json`

## Architecture & DevOps Stack
* **Compute & Orchestration:** Single-node `k3s` cluster (`v1.37.2+k3s1`) running a dual-container pod (`worker` + `api`) with shared `emptyDir` volume and Helm packaging.
* **Data Pipeline (`worker`):** Polls GeckoTerminal Base & Solana pools every 60 seconds, filters for `>= $25,000` liquidity and `>= $10,000` 24h volume, and verifies ERC-20 contracts via **GoPlus Security API** (`is_honeypot == "0"`, `is_open_source == "1"`, `0%` buy/sell tax).
* **Payment Gate (`api`):** Async **FastAPI** + official **`x402` v2** middleware (`eip155:8453` Base Mainnet USDC `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`) settled via **Coinbase Developer Platform (CDP)** with Ed25519 JWT authentication.
* **Zero-Trust Edge Routing:** Self-healing `systemd` `cloudflared` QUIC tunnel that syncs its active endpoint to **Cloudflare Workers KV** behind `safespot-dex.karimalchatti.workers.dev` (zero open router ports).
* **Security & Observability:** Kubernetes `NetworkPolicy` blocking RFC1918 LAN egress (`192.168.0.0/16`) and Prometheus `/metrics` telemetry.

## Quickstart: Query with Python (`x402` v2 Client)
```bash
pip install "x402[httpx,evm]" eth-account
```

```python
import asyncio
import os
from eth_account import Account
from x402 import x402Client
from x402.http.clients import x402HttpxClient
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact.register import register_exact_evm_client

account = Account.from_key(os.environ["EVM_PRIVATE_KEY"])
client = x402Client()
register_exact_evm_client(client, EthAccountSigner(account))

async def fetch_safe_pools():
    async with x402HttpxClient(client) as http:
        resp = await http.get("https://safespot-dex.karimalchatti.workers.dev/v1/spot/safe-pools")
        print(resp.status_code, resp.json())

asyncio.run(fetch_safe_pools())
```

## Multi-Tier Paid Endpoints (Base Mainnet USDC)
- `GET /v1/spot/safe-pools` ($0.005 USDC): Rug-filtered Base & Solana liquidity pools.
- `GET /v1/spot/alpha-movers` ($0.015 USDC): High-velocity breakout pools ranked by volume/liquidity.
- `GET /v1/spot/token-audit?address=0x...` ($0.025 USDC): On-demand Base ERC-20 GoPlus security audit.
