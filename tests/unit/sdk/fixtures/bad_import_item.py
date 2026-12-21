"""A Block whose module imports a network library: forbidden for Blocks, allowed for external items."""
import socket  # noqa: F401

from tests.unit.sdk.fixtures.bad_items import _Identity


class ImportsSocket(_Identity):
    id = "imports_socket"


class ExternalImportsSocket(_Identity):
    id = "external_imports_socket"
    trust = "external"
