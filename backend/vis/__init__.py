"""Digital Rakshak Voice Intelligence System (DR-VIS) package (Phases 8 & 9)."""

from vis.intent_and_tools import VOICE_TOOL_CATALOG, recognize_intent, validate_tool_permission
from vis.language_tts import (
    SUPPORTED_LANGUAGES,
    STTService,
    TTSService,
    detect_language,
    normalize_language_code,
    register_language_profile,
)
from vis.orchestrator import VoiceIntelligenceService
from vis.profiles import (
    ADMIN_ASSISTANT,
    ASSISTANT_PROFILES,
    BANK_ASSISTANT,
    CITIZEN_ASSISTANT,
    POLICE_ASSISTANT,
    RoleAssistantProfile,
    resolve_profile_for_role,
)
from vis.security import (
    NON_VOICE_CONFIRMATION_CHANNELS,
    check_voice_prompt_injection,
    get_allowed_routes_for_role,
    mask_sensitive_for_speech,
    validate_navigation_route,
)

__all__ = [
    "ADMIN_ASSISTANT",
    "ASSISTANT_PROFILES",
    "BANK_ASSISTANT",
    "CITIZEN_ASSISTANT",
    "NON_VOICE_CONFIRMATION_CHANNELS",
    "POLICE_ASSISTANT",
    "RoleAssistantProfile",
    "STTService",
    "SUPPORTED_LANGUAGES",
    "TTSService",
    "VOICE_TOOL_CATALOG",
    "VoiceIntelligenceService",
    "check_voice_prompt_injection",
    "detect_language",
    "get_allowed_routes_for_role",
    "mask_sensitive_for_speech",
    "normalize_language_code",
    "recognize_intent",
    "register_language_profile",
    "resolve_profile_for_role",
    "validate_navigation_route",
    "validate_tool_permission",
]
