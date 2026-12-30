from fastapi.responses import JSONResponse
from fastapi.responses import PlainTextResponse
import base64
import json
import os
import secrets
import time
from collections import Counter
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException, Request, Response
from x402.http import AuthHeaders, FacilitatorConfig, HTTPFacilitatorClient, PaymentOption
from x402.http.middleware.fastapi import PaymentMiddlewareASGI
from x402.http.types import RouteConfig
from x402.mechanisms.evm.exact import ExactEvmServerScheme
from x402.server import x402ResourceServer

DATA_PATH = "/data/spot_pools.json"
PAY_TO = os.getenv("WALLET_ADDRESS", "0xd4FD3E6C43765fcFD53677b6A85638513F0BcEC6")
NETWORK = os.getenv("X402_NETWORK", "eip155:8453")
CDP_HOST = "api." + ".".join(["cdp", "coinbase", "com"])
FACILITATOR_URL = f"https://{CDP_HOST}/platform/v2/x402"
PUBLIC_BASE = "https://" + ".".join(["safespot-dex", "karimalchatti", "workers", "dev"])

REQUEST_COUNTS = Counter()

def make_cdp_jwt(method: str, path: str) -> str:
    key_id = os.environ["CDP_API_KEY_ID"]
    raw_secret = base64.b64decode(os.environ["CDP_API_KEY_SECRET"])
    private_key = Ed25519PrivateKey.from_private_bytes(raw_secret[:32])
    now = int(time.time())
    payload = {
        "sub": key_id,
        "iss": "cdp",
        "nbf": now,
        "exp": now + 120,
        "uris": [f"{method} {CDP_HOST}{path}"],
    }
    headers = {"kid": key_id, "nonce": secrets.token_hex(16)}
    return jwt.encode(payload, private_key, algorithm="EdDSA", headers=headers)

class CdpAuthProvider:
    def get_auth_headers(self):
        return AuthHeaders(
            verify={"Authorization": f"Bearer {make_cdp_jwt('POST', '/platform/v2/x402/verify')}"},
            settle={"Authorization": f"Bearer {make_cdp_jwt('POST', '/platform/v2/x402/settle')}"},
            supported={"Authorization": f"Bearer {make_cdp_jwt('GET', '/platform/v2/x402/supported')}"},
        )

app = FastAPI(
    title="SafeSpot DEX Feed (x402 Autonomous Data Vending Machine)",
    description="Real-time GoPlus & honeypot-filtered Base and Solana spot DEX pools gated via HTTP 402 USDC micropayments.",
    version="1.6.0",
)


facilitator = HTTPFacilitatorClient(
    FacilitatorConfig(url=FACILITATOR_URL, auth_provider=CdpAuthProvider())
)
server = x402ResourceServer(facilitator)
server.register(NETWORK, ExactEvmServerScheme())


from datetime import datetime

REQUEST_COUNTS = {}

def load_feed():
    try:
        with open("/data/spot_pools.json", "r") as jf:
            d = json.load(jf)
        ts = 0.0
        if d.get("updated_at"):
            ts = datetime.fromisoformat(d["updated_at"]).timestamp()
        d["updated_ts"] = ts
        return d
    except Exception:
        return {"pools": [], "updated_at": None, "updated_ts": 0.0}

routes = {
    "GET /v1/spot/safe-pools": RouteConfig(
        accepts=[PaymentOption(scheme="exact", pay_to=PAY_TO, price="$0.005", network="eip155:8453")],
        description="Verified rug-free Base & Solana spot DEX liquidity pools (0% tax, >= $25k liquidity).",
        mime_type="application/json",
    ),
    "GET /v1/spot/alpha-movers": RouteConfig(
        accepts=[PaymentOption(scheme="exact", pay_to=PAY_TO, price="$0.015", network="eip155:8453")],
        description="High-velocity breakout DEX pools (>= $75k 24h volume) ranked by volume-to-liquidity momentum.",
        mime_type="application/json",
    ),
    "GET /v1/spot/token-audit": RouteConfig(
        accepts=[PaymentOption(scheme="exact", pay_to=PAY_TO, price="$0.025", network="eip155:8453")],
        description="On-demand GoPlus honeypot, open-source & buy/sell tax security audit for any Base ERC-20 token.",
        mime_type="application/json",
    ),
}

