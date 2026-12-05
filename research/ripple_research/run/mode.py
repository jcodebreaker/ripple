from collections.abc import Callable

import anthropic

from ripple_contracts.enums import ResearchMode
from ripple_contracts.settings import Settings

type CredentialProbe = Callable[[], bool]


def anthropic_credentials_present() -> bool:
    try:
        with anthropic.Anthropic(max_retries=0) as client:
            return any((client.api_key, client.auth_token, client.credentials is not None))
    except anthropic.AnthropicError:
        return False


def resolve_research_mode(
    settings: Settings, credentials_present: CredentialProbe = anthropic_credentials_present
) -> ResearchMode:
    if settings.research_mode == "live":
        return ResearchMode.LIVE
    if settings.research_mode == "offline":
        return ResearchMode.OFFLINE
    return ResearchMode.LIVE if credentials_present() else ResearchMode.OFFLINE
