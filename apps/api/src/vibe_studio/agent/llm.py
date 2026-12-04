"""Cliente do modelo. Padrão: Claude via Databricks Model Serving, pelo endpoint compatível com a
Messages API da Anthropic (`{host}/serving-endpoints/anthropic`), usando o SDK oficial `anthropic` com o
token OAuth do SP da plataforma. Alternativa: Anthropic API direta (`VS_LLM_PROVIDER=anthropic`).

`LLM.run()` faz uma chamada com streaming e devolve o conteúdo do assistente (blocos como dicts, prontos para
reenvio sem alteração) e o `stop_reason`. `on_text` recebe os trechos de texto enquanto chegam; `should_stop`
interrompe o stream (cancelamento).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from vibe_studio.settings import Settings

log = logging.getLogger(__name__)


@dataclass
class LLMResult:
    content: list[dict[str, Any]]
    stop_reason: str | None
    usage: dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False


class LLMError(Exception):
    """Falha do modelo (rede, 4xx/5xx, recusa). `title`/`detail` em linguagem de negócio."""

    def __init__(self, title: str, detail: str, retryable: bool = False):
        super().__init__(title)
        self.title, self.detail, self.retryable = title, detail, retryable


class LLM(Protocol):
    def run(self, *, system: list[dict[str, Any]], messages: list[dict[str, Any]],
            tools: list[dict[str, Any]], on_text: Callable[[str], None],
            should_stop: Callable[[], bool]) -> LLMResult: ...


def _block_to_dict(block: Any) -> dict[str, Any]:
    d = block.model_dump(mode="json", exclude_none=True) if hasattr(block, "model_dump") else dict(block)
    # Campos só de resposta que não podem voltar na requisição.
    if d.get("type") == "text":
        d.pop("citations", None)
        d = {"type": "text", "text": d.get("text", "")}
    elif d.get("type") == "tool_use":
        d = {"type": "tool_use", "id": d["id"], "name": d["name"], "input": d.get("input") or {}}
    return d


class AnthropicLLM:
    """SDK oficial `anthropic`, apontado para o Databricks (padrão) ou para a Anthropic API."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.provider = settings.llm_provider
        if self.provider == "databricks":
            if not settings.llm_endpoint:
                raise LLMError("Assistente não configurado",
                               "Defina VS_LLM_ENDPOINT com o nome do endpoint Claude no Databricks.")
            self.model = settings.llm_endpoint
        else:
            self.model = settings.llm_model

    def _client(self):
        import anthropic

        timeout = anthropic.Timeout(300.0, connect=10.0)
        if self.provider == "databricks":
            from databricks.sdk import WorkspaceClient

            w = WorkspaceClient()
            headers = w.config.authenticate()  # token OAuth atual do SP (renovado pelo SDK)
            token = headers.get("Authorization", "").removeprefix("Bearer ").strip()
            host = w.config.host.rstrip("/")
            return anthropic.Anthropic(base_url=f"{host}/serving-endpoints/anthropic", auth_token=token,
                                       api_key=None, timeout=timeout, max_retries=2)
        key = self.settings.anthropic_api_key.get_secret_value() if self.settings.anthropic_api_key else None
        return anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=2)

    def _params(self, system, messages, tools) -> dict[str, Any]:
        s = self.settings
        params: dict[str, Any] = {"model": self.model, "max_tokens": s.llm_max_tokens, "system": system,
                                  "messages": messages, "tools": tools}
        if s.llm_thinking == "adaptive":
            params["thinking"] = {"type": "adaptive"}
        if s.llm_effort:
            params["output_config"] = {"effort": s.llm_effort}
        return params

    def run(self, *, system, messages, tools, on_text, should_stop) -> LLMResult:
        import anthropic

        client = self._client()
        params = self._params(system, messages, tools)
        try:
            with client.messages.stream(**params) as stream:
                for event in stream:
                    if should_stop():
                        return LLMResult([], None, cancelled=True)
                    if event.type == "text":
                        on_text(event.text)
                final = stream.get_final_message()
        except anthropic.RateLimitError as e:
            raise LLMError("O assistente está ocupado", "Muitas solicitações agora. Tente em instantes.",
                           retryable=True) from e
        except anthropic.APIStatusError as e:
            log.warning("LLM status %s: %s", e.status_code, str(e)[:300])
            if e.status_code in (401, 403):
                raise LLMError("O assistente não está acessível",
                               "A plataforma não tem permissão para usar o modelo. Fale com a tecnologia.") from e
            if e.status_code == 404:
                raise LLMError("Modelo não encontrado",
                               f"O endpoint \"{self.model}\" não existe neste workspace.") from e
            raise LLMError("O assistente falhou", "Tente novamente em instantes.",
                           retryable=e.status_code >= 500) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Sem conexão com o assistente", "Tente novamente em instantes.", retryable=True) from e
        usage = final.usage.model_dump(mode="json", exclude_none=True) if final.usage else {}
        return LLMResult([_block_to_dict(b) for b in final.content], final.stop_reason, usage)


