"""Asset research task/schedule/run response projections and shared orchestration error contract."""

from __future__ import annotations

from app.models.asset_research import (
    AssetAnalysisReport,
    AssetAnalysisTask,
    AssetSignalRun,
    AssetSignalSchedule,
)
from app.schemas.asset_research import (
    AssetAnalysisTaskResponse,
    AssetSignalRunResponse,
    AssetSignalScheduleResponse,
)


class AssetResearchOrchestrationError(ValueError):
    """Stable task-creation error which API handlers map without leaking internals."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def task_payload(
    task: AssetAnalysisTask, report: AssetAnalysisReport | None = None
) -> AssetAnalysisTaskResponse:
    message_map = {
        "QUEUED": "多资产研究任务已创建",
        "RUNNING": "正在生成多资产研究报告",
        "SUCCEEDED": "多资产研究已完成",
        "FAILED": "多资产研究失败",
        "CANCELLED": "多资产研究已取消",
    }
    return AssetAnalysisTaskResponse(
        task_id=task.id,
        status=task.status,
        asset_type=task.asset_type,
        canonical_id=task.canonical_id,
        progress=task.progress,
        message=message_map.get(task.status),
        error_code=task.error_code,
        report_id=report.id if report else None,
        prediction_id=report.prediction_id if report else None,
        created_at=task.created_at,
        started_at=task.started_at,
        completed_at=task.completed_at,
    )


def schedule_payload(schedule: AssetSignalSchedule) -> AssetSignalScheduleResponse:
    """Serialize a frozen single-asset schedule without an account context."""
    return AssetSignalScheduleResponse(
        schedule_id=schedule.id,
        asset_type=schedule.asset_type,
        canonical_id=schedule.canonical_id,
        identity_version=schedule.identity_version,
        horizon_code=schedule.horizon_code,
        horizon_spec=schedule.horizon_spec_json,
        position_context="UNKNOWN",
        cron_expression=schedule.cron_expression,
        timezone=schedule.timezone,
        cutoff_policy=schedule.cutoff_policy,
        cutoff_policy_version=schedule.cutoff_policy_version,
        misfire_policy=schedule.misfire_policy,
        schedule_version=schedule.schedule_version,
        enabled=schedule.enabled,
        next_run_at=schedule.next_run_at,
        created_at=schedule.created_at,
        updated_at=schedule.updated_at,
    )


def run_payload(run: AssetSignalRun) -> AssetSignalRunResponse:
    """Serialize a task- or schedule-sourced audit run without candidate data."""
    return AssetSignalRunResponse(
        run_id=run.id,
        status=run.status,
        schedule_id=run.schedule_id,
        task_id=run.task_id,
        asset_type=run.asset_type,
        as_of_at=run.as_of_at,
        cutoff_at=run.cutoff_at,
        counts=run.counts_json or {},
        created_at=run.created_at,
        completed_at=run.completed_at,
    )
