"""Backend interface: the only contract between the editor and a compute engine."""

from .async_runner import AsyncEvalRunner, DebounceController
from .base import BackendBridge, normalize_param_value
from .mock_cpp_backend import MockCppBackend

__all__ = [
    "AsyncEvalRunner",
    "BackendBridge",
    "DebounceController",
    "MockCppBackend",
    "normalize_param_value",
]