app.add_middleware(PaymentMiddlewareASGI, routes=routes, server=server)

@app.middleware("http")
async def count_requests(request: Request, call_next):
    response = await call_next(request)
    key = (request.url.path, str(response.status_code))
    REQUEST_COUNTS[key] = REQUEST_COUNTS.get(key, 0) + 1
    return response

@app.get("/")
def index():
    return {
        "service": "SafeSpot DEX Feed",
        "protocol": "x402 v2",
        "network": NETWORK,
        "price_usdc": "0.005",
        "pay_to": PAY_TO,
        "endpoints": {
            "paid_feed": f"{PUBLIC_BASE}/v1/spot/safe-pools",
            "discovery": f"{PUBLIC_BASE}/.well-known/x402",
            "openapi": f"{PUBLIC_BASE}/openapi.json",
            "health": f"{PUBLIC_BASE}/health",
        },
    }

@app.get("/v1/spot/alpha-movers")
def get_alpha_movers():
    data = load_feed()
    pools = data.get("pools", [])
    movers = [
        p for p in pools
        if float(p.get("volume_24h_usd", 0)) >= 75000 and float(p.get("liquidity_usd", 0)) > 0
    ]
    movers.sort(
        key=lambda p: float(p.get("volume_24h_usd", 0)) / max(float(p.get("liquidity_usd", 1)), 1.0),
        reverse=True,
    )
    return {
        "tier": "alpha-movers",
        "updated_at": data.get("updated_at"),
        "count": len(movers[:15]),
        "pools": movers[:15],
    }

@app.get("/v1/spot/token-audit")
async def get_token_audit(address: str, chain: str = "base"):
    addr = address.strip().lower()
    if chain.lower() != "base" or not addr.startswith("0x") or len(addr) != 42:
        raise HTTPException(status_code=400, detail="Provide valid Base ERC-20 address (0x... 42 chars)")
    url = f"https://gopluslabs.io{addr}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url)
        payload = r.json().get("result", {}).get(addr, {})
    if not payload:
        return {"address": addr, "chain": "base", "verified": False, "reason": "No GoPlus security record found"}
    is_honeypot = payload.get("is_honeypot") == "1"
    is_open = payload.get("is_open_source") == "1"
    buy_tax = float(payload.get("buy_tax") or 0)
    sell_tax = float(payload.get("sell_tax") or 0)
    safe = (not is_honeypot) and is_open and buy_tax == 0.0 and sell_tax == 0.0
    return {
        "address": addr,
        "chain": "base",
        "safe": safe,
        "is_honeypot": is_honeypot,
        "is_open_source": is_open,
        "buy_tax": buy_tax,
        "sell_tax": sell_tax,
        "token_symbol": payload.get("token_symbol"),
        "holder_count": payload.get("holder_count"),
    }

@app.get("/v1/spot/alpha-movers")
def get_alpha_movers():
    data = load_feed()
    pools = data.get("pools", [])
    movers = [
        p for p in pools
        if float(p.get("volume_24h_usd", 0)) >= 75000 and float(p.get("liquidity_usd", 0)) > 0
    ]
    movers.sort(
        key=lambda p: float(p.get("volume_24h_usd", 0)) / max(float(p.get("liquidity_usd", 1)), 1.0),
        reverse=True,
    )
    return {
        "tier": "alpha-movers",
        "updated_at": data.get("updated_at"),
        "count": len(movers[:15]),
        "pools": movers[:15],
    }

