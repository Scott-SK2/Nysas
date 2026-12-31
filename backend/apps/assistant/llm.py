"""Adaptateur LLM (cahier 3.1, 8.1). Le fournisseur est interchangeable par configuration (LLM_PROVIDER).

Le modèle ne voit que du texte et des schémas d'outils : ni base, ni réseau, ni secret. Les messages circulent
dans une forme neutre :
    {"role": "user", "text": "..."}
    {"role": "assistant", "text": "...", "tool_calls": [{"id", "name", "arguments"}]}
    {"role": "tool", "tool_call_id": "...", "name": "...", "content": "...", "is_error": false}
"""

from dataclasses import dataclass, field

from django.conf import settings
from django.utils.module_loading import import_string

TIMEOUT_SECONDS = 30


class LLMError(Exception):
    """Panne, délai dépassé ou réponse inexploitable du fournisseur."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResult:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider:
    def complete(self, *, system: str, messages: list[dict], tools: list[dict], timeout: int) -> LLMResult:
        """`tools` : [{"name", "description", "input_schema"}]. Lève LLMError en cas de panne."""
        raise NotImplementedError


class UnconfiguredProvider(LLMProvider):
    """Aucun fournisseur choisi : l'assistant répond 503 et l'interface propose les formulaires."""

    def complete(self, **kwargs):
        raise LLMError("LLM_PROVIDER n'est pas configuré.")


class ScriptedProvider(LLMProvider):
    """Version factice pour les tests : rejoue des réponses écrites d'avance et garde ce qu'elle a reçu."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        if not self.steps:
            raise AssertionError("ScriptedProvider : plus de réponse prévue.")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step = step(kwargs)
        return step


PROVIDERS = {
    "": "apps.assistant.llm.UnconfiguredProvider",
    "demo": "apps.assistant.demo.DemoProvider",
}


def get_provider() -> LLMProvider:
    path = PROVIDERS.get(settings.LLM_PROVIDER, settings.LLM_PROVIDER)
    if path == PROVIDERS["demo"] and settings.APP_ENV == "production":
        return UnconfiguredProvider()  # le fournisseur de démonstration ne sert jamais de vrais utilisateurs
    return import_string(path)()


def say(text):
    return LLMResult(text=text, input_tokens=10, output_tokens=5)


def call(*tool_calls):
    """Raccourci de test : call(("create_event", {...}), ("create_mission", {...}))."""
    return LLMResult(
        tool_calls=[
            ToolCall(id=f"call_{i}", name=name, arguments=args) for i, (name, args) in enumerate(tool_calls, 1)
        ],
        input_tokens=10,
        output_tokens=5,
    )
