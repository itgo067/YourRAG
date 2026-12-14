import httpx
import config
import time
from typing import List
from config_service import config_service


class EmbeddingServiceError(RuntimeError):
    """Raised when the configured embedding provider cannot produce vectors."""


class EmbeddingService:
    def __init__(self):
        pass

    @property
    def api_url(self):
        return config_service.get_value("EMBEDDING_API_URL", config.API_URL)

    @property
    def api_key(self):
        return config_service.get_value("EMBEDDING_API_KEY", config.API_KEY)

    @property
    def model_name(self):
        return config_service.get_value("EMBEDDING_MODEL_NAME", config.MODEL_NAME)

    @property
    def headers(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @property
    def request_timeout(self):
        value = config_service.get_value(
            "EMBEDDING_REQUEST_TIMEOUT",
            str(config.EMBEDDING_REQUEST_TIMEOUT),
        )
        try:
            return max(1.0, float(value))
        except (TypeError, ValueError):
            return config.EMBEDDING_REQUEST_TIMEOUT

    def get_embeddings(self, texts: List[str], max_retries: int = 3) -> List[List[float]]:
        """Get embeddings for a list of text strings using OpenAI-compatible API or Google Gemini."""

        # Check for Google Gemini models (e.g., gemini-embedding-001)
        # Only if auto-routing is enabled
        if (
            config_service.is_embedding_auto_routing_enabled()
            and "gemini" in self.model_name.lower()
        ):
            return self._get_google_embeddings(texts, max_retries)

        payload = {
            "input": texts,
            "model": self.model_name
        }
        timeout = httpx.Timeout(self.request_timeout, connect=min(5.0, self.request_timeout))

        for attempt in range(max_retries):
            try:
                # Assuming config.API_URL is the full endpoint (e.g., .../v1/embeddings)
                response = httpx.post(
                    self.api_url,
                    headers=self.headers,
                    json=payload,
                    timeout=timeout,
                    trust_env=False,
                )
                response.raise_for_status()
                data = response.json()

                # Sort by index to ensure order matches input
                data["data"].sort(key=lambda x: x["index"])
                embeddings = [item["embedding"] for item in data["data"]]
                return embeddings

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 503 and attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # Exponential backoff
                    print(f"Server busy (503), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                print(f"HTTP error occurred: {e}")
                print(f"Response content: {e.response.text}")
                raise EmbeddingServiceError(
                    f"Embedding provider returned HTTP {e.response.status_code}: {e.response.text}"
                ) from e
            except httpx.TimeoutException as e:
                raise EmbeddingServiceError(
                    f"Embedding request timed out after {self.request_timeout:g}s. Check EMBEDDING_API_URL and network access."
                ) from e
            except httpx.TransportError as e:
                raise EmbeddingServiceError(
                    f"Cannot reach embedding service at {self.api_url}: {e}"
                ) from e
            except Exception as e:
                print(f"An error occurred: {e}")
                if isinstance(e, EmbeddingServiceError):
                    raise
                raise EmbeddingServiceError(f"Embedding request failed: {e}") from e

    def _get_google_embeddings(self, texts: List[str], max_retries: int = 3) -> List[List[float]]:
        """Get embeddings using Google Gemini API."""
        # Clean model name (remove 'models/' prefix if present)
        model_id = self.model_name.replace("models/", "")

        # Construct Google API URL
        # https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:batchEmbedContents"

        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        timeout = httpx.Timeout(self.request_timeout, connect=min(5.0, self.request_timeout))

        # Prepare batch request with multiple content parts
        # Google API expects {"requests": [{"content": {"parts": [{"text": "..."}]}}]}
        requests = [
            {
                "content": {
                    "parts": [{"text": text}]
                },
                "model": f"models/{model_id}"
            }
            for text in texts
        ]

        payload = {"requests": requests}

        for attempt in range(max_retries):
            try:
                response = httpx.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                    trust_env=False,
                )
                response.raise_for_status()
                data = response.json()

                if "embeddings" not in data:
                    raise ValueError(f"Invalid response from Google API: {data}")

                # Extract embeddings (Google returns them in order)
                embeddings = [item["values"] for item in data["embeddings"]]
                return embeddings

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 503 and attempt < max_retries - 1:
                    wait_time = 2 ** attempt
                    print(f"Google Server busy (503), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                print(f"Google HTTP error: {e}")
                print(f"Response content: {e.response.text}")
                raise EmbeddingServiceError(
                    f"Google embedding provider returned HTTP {e.response.status_code}: {e.response.text}"
                ) from e
            except httpx.TimeoutException as e:
                raise EmbeddingServiceError(
                    f"Google embedding request timed out after {self.request_timeout:g}s. Check EMBEDDING_API_URL and network access."
                ) from e
            except httpx.TransportError as e:
                raise EmbeddingServiceError(
                    f"Cannot reach Google embedding service: {e}"
                ) from e
            except Exception as e:
                print(f"Google Embedding error: {e}")
                if isinstance(e, EmbeddingServiceError):
                    raise
                raise EmbeddingServiceError(f"Google embedding request failed: {e}") from e

    def get_embedding(self, text: str) -> List[float]:
        """Get embedding for a single text string."""
        embeddings = self.get_embeddings([text])
        if embeddings:
            return embeddings[0]
        return []