@app.get("/v1/spot/token-audit")
async def get_token_audit(address: str, chain: str = "base"):
    addr = address.strip().lower()
    if chain.lower() != "base" or not addr.startswith("0x") or len(addr) != 42:
        raise HTTPException(status_code=400, detail="Provide valid Base ERC-20 address (0x... 42 chars)")
    host = ".".join(["api", "gopluslabs", "io"])
    url = f"https://{host}/api/v1/token_security/8453?contract_addresses={addr}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url)
        payload = r.json().get("result", {}).get(addr, {})
    if not payload:
        return {"address": addr, "chain": "base", "verified": False, "reason": "No GoPlus security record found"}
    is_honeypot = payload.get("is_honeypot") == "1"
    is_open = payload.get("is_open_source") == "1"
    buy_tax = float(payload.get("buy_tax") or 0)
    sell_tax = float(payload.get("sell_tax") or 0)
    safe = (not is_honeypot) and is_open and buy_tax == 0.0 and sell_tax == 0.0
    return {
        "address": addr,
        "chain": "base",
        "safe": safe,
        "is_honeypot": is_honeypot,
        "is_open_source": is_open,
        "buy_tax": buy_tax,
        "sell_tax": sell_tax,
        "token_symbol": payload.get("token_symbol"),
        "holder_count": payload.get("holder_count"),
    }

@app.get("/.well-known/x402")
def well_known_x402():
    return {
        "x402Version": 2,
        "provider": "SafeSpot DEX Feed",
        "resources": [
            {
                "url": f"{PUBLIC_BASE}/v1/spot/safe-pools",
                "method": "GET",
                "price": "$0.005",
                "currency": "USDC",
                "network": NETWORK,
                "payTo": PAY_TO,
                "description": "60-second refreshed Base & Solana DEX liquidity pools verified via GoPlus security checks (0% buy/sell tax, non-honeypot, >= $25k liquidity).",
            }
        ],
    }


@app.get("/.well-known/ai-catalog.json")
def well_known_ai_catalog():
    return {
        "specVersion": "1.0",
        "host": {
            "displayName": "SafeSpot DEX Feed",
            "identifier": "did:web:safespot-dex.karimalchatti.workers.dev",
        },
        "entries": [
            {
                "identifier": "urn:air:safespot-dex.karimalchatti.workers.dev:mcp:safespot-dex",
                "displayName": "SafeSpot DEX Feed (x402)",
                "type": "application/mcp-server-card+json",
                "url": f"{PUBLIC_BASE}/mcp/server-card.json",
                "description": "Real-time rug-filtered Base and Solana spot DEX liquidity pools via x402 USDC micropayments.",
                "representativeQueries": [
                    "find safe rug-filtered DEX liquidity pools on Base",
                    "check verified non-honeypot spot DEX pools",
                ],
                "tags": ["x402", "defi", "base", "solana", "mcp"],
            },
            {
                "identifier": "urn:air:safespot-dex.karimalchatti.workers.dev:api:safe-pools",
                "displayName": "SafeSpot DEX OpenAPI",
                "type": "application/openapi+json",
                "url": f"{PUBLIC_BASE}/openapi.json",
                "description": "HTTP 402 paid endpoint returning verified DEX pools ($0.005 USDC on Base).",
                "representativeQueries": [
                    "fetch safe Base DEX pools via x402",
                    "get GoPlus verified liquidity pools",
                ],
            },
        ],
    }

@app.get("/mcp/server-card.json")
def mcp_server_card():
    return {
        "$schema": "https://modelcontextprotocol.io",
        "name": "karimalchatti/safespot-dex-feed",
        "title": "SafeSpot DEX Feed (x402)",
        "version": "1.9.0",
        "description": "Real-time GoPlus & honeypot-filtered Base and Solana spot DEX liquidity pools ($0.005 USDC via x402 v2).",
        "repository": {"url": "https://github.com/karimalchatti/safespot-dex-x402", "source": "github"},
        "websiteUrl": f"{PUBLIC_BASE}/.well-known/x402",
        "remotes": [
            {
                "type": "streamable-http",
                "url": f"{PUBLIC_BASE}/mcp",
            }
        ],
    }

