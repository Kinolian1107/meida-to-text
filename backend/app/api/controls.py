from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.pipeline.gpu_lock import gpu_lock, llama_server_is_up
from app.pipeline.llama_manager import can_auto_start, unload_llama_server

router = APIRouter(prefix="/api", tags=["controls"])

# WSL2 lets connections to a closed port hang instead of refusing them, and the
# UI polls this endpoint, so do not wait the usual 2 seconds.
STATUS_TIMEOUT_SEC = 0.3


class Controls(BaseModel):
    schedule_enabled: bool
    # 0 means the timer is disabled in .env, so the switch has nothing to control.
    poll_minutes: int
    asr_enabled: bool
    asr_running: bool
    asr_waiting: int
    vision_enabled: bool
    # False when no model files are configured and none is running by hand.
    vision_available: bool
    vision_busy: bool
    # Loaded, i.e. holding GPU memory, whether or not it is working.
    vision_loaded: bool


class ControlsPatch(BaseModel):
    schedule_enabled: bool | None = None
    asr_enabled: bool | None = None
    vision_enabled: bool | None = None


async def _read(request: Request) -> Controls:
    state = request.app.state
    controls = state.control_store
    is_busy = gpu_lock.holder == "qwen3-vl"
    is_loaded = is_busy or await llama_server_is_up(
        state.settings, timeout=STATUS_TIMEOUT_SEC
    )
    return Controls(
        schedule_enabled=controls.schedule_enabled,
        poll_minutes=state.settings.subscription_poll_minutes,
        asr_enabled=controls.asr_enabled,
        asr_running=gpu_lock.holder == "whisperx",
        asr_waiting=len(controls.waiting_for_asr()),
        vision_enabled=controls.vision_enabled,
        vision_available=is_loaded or can_auto_start(state.settings),
        vision_busy=is_busy,
        vision_loaded=is_loaded,
    )


@router.get("/controls", response_model=Controls)
async def get_controls(request: Request):
    return await _read(request)


@router.patch("/controls", response_model=Controls)
async def patch_controls(request: Request, body: ControlsPatch):
    state = request.app.state
    controls = state.control_store
    if body.schedule_enabled is not None:
        was_on = controls.schedule_enabled
        controls.set_schedule_enabled(body.schedule_enabled)
        if body.schedule_enabled and not was_on and state.settings.subscription_poll_minutes > 0:
            state.poller.trigger(is_scheduled=True)
    if body.asr_enabled is not None:
        controls.set_asr_enabled(body.asr_enabled)
        if body.asr_enabled:
            for video_id in controls.release_waiting_for_asr():
                await state.worker.enqueue(video_id)
    if body.vision_enabled is not None:
        controls.set_vision_enabled(body.vision_enabled)
        # A video being described finishes first; the pipeline unloads after it.
        if not body.vision_enabled and gpu_lock.holder != "qwen3-vl":
            await unload_llama_server(state.settings)
    return await _read(request)
