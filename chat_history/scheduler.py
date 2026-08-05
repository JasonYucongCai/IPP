# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
Codex Local — Scheduled Task System

Supports FIVE schedule types:
    • interval   — Every N minutes (e.g. every 30 min)
    • hourly     — Every N hours (e.g. every 3 hours)
    • daily      — Every day at a specific time (e.g. 09:00)
    • weekly     — On specific days at a specific time (e.g. Mon,Wed 08:00)
    • once       — Run ONCE at a specific date & time

Each task is a natural-language prompt sent to the CodexAgent at the
scheduled time. Results are printed to the console.
"""

import time
import threading
from datetime import datetime
from typing import Callable, Optional
import schedule


class TaskScheduler:
    """
    Background scheduler that runs AI tasks on flexible schedules.

    The scheduler runs in a background daemon thread so it doesn't block
    the main application (CLI or web server).
    """

    DAY_MAP = {
        "mon": schedule.every().monday,
        "tue": schedule.every().tuesday,
        "wed": schedule.every().wednesday,
        "thu": schedule.every().thursday,
        "fri": schedule.every().friday,
        "sat": schedule.every().saturday,
        "sun": schedule.every().sunday,
    }

    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._running = False
        self._thread = None
        self._agent_factory: Callable = None

    def set_agent_factory(self, factory: Callable):
        """Set the callable that creates fresh CodexAgent instances."""
        self._agent_factory = factory

    # ══════════════════════════════════════════════════════════════════════════
    # Task Management
    # ══════════════════════════════════════════════════════════════════════════

    def add_task(
        self,
        name: str,
        task_desc: str,
        schedule_type: str = "interval",
        interval_minutes: int = 60,
        interval_hours: int = 1,
        time_str: str = "09:00",
        days: list = None,
        datetime_str: str = "",
        run_immediately: bool = True,
    ):
        """Register a new scheduled AI task."""

        def job():
            print(f"\n{'='*60}")
            print(f"⏰ [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] "
                  f"Running: {name}")
            info = self._jobs.get(name, {})
            print(f"   Schedule: {info.get('display','?')}")
            print(f"   Task: {task_desc}")
            print(f"{'='*60}")
            try:
                agent = self._agent_factory()
                result = agent.run_task(task_desc, verbose=True)
                print(f"\n✅ Task '{name}' completed.")
                print(f"   Result: {result[:300]}...")
            except Exception as e:
                print(f"\n❌ Task '{name}' failed: {e}")
            if self._jobs.get(name, {}).get("schedule_type") == "once":
                self.remove_task(name)
                print(f"   🗑️  One-time task '{name}' auto-removed.")

        display_str = ""

        if schedule_type == "interval":
            schedule.every(interval_minutes).minutes.do(job)
            display_str = f"Every {interval_minutes} minutes"

        elif schedule_type == "hourly":
            schedule.every(interval_hours).hours.do(job)
            display_str = f"Every {interval_hours} hour(s)"

        elif schedule_type == "daily":
            schedule.every().day.at(time_str).do(job)
            display_str = f"Daily at {time_str}"

        elif schedule_type == "weekly":
            if not days:
                days = ["mon"]
            for day_code in days:
                day_code = day_code.lower()[:3]
                if day_code in self.DAY_MAP:
                    self.DAY_MAP[day_code].at(time_str).do(job)
            display_str = (
                f"Weekly on {', '.join(d.capitalize()[:3] for d in days)} "
                f"at {time_str}"
            )

        elif schedule_type == "once":
            try:
                target = datetime.strptime(datetime_str, "%Y-%m-%d %H:%M")
                delay = (target - datetime.now()).total_seconds()
                if delay <= 0:
                    print(f"⚠️  One-time task '{name}' time is past. Running now.")
                    t = threading.Thread(target=job, daemon=True)
                    t.start()
                else:
                    timer = threading.Timer(delay, job)
                    timer.daemon = True
                    timer.start()
                    self._jobs[name] = {
                        "schedule_type": "once", "task_desc": task_desc,
                        "display": f"Once at {datetime_str}",
                        "job": job, "_timer": timer,
                        "interval_minutes": 0, "interval_hours": 0,
                        "time_str": "", "days": [], "datetime_str": datetime_str,
                    }
            except ValueError:
                print(f"❌ Invalid datetime: {datetime_str}. Use YYYY-MM-DD HH:MM")
                return
            display_str = f"Once at {datetime_str}"

        else:
            print(f"❌ Unknown schedule type: {schedule_type}")
            return

        self._jobs[name] = {
            "schedule_type": schedule_type,
            "task_desc": task_desc,
            "display": display_str,
            "job": job,
            "interval_minutes": interval_minutes,
            "interval_hours": interval_hours,
            "time_str": time_str,
            "days": days or [],
            "datetime_str": datetime_str,
        }

        if run_immediately:
            t = threading.Thread(target=job, daemon=True)
            t.start()

    def remove_task(self, name: str):
        """Remove a scheduled task by name."""
        if name in self._jobs:
            info = self._jobs[name]
            try:
                schedule.cancel_job(info["job"])
            except Exception:
                pass
            timer = info.get("_timer")
            if timer:
                timer.cancel()
            del self._jobs[name]
            print(f"🗑️  Removed task: {name}")

    def list_tasks(self):
        """Print all registered tasks."""
        if not self._jobs:
            print("No scheduled tasks.")
            return
        print("\n📋 Scheduled Tasks:")
        for name, info in self._jobs.items():
            display = info.get("display", "?")
            print(f"  • {name} ({display})")
            print(f"    → {info['task_desc'][:80]}...")

    def get_tasks_for_api(self) -> list:
        """Return task list as dicts for the REST API."""
        tasks = []
        for name, info in self._jobs.items():
            tasks.append({
                "name": name,
                "schedule_type": info.get("schedule_type", "?"),
                "display": info.get("display", "?"),
                "description": info["task_desc"],
                "interval_minutes": info.get("interval_minutes", 0),
                "interval_hours": info.get("interval_hours", 0),
                "time_str": info.get("time_str", ""),
                "days": info.get("days", []),
                "datetime_str": info.get("datetime_str", ""),
            })
        return tasks

    # ══════════════════════════════════════════════════════════════════════════
    # Lifecycle
    # ══════════════════════════════════════════════════════════════════════════

    def start(self):
        """Start scheduler in a background daemon thread."""
        if self._running:
            print("Scheduler is already running.")
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        print("🟢 Scheduler started.")

    def stop(self):
        """Stop the scheduler gracefully."""
        self._running = False
        print("🔴 Scheduler stopped.")

    def _run_loop(self):
        """Background loop — checks for pending jobs every second."""
        while self._running:
            schedule.run_pending()
            time.sleep(1)


# ──────────────────────────────────────────────────────────────────────────────
# Singleton accessor
# ──────────────────────────────────────────────────────────────────────────────

_scheduler_instance: Optional["TaskScheduler"] = None


def get_task_scheduler() -> "TaskScheduler":
    """Get the shared TaskScheduler singleton (created lazily)."""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = TaskScheduler()
    return _scheduler_instance
