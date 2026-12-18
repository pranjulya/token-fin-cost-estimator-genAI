"""Unit tests for the tokenizer implementations."""

from __future__ import annotations

import pytest

from app.providers.tokenizers.openai_tokenizer import (
    HeuristicTokenCounter,
    OpenAITokenCounter,
    get_token_counter,
)


class TestHeuristic:
    def test_empty(self):
        assert HeuristicTokenCounter().count("any", "") == 0

    def test_roughly_four_chars(self):
        assert HeuristicTokenCounter().count("m", "hello") == 2  # (5+3)//4
        assert HeuristicTokenCounter().count("m", "a") == 1

    def test_unicode(self):
        assert HeuristicTokenCounter().count("m", "héllo→") > 0

    def test_long(self):
        assert HeuristicTokenCounter().count("m", "x" * 4000) == 1000


class TestOpenAI:
    @pytest.mark.tiktoken
    def test_known_model(self):
        # gpt-4o uses o200k_base; "hello world" is a small positive count.
        count = OpenAITokenCounter().count("gpt-4o", "hello world")
        assert isinstance(count, int)
        assert count > 0

    def test_unknown_model_raises(self):
        with pytest.raises(ValueError):
            OpenAITokenCounter().count("definitely-not-a-real-model-xyz", "hi")


class TestRegistry:
    @pytest.mark.tiktoken
    def test_known_model_prefers_tiktoken(self):
        tc = get_token_counter("gpt-4o")
        assert isinstance(tc, OpenAITokenCounter)

    def test_unknown_model_falls_back(self):
        tc = get_token_counter("custom-llama-9000")
        assert isinstance(tc, HeuristicTokenCounter)


class TestModelTokenCounter:
    """ModelTokenCounter picks the tokenizer per call, from the request's model."""

    @pytest.mark.tiktoken
    def test_known_model_uses_tiktoken(self):
        import tiktoken

        from app.providers.tokenizers.openai_tokenizer import ModelTokenCounter

        text = "Analyze quarterly cloud spend and generate executive summary."
        expected = len(tiktoken.encoding_for_model("gpt-4o").encode(text))
        assert ModelTokenCounter().count("gpt-4o", text) == expected

    def test_unknown_model_uses_heuristic(self):
        from app.providers.tokenizers.openai_tokenizer import ModelTokenCounter

        assert ModelTokenCounter().count("custom-llama-9000", "hello") == 2

    def test_empty_text_is_zero(self):
        from app.providers.tokenizers.openai_tokenizer import ModelTokenCounter

        assert ModelTokenCounter().count("gpt-4o", "") == 0

    def test_offline_falls_back_and_backs_off(self, monkeypatch):
        """If tiktoken cannot download its encoding file (offline laptop, locked-down
        container), the estimate still works with the heuristic, and the download
        is not retried on every request."""
        from app.providers.tokenizers import openai_tokenizer as mod

        calls = {"n": 0}

        def boom(model):
            calls["n"] += 1
            raise OSError("network unreachable")

        monkeypatch.setattr(mod.tiktoken, "encoding_for_model", boom)
        now = {"t": 1000.0}
        counter = mod.ModelTokenCounter(retry_after_seconds=60, clock=lambda: now["t"])

        assert counter.count("gpt-4o", "hello") == 2
        assert counter.count("gpt-4o", "hello") == 2
        assert calls["n"] == 1  # second call skipped the download attempt
        now["t"] += 61
        counter.count("gpt-4o", "hello")
        assert calls["n"] == 2  # retried after the back-off window
