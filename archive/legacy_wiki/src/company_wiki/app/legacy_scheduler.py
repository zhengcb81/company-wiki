"""Frozen scheduler composition for historical callers."""

import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from company_wiki.catalog_storage import Budget, Job, JobStatus, SchedulerDB, Step, StepStatus

_logger = logging.getLogger(__name__)


class Scheduler:
    """
    调度器。

    从 registry/job/run/outbox 队列取任务，不直接改 wiki。
    """

    def __init__(self, db: SchedulerDB, budget: Budget):
        self._db = db
        self._budget = budget
        self._running = False

    def schedule_job(self, job_type: str, entity_id: Optional[str] = None, priority: int = 0) -> Job:
        """调度任务"""
        job = Job(
            job_id=f"{job_type}-{entity_id or 'global'}-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
            job_type=job_type,
            entity_id=entity_id,
            priority=priority,
        )
        return self._db.create_job(job)

    def get_next_job(self) -> Optional[Job]:
        """获取下一个待处理任务"""
        # 检查预算
        if self._budget.is_exhausted:
            return None

        jobs = self._db.get_pending_jobs(limit=1)
        return jobs[0] if jobs else None

    def run_job(self, job: Job, handler: Callable[..., Any]):
        """
        运行任务。

        Args:
            job: 任务
            handler: 任务处理函数 (job, step) -> bool
        """
        # 检查写入权限
        if job.entity_id and not self._db.is_write_allowed(job.entity_id):
            self._db.update_job_status(job.job_id, JobStatus.FAILED, "写入权限不足")
            return

        # 启动任务
        self._db.update_job_status(job.job_id, JobStatus.RUNNING)

        try:
            # 创建步骤
            step = Step(
                step_id=f"{job.job_id}-step-1",
                job_id=job.job_id,
                step_type=job.job_type,
            )
            self._db.create_step(step)

            # 获取租约
            if not self._db.acquire_lease(step.step_id):
                self._db.update_job_status(job.job_id, JobStatus.FAILED, "无法获取租约")
                return

            # 执行处理
            success = handler(job, step)

            # 释放租约
            self._db.release_lease(step.step_id)

            # 更新状态
            if success:
                self._db.update_step_status(step.step_id, StepStatus.COMPLETED)
                self._db.update_job_status(job.job_id, JobStatus.COMPLETED)
            else:
                self._db.update_step_status(step.step_id, StepStatus.FAILED)
                self._db.update_job_status(job.job_id, JobStatus.FAILED)

        except Exception as e:
            _logger.warning("legacy scheduler job failed job_id=%s", job.job_id, exc_info=True)
            self._db.update_job_status(job.job_id, JobStatus.FAILED, str(e))

    def start(self, handler: Callable[..., Any]):
        """启动调度循环"""
        self._running = True
        while self._running:
            job = self.get_next_job()
            if job:
                self.run_job(job, handler)
            else:
                time.sleep(1)  # 等待新任务

    def stop(self):
        """停止调度循环"""
        self._running = False


def create_scheduler(db_path: Path, budget: Optional[Budget] = None) -> Scheduler:
    """创建调度器实例"""
    db = SchedulerDB(db_path)
    if budget is None:
        budget = Budget()
    return Scheduler(db, budget)
