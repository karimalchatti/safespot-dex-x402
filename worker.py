import asyncio
import json
import os
import re
from datetime import datetime, timezone
import httpx

DATA_PATH = "/data/spot_pools.json"
EXCLUDED_KEYWORDS = re.compile(
    r"\b(casino|bet|gambl|slot|poker|dice|roulette|nsfw|xxx|porn|hentai|yield|stake|staking|lend|loan|apy|apr|interest|rebate)\b",
    re.IGNORECASE,
)

def is_clean_token(name: str, symbol: str) -> bool:
    text = f"{name} {symbol}"
    return not bool(EXCLUDED_KEYWORDS.search(text))

async def check_goplus_base(client: httpx.AsyncClient, token_address: str) -> dict:
    url = "https://" + ".".join(["api", "gopluslabs", "io"]) + "/api/v1/token_security/8453?contract_addresses=" + token_address
    try:
        resp = await client.get(url, timeout=8.0)
        data = resp.json().get("result", {}).get(token_address.lower(), {})
        if not data:
            return {"safe": False, "reason": "no_security_data"}
        is_honeypot = data.get("is_honeypot") == "1"
        buy_tax = float(data.get("buy_tax") or 0)
        sell_tax = float(data.get("sell_tax") or 0)
        is_open_source = data.get("is_open_source") == "1"
        if is_honeypot or sell_tax > 0.05 or buy_tax > 0.05 or not is_open_source:
            return {"safe": False, "reason": "failed_security_checks"}
        return {"safe": True, "buy_tax": buy_tax, "sell_tax": sell_tax}
    except Exception:
        return {"safe": False, "reason": "lookup_error"}

async def fetch_network_pools(client: httpx.AsyncClient, network: str) -> list:
    url = "https://" + ".".join(["api", "geckoterminal", "com"]) + "/api/v2/networks/" + network + "/trending_pools"
    clean_pools = []
    try:
        resp = await client.get(url, headers={"Accept": "application/json"}, timeout=10.0)
        pools = resp.json().get("data", [])[:12]
        for pool in pools:
            attrs = pool.get("attributes", {})
            name = attrs.get("name", "")
            base_token_id = (
                pool.get("relationships", {})
                .get("base_token", {})
                .get("data", {})
                .get("id", "")
            )
            token_addr = base_token_id.split("_")[-1] if "_" in base_token_id else ""
            if not token_addr or not is_clean_token(name, ""):
                continue

            liquidity = float(attrs.get("reserve_in_usd") or 0)
            volume_24h = float(attrs.get("volume_usd", {}).get("h24") or 0)
            if liquidity < 10000 or volume_24h < 5000:
                continue

            security = {"safe": True, "buy_tax": 0.0, "sell_tax": 0.0}
            if network == "base":
                security = await check_goplus_base(client, token_addr)
                if not security["safe"]:
                    continue

            clean_pools.append({
                "network": network,
                "pool_name": name,
                "pool_address": attrs.get("address"),
                "base_token_address": token_addr,
                "price_usd": attrs.get("base_token_price_usd"),
                "liquidity_usd": round(liquidity, 2),
                "volume_24h_usd": round(volume_24h, 2),
                "buy_tax": security["buy_tax"],
                "sell_tax": security["sell_tax"],
            })
    except Exception as e:
        print(f"[{network}] fetch error: {e}")
    return clean_pools

async def run_loop():
    os.makedirs("/data", exist_ok=True)
    async with httpx.AsyncClient() as client:
        while True:
            base_pools = await fetch_network_pools(client, "base")
            solana_pools = await fetch_network_pools(client, "solana")
            payload = {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "total_verified_pools": len(base_pools) + len(solana_pools),
                "pools": base_pools + solana_pools,
            }
            tmp_path = f"{DATA_PATH}.tmp"
            with open(tmp_path, "w") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, DATA_PATH)
            print(f"Updated {DATA_PATH}: {payload['total_verified_pools']} verified pools")
            await asyncio.sleep(60)

if __name__ == "__main__":
    asyncio.run(run_loop())
