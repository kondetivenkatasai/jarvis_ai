from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EventType(StrEnum):
    USER_MESSAGE = "user_message"
    AGENT_THINKING = "agent_thinking"
    TASK_CREATED = "task_created"
    TASK_PLANNED = "task_planned"
    PLAN_CREATED = "plan_created"  # compatibility alias
    TASK_STARTED = "task_started"
    STEP_STARTED = "step_started"
    STEP_COMPLETED = "step_completed"
    STEP_FAILED = "step_failed"
    STEP_RETRYING = "step_retrying"
    TOOL_STARTED = "tool_started"
    TOOL_COMPLETED = "tool_completed"
    TOOL_FAILED = "tool_failed"
    CONFIRMATION_REQUIRED = "confirmation_required"
    USER_INPUT_REQUIRED = "user_input_required"
    VERIFICATION_STARTED = "verification_started"
    VERIFICATION_COMPLETED = "verification_completed"
    TASK_REPLANNED = "task_replanned"
    TASK_PAUSED = "task_paused"
    TASK_RESUMED = "task_resumed"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    TASK_CANCELLED = "task_cancelled"
    VOICE_SESSION_STARTED = "voice_session_started"
    VOICE_LISTENING_STARTED = "voice_listening_started"
    VOICE_LISTENING_STOPPED = "voice_listening_stopped"
    VOICE_TRANSCRIPTION_STARTED = "voice_transcription_started"
    VOICE_TRANSCRIPTION_COMPLETED = "voice_transcription_completed"
    VOICE_COMMAND_RECEIVED = "voice_command_received"
    VOICE_COMMAND_FAILED = "voice_command_failed"
    VOICE_TTS_STARTED = "voice_tts_started"
    VOICE_TTS_COMPLETED = "voice_tts_completed"
    VOICE_SESSION_STOPPED = "voice_session_stopped"


class Event(BaseModel):
    type: EventType
    task_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
