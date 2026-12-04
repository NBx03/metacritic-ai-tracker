from datetime import UTC, date, datetime

from app.services.monitor import CrawlMonitor


def test_monitor_worker_slots_and_reset() -> None:
    monitor = CrawlMonitor(worker_count=2)
    snap = monitor.snapshot()
    assert [w.slot for w in snap.workers] == ["worker-1", "worker-2"]
    assert all(w.state == "idle" for w in snap.workers)

    monitor.start_run(
        run_id=10,
        trigger="manual",
        mode="new_releases",
        crawl_date=date(2026, 12, 4),
    )
    monitor.set_worker(
        "worker-1",
        "working",
        game_slug="elden-ring",
        game_title="Elden Ring",
        stage="metacritic_detail",
    )
    snap = monitor.snapshot()
    assert snap.is_running is True
    assert snap.run_id == 10
    assert snap.workers[0].state == "working"
    assert snap.workers[0].game_slug == "elden-ring"
    assert snap.workers[0].stage == "metacritic_detail"
    assert snap.workers[1].state == "idle"

    monitor.reset_worker("worker-1")
    snap = monitor.snapshot()
    assert snap.workers[0].state == "idle"
    assert snap.workers[0].game_slug is None
    assert snap.workers[0].stage is None

    monitor.set_worker("worker-2", "working", game_slug="hades", stage="embedding")
    monitor.finish_run("completed")
    snap = monitor.snapshot()
    assert snap.is_running is False
    assert snap.last_status == "completed"
    assert all(w.state == "idle" for w in snap.workers)


def test_monitor_log_ring_buffer_keeps_last_50() -> None:
    monitor = CrawlMonitor(worker_count=2, max_logs=50)
    for idx in range(75):
        monitor.log("info", f"msg-{idx}")

    snap = monitor.snapshot()
    assert len(snap.logs) == 50
    assert snap.logs[0].message == "msg-25"
    assert snap.logs[-1].message == "msg-74"


async def test_monitor_subscription_snapshot_and_bounded_queue_drops_oldest() -> None:
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    monitor = CrawlMonitor(
        worker_count=2,
        max_logs=50,
        subscriber_queue_size=100,
        now_fn=lambda: now,
    )
    monitor.increment(processed=3)

    async with monitor.subscription() as (initial_snapshot, queue):
        assert monitor.subscriber_count == 1
        assert initial_snapshot.counters.processed == 3
        assert queue.maxsize == 100

        for idx in range(130):
            monitor.log("info", f"event-{idx}")

        assert queue.qsize() == 100
        events = [queue.get_nowait() for _ in range(queue.qsize())]
        assert events[0].data["message"] == "event-30"
        assert events[-1].data["message"] == "event-129"

    assert monitor.subscriber_count == 0
