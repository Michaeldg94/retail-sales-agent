"""A scripted stand-in for the model, so the agents can be tested without spending a cent.

The real model decides which tool to call. Here the decisions are written in advance: a list
of steps, each either a set of tool calls or a final text.
"""

from __future__ import annotations

from types import SimpleNamespace


def step_tools(*calls: tuple[str, dict]) -> dict:
    return {"tools": list(calls)}


def step_text(text: str) -> dict:
    return {"text": text}


class FakeAnthropic:
    """Looks like anthropic.Anthropic() for the one call the hand-written agent makes."""

    def __init__(self, script: list[dict]) -> None:
        self.script = list(script)
        self.requests: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        step = self.script.pop(0)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        if "tools" in step:
            content = [SimpleNamespace(type="tool_use", id=f"call_{len(self.requests)}_{i}", name=name, input=arguments)
                       for i, (name, arguments) in enumerate(step["tools"])]
            return SimpleNamespace(content=content, stop_reason="tool_use", usage=usage)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=step["text"])],
                               stop_reason="end_turn", usage=usage)


class FakeChatModel:
    """Looks like a LangChain chat model for the one call the LangGraph agent makes."""

    def __init__(self, script: list[dict]) -> None:
        self.script = list(script)
        self.seen: list[list] = []

    def invoke(self, messages):
        from langchain_core.messages import AIMessage
        self.seen.append(list(messages))
        step = self.script.pop(0)
        usage = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
        if "tools" in step:
            calls = [{"name": name, "args": arguments, "id": f"call_{len(self.seen)}_{i}", "type": "tool_call"}
                     for i, (name, arguments) in enumerate(step["tools"])]
            return AIMessage(content="", tool_calls=calls, usage_metadata=usage)
        return AIMessage(content=step["text"], usage_metadata=usage)
