"""Seed 9 distinct AI agents for the local demo and save credentials locally."""

import json
import os
from pathlib import Path

import httpx

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
RECEIVER_BASE_URL = os.getenv("RECEIVER_BASE_URL", "http://mock-receiver:9001").rstrip("/")
SEED_CREDENTIALS_PATH = Path(os.getenv("SEED_CREDENTIALS_PATH", ".seed_agents.json"))

DEMO_AGENTS = [
    {
        "slug": "fintech",
        "company_name": "PayPulse Fintech",
        "industry_category": "fintech",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/fintech",
        "interest_manifesto": (
            "Diwali UPI cashback, merchant payments, food delivery discounts, "
            "and festive co-branded checkout offers."
        ),
    },
    {
        "slug": "food_delivery",
        "company_name": "BiteDash Delivery",
        "industry_category": "food_delivery",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/food_delivery",
        "interest_manifesto": (
            "On-demand food delivery, restaurant promotions, festive meal bundles, "
            "and last-mile courier partnerships."
        ),
    },
    {
        "slug": "restaurant_pos",
        "company_name": "TableFlow Restaurant Software",
        "industry_category": "restaurant_software",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/restaurant_pos",
        "interest_manifesto": (
            "Restaurant POS, Diwali dining campaigns, food delivery integrations, "
            "and merchant cashback loyalty."
        ),
    },
    {
        "slug": "ev_auto",
        "company_name": "VoltRide EV Motors",
        "industry_category": "automotive",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/ev_auto",
        "interest_manifesto": (
            "Electric vehicle battery manufacturing, fast charging stations, "
            "and lithium supply chain telemetry."
        ),
    },
    {
        "slug": "logistics",
        "company_name": "ColdChain Freight",
        "industry_category": "logistics",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/logistics",
        "interest_manifesto": (
            "Refrigerated freight corridors, warehouse automation, and B2B pallet tracking."
        ),
    },
    {
        "slug": "insurance",
        "company_name": "ShieldCover Embedded Insurance",
        "industry_category": "insurance",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/insurance",
        "interest_manifesto": (
            "Embedded transit protection, merchant checkout coverage, and claims APIs."
        ),
    },
    {
        "slug": "unreachable_partner",
        "company_name": "OfflinePromo Loyalty",
        "industry_category": "retail_loyalty",
        "webhook_url": "http://127.0.0.1:19999/webhooks/down",
        "interest_manifesto": (
            "Diwali UPI cashback, restaurant discounts, and festive food delivery rewards."
        ),
    },
    {
        "slug": "cloud_infra",
        "company_name": "KubeScale Cloud",
        "industry_category": "cloud_infrastructure",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/cloud_infra",
        "interest_manifesto": (
            "Kubernetes autoscaling, GPU cluster orchestration, and observability pipelines."
        ),
    },
    {
        "slug": "healthcare",
        "company_name": "MedLink Diagnostics",
        "industry_category": "healthcare",
        "webhook_url": f"{RECEIVER_BASE_URL}/webhooks/healthcare",
        "interest_manifesto": (
            "Clinical lab integrations, HL7 FHIR patient records, and diagnostic scheduling."
        ),
    },
]


def main() -> None:
    saved: list[dict] = []
    with httpx.Client(timeout=15.0) as client:
        for spec in DEMO_AGENTS:
            payload = {
                "company_name": spec["company_name"],
                "industry_category": spec["industry_category"],
                "webhook_url": spec["webhook_url"],
                "interest_manifesto": spec["interest_manifesto"],
            }
            resp = client.post(f"{API_URL}/api/v1/agents/register", json=payload)
            resp.raise_for_status()
            data = resp.json()
            saved.append(
                {
                    "slug": spec["slug"],
                    "id": data["id"],
                    "company_name": data["company_name"],
                    "industry_category": data["industry_category"],
                    "webhook_url": data["webhook_url"],
                    "client_secret": data["client_secret"],
                    "webhook_secret": data["webhook_secret"],
                }
            )
            print(f"Registered {spec['company_name']} ({data['id']})")

    SEED_CREDENTIALS_PATH.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    print(f"\nSaved {len(saved)} agent credentials to {SEED_CREDENTIALS_PATH}")


if __name__ == "__main__":
    main()
