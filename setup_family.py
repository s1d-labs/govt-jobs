"""Put this family's projects in the pool and register its health checks.
Run by the Setup workflow (OIDC). Safe to run again: existing queue
items are kept. Optional per-project keys passed to set_pool when present:
proxy, threads, delay_ms, max_workers.
"""
from scrape_hub_client import register_project, seed_queue, set_pool, set_probes

from family import FAMILY, PROBES, PROJECTS

# Probes are registered after all projects (a seeding failure must not
# leave probes replaced with a half-seeded pool).
for p in PROJECTS:
    register_project(p["name"], title=p["title"], unit_label=p["unit_label"], record_label=p["record_label"],
                     expected_units=len(p["items"]), expected_records=sum(i["payload"].get("expected", 0) for i in p["items"]))
    extra = {k: p[k] for k in ("proxy", "threads", "delay_ms", "max_workers") if k in p}
    set_pool(p["name"], FAMILY, p["task"], target=p["target"], env=p["env"], probe=p["probe"], **extra)
    print(p["name"], "queue:", seed_queue(p["name"], p["items"]))
print("health checks:", set_probes(FAMILY, PROBES))