# --- modelos simulados (testes e VS_SIMULATE_INTEGRATIONS) ------------------------------------------

class ScriptedLLM:
    """Responde com uma lista fixa de respostas (cada uma = lista de blocos). Para testes."""

    def __init__(self, responses: list[list[dict[str, Any]]], delay_per_chunk: float = 0.0):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.delay = delay_per_chunk

    def run(self, *, system, messages, tools, on_text, should_stop) -> LLMResult:
        import copy
        import time

        self.calls.append({"system": copy.deepcopy(system), "messages": copy.deepcopy(messages),
                           "tools": [t["name"] for t in tools]})
        if not self.responses:
            return LLMResult([{"type": "text", "text": "Pronto."}], "end_turn")
        content = self.responses.pop(0)
        for block in content:
            if block.get("type") == "text":
                for i in range(0, len(block["text"]), 20):
                    if should_stop():
                        return LLMResult([], None, cancelled=True)
                    on_text(block["text"][i:i + 20])
                    if self.delay:
                        time.sleep(self.delay)
        stop = "tool_use" if any(b.get("type") == "tool_use" for b in content) else "end_turn"
        return LLMResult(content, stop)


class SimulatedLLM:
    """Modelo fake para a UI local: cria/atualiza uma página simples a partir do pedido."""

    def run(self, *, system, messages, tools, on_text, should_stop) -> LLMResult:
        import json
        import re

        last = messages[-1]
        if isinstance(last.get("content"), list) and any(b.get("type") == "tool_result" for b in last["content"]):
            text = "Pronto! Atualizei a página inicial com o que você pediu. (assistente simulado)"
            on_text(text)
            return LLMResult([{"type": "text", "text": text}], "end_turn")
        pedido = ""
        for m in reversed(messages):
            if m["role"] == "user" and isinstance(m["content"], str):
                pedido = m["content"]
                break
        pedido = re.sub(r"<[^>]+>|[{}<>]", "", pedido).strip()[:200] or "Meu app"
        intro = "Vou criar a página inicial com o que você descreveu."
        on_text(intro)
        page = (
            "export function Inicio() {\n"
            "  return (\n"
            "    <main className=\"p-6\">\n"
            f"      <h1 className=\"text-2xl font-semibold\">{json.dumps(pedido, ensure_ascii=False)[1:-1]}</h1>\n"
            "      <p>Página criada pelo assistente simulado.</p>\n"
            "    </main>\n"
            "  );\n"
            "}\n"
        )
        return LLMResult([
            {"type": "text", "text": intro},
            {"type": "tool_use", "id": "toolu_sim_1", "name": "write_file",
             "input": {"path": "client/src/pages/Inicio.tsx", "content": page}},
            {"type": "tool_use", "id": "toolu_sim_2", "name": "finish",
             "input": {"summary": "Criei a página inicial com o título que você pediu."}},
        ], "tool_use")


_override: LLM | None = None


def set_llm(llm: LLM | None) -> LLM | None:
    """Substitui o modelo (testes). Devolve o anterior; `None` volta ao padrão."""
    global _override
    previous, _override = _override, llm
    return previous


def get_llm(settings: Settings) -> LLM:
    if _override is not None:
        return _override
    if settings.simulate_integrations and not settings.llm_endpoint and settings.llm_provider == "databricks":
        return SimulatedLLM()
    return AnthropicLLM(settings)


def llm_available(settings: Settings) -> bool:
    if settings.simulate_integrations or _override is not None:
        return True
    if settings.llm_provider == "databricks":
        return bool(settings.llm_endpoint)
    return settings.anthropic_api_key is not None
