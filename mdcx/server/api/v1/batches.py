"""HTTP 应用只保留运行中的任务句柄。"""

from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from mdcx.core.control import BatchHandle


class ActiveBatches:
    def __init__(self):
        self._handles: dict[str, BatchHandle] = {}
        self._lock = Lock()

    def register(self, handle: BatchHandle | None, response: Response) -> None:
        if handle is None:
            return
        key = handle.id
        response.headers["X-MDCx-Batch-Id"] = key
        with self._lock:
            self._handles[key] = handle

        def forget(_):
            with self._lock:
                self._handles.pop(key, None)

        handle.future.add_done_callback(forget)

    def get(self, key: str) -> BatchHandle:
        with self._lock:
            handle = self._handles.get(key)
        if handle is None or handle.future.done():
            raise HTTPException(status_code=404, detail="批次不存在或已结束")
        return handle


async def get_active_batches(request: Request) -> ActiveBatches:
    if not hasattr(request.app.state, "scrape_batches"):
        request.app.state.scrape_batches = ActiveBatches()
    return request.app.state.scrape_batches


Batches = Annotated[ActiveBatches, Depends(get_active_batches)]
router = APIRouter(prefix="/scrape/batches")


@router.get("/{batch_id}", operation_id="getScrapeBatch", summary="查看运行中批次")
async def get_batch(batch_id: str, batches: Batches):
    flags = batches.get(batch_id).flags
    return {
        "batch_id": batch_id,
        "total": flags.total_count,
        "done": flags.scrape_done,
        "success": flags.succ_count,
        "failed": flags.fail_count,
    }


@router.post("/{batch_id}/{action}", operation_id="controlScrapeBatch", summary="控制指定刮削批次")
async def control_batch(batch_id: str, action: Literal["pause", "resume", "cancel"], batches: Batches):
    handle = batches.get(batch_id)
    if action == "pause":
        handle.pause()
    elif action == "resume":
        handle.resume()
    else:
        handle.cancel()
    return {"batch_id": batch_id, "action": action}
