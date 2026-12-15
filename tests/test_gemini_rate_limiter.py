from unittest import TestCase
from unittest.mock import patch

from app.ai.gemini_rate_limiter import (
    call_with_retry_sync,
    is_retryable_error,
    retry_delay,
)


class HttpError(Exception):
    def __init__(self, status_code, message="erro"):
        super().__init__(message)
        self.status_code = status_code


class GeminiRateLimiterTests(TestCase):

    @patch("app.ai.gemini_rate_limiter.defer_requests")
    @patch("app.ai.gemini_rate_limiter.acquire_request_slot_sync")
    def test_503_retries_through_shared_limiter(
        self, acquire, defer
    ):
        attempts = {"count": 0}

        def operation():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise HttpError(503, "service unavailable")
            return "ok"

        result = call_with_retry_sync(operation)

        self.assertEqual(result, "ok")
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(acquire.call_count, 2)
        defer.assert_called_once_with(15.0)

    @patch("app.ai.gemini_rate_limiter.defer_requests")
    @patch("app.ai.gemini_rate_limiter.acquire_request_slot_sync")
    def test_429_uses_retry_delay(
        self, acquire, defer
    ):
        attempts = {"count": 0}

        def operation():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise HttpError(429, "quota exceeded")
            return "ok"

        result = call_with_retry_sync(operation)

        self.assertEqual(result, "ok")
        self.assertEqual(acquire.call_count, 2)
        defer.assert_called_once()

    def test_503_is_detected_from_google_sdk_error_text(self):
        error = RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
        self.assertTrue(is_retryable_error(error))
        self.assertEqual(retry_delay(error, 0), 15.0)
        self.assertEqual(retry_delay(error, 1), 30.0)
        self.assertEqual(retry_delay(error, 2), 60.0)

    @patch("app.ai.gemini_rate_limiter.defer_requests")
    @patch("app.ai.gemini_rate_limiter.acquire_request_slot_sync")
    def test_text_only_503_uses_shared_backoff(
        self, acquire, defer
    ):
        attempts = {"count": 0}

        def operation():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("503 UNAVAILABLE")
            return "ok"

        self.assertEqual(call_with_retry_sync(operation), "ok")
        self.assertEqual(acquire.call_count, 2)
        defer.assert_called_once_with(15.0)

    @patch("app.ai.gemini_rate_limiter.acquire_request_slot_sync")
    def test_non_retryable_error_is_not_retried(self, acquire):
        attempts = {"count": 0}

        def operation():
            attempts["count"] += 1
            raise HttpError(400, "bad request")

        with self.assertRaises(HttpError):
            call_with_retry_sync(operation)

        self.assertEqual(attempts["count"], 1)
        self.assertEqual(acquire.call_count, 1)

    @patch("app.ai.gemini_rate_limiter.defer_requests")
    @patch("app.ai.gemini_rate_limiter.acquire_request_slot_sync")
    def test_503_stops_after_maximum_attempts(
        self, acquire, defer
    ):
        def operation():
            raise HttpError(503, "service unavailable")

        with self.assertRaises(HttpError):
            call_with_retry_sync(operation)

        self.assertEqual(acquire.call_count, 4)
        self.assertEqual(defer.call_count, 3)