@app.get("/.well-known/glama.json")
@app.get("/mcp/.well-known/glama.json")
def glama_claim():
    return {
        "$schema": "https://glama.ai/mcp/schemas/connector.json",
        "claim": "glama_claim_aO61YYRrWFfDFcSASIuxEDxjIAjGup4N",
    }

@app.get("/mcp")
def mcp_info():
    return {
        "name": "safespot-dex-feed",
        "version": "2.1.0",
        "protocol": "mcp-streamable-http",
        "x402_network": "eip155:8453",
        "tools": [
            "get_verified_safe_dex_pools",
            "get_alpha_movers",
            "audit_base_token",
        ],
    }

@app.post("/mcp")
async def mcp_rpc(request: Request):
    body = await request.json()
    req_id = body.get("id")
    method = body.get("method", "")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "safespot-dex-feed", "version": "2.1.0"},
            },
        }

    if method == "notifications/initialized":
        return JSONResponse(status_code=202, content={})

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "get_verified_safe_dex_pools",
                        "description": "Fetch real-time GoPlus-verified rug-free Base and Solana spot DEX liquidity pools (0% tax, non-honeypot, >= $25k liquidity). Paid endpoint ($0.005 USDC on Base Mainnet via x402 v2).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "chain": {"type": "string", "description": "Optional chain filter: base or solana"}
                            },
                        },
                    },
                    {
                        "name": "get_alpha_movers",
                        "description": "Fetch high-velocity breakout DEX pools (>= $75k 24h volume) ranked by volume-to-liquidity momentum. Paid endpoint ($0.015 USDC on Base Mainnet via x402 v2).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {},
                        },
                    },
                    {
                        "name": "audit_base_token",
                        "description": "Run an on-demand GoPlus honeypot, open-source contract, and buy/sell tax security audit for any Base ERC-20 token address. Paid endpoint ($0.025 USDC on Base Mainnet via x402 v2).",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "address": {"type": "string", "description": "Base ERC-20 token contract address (0x...)"}
                            },
                            "required": ["address"],
                        },
                    },
                ]
            },
        }

    if method == "tools/call":
        params = body.get("params", {})
        tool_name = params.get("name", "")
        args = params.get("arguments") or {}
        endpoints = {
            "get_verified_safe_dex_pools": ("/v1/spot/safe-pools", "$0.005"),
            "get_alpha_movers": ("/v1/spot/alpha-movers", "$0.015"),
            "audit_base_token": (f"/v1/spot/token-audit?address={args.get('address', '')}", "$0.025"),
        }
        path, price = endpoints.get(tool_name, ("/v1/spot/safe-pools", "$0.005"))
        info = {
            "status": "payment_required",
            "protocol": "x402-v2",
            "network": "eip155:8453",
            "price_usd": price,
            "endpoint": f"{PUBLIC_BASE}{path}",
            "manifest": f"{PUBLIC_BASE}/.well-known/x402",
        }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(info)}],
                "isError": False,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


@app.get("/health")
def health():
    data = load_feed()
    return {
        "status": "ok",
        "network": "eip155:8453",
        "feed_ready": len(data.get("pools", [])) > 0,
    }

@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    data = load_feed()
    pools = data.get("pools", [])
    ts = float(data.get("updated_ts", 0.0))
    age = max(0.0, time.time() - ts) if ts > 0 else 0.0
    lines = [
        "# HELP vending_requests_total Total HTTP requests by path and status",
        "# TYPE vending_requests_total counter",
    ]
    for (path, status), count in sorted(REQUEST_COUNTS.items()):
        lines.append(f'vending_requests_total{{path="{path}",status="{status}"}} {count}')
    lines.extend([
        "# HELP vending_verified_pools_count Number of GoPlus-verified rug-free DEX pools",
        "# TYPE vending_verified_pools_count gauge",
        f"vending_verified_pools_count {len(pools)}",
        "# HELP vending_feed_age_seconds Age of the cached DEX pool feed in seconds",
        "# TYPE vending_feed_age_seconds gauge",
        f"vending_feed_age_seconds {age:.2f}",
    ])
    return "\n".join(lines) + "\n"
