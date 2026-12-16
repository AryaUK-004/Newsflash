from app.agent.graph import execute_daily_run
from scripts.seed_db import ensure_seeded


if __name__ == "__main__":
    ensure_seeded()
    result = execute_daily_run()
    print(f"Run #{result['run_id']} finished: status={result['status']}, items={len(result['briefing_items'])}")
