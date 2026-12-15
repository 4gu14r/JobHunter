from __future__ import annotations

import os
import unittest
from unittest.mock import Mock, patch

from app.ai.gemini import GeminiClient


class GeminiClientLimiterIntegrationTests(unittest.TestCase):
    @patch("app.ai.gemini.call_with_retry_sync")
    @patch("app.ai.gemini.genai.Client")
    def test_generate_text_uses_shared_retry_limiter(self, client_factory, retry_call):
        response = Mock()
        response.text = "resultado"
        client = Mock()
        client.models.generate_content.return_value = response
        client_factory.return_value = client
        retry_call.side_effect = lambda operation: operation()

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            agent = GeminiClient()
            result = agent.generate_text("Analise esta vaga.")

        self.assertEqual(result, "resultado")
        retry_call.assert_called_once()
        client.models.generate_content.assert_called_once_with(
            model=agent.model,
            contents="Analise esta vaga.",
        )


if __name__ == "__main__":
    unittest.main()
