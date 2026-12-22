"""A2A authentication and cloudpickle-safe RemoteA2aAgent wrapper for Agent Engine deployment."""

import subprocess

from a2a.client import ClientConfig, ClientFactory
from a2a.types import TransportProtocol
import google.auth
import google.auth.transport.requests
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
import httpx


from .config import _configure_runtime_mtls


class _DynamicGoogleCloudBearerAuth(httpx.Auth):
    """Dynamically attaches a fresh Google Cloud Bearer token to every A2A HTTP request."""

    def auth_flow(self, request: httpx.Request):
        _configure_runtime_mtls()
        token = None
        try:
            creds, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            creds.refresh(google.auth.transport.requests.Request())
            token = creds.token
        except Exception:
            try:
                token = subprocess.check_output(
                    ["gcloud", "auth", "print-access-token"],
                    text=True,
                    timeout=10,
                ).strip()
            except Exception:
                token = None

        if token:
            request.headers["Authorization"] = f"Bearer {token}"
        yield request


class DeployableRemoteA2aAgent(RemoteA2aAgent):
    """Subclass of RemoteA2aAgent that lazily initializes its authenticated httpx.AsyncClient
    and ClientFactory at runtime so cloudpickle can serialize the agent for Agent Engine deployment."""

    def _init_lazy_a2a_client(self) -> None:
        client = httpx.AsyncClient(
            auth=_DynamicGoogleCloudBearerAuth(),
            timeout=self._timeout,
        )
        self._httpx_client = client
        self._httpx_client_needs_cleanup = False
        self._a2a_client_factory = ClientFactory(
            config=ClientConfig(
                streaming=False,
                httpx_client=client,
                supported_transports=[
                    TransportProtocol.http_json,
                    TransportProtocol.jsonrpc,
                ],
            )
        )

    async def _ensure_httpx_client(self) -> httpx.AsyncClient:
        if self._httpx_client is None or self._a2a_client_factory is None:
            self._init_lazy_a2a_client()
        return self._httpx_client

    def __getstate__(self):
        state = self.__dict__.copy()
        state["_httpx_client"] = None
        state["_a2a_client_factory"] = None
        return state

    def __setstate__(self, state):
        self.__dict__.update(state)
