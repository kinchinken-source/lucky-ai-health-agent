"""An operator backup must restart immediately despite old TCP connections."""
import socket
import pytest
from backend.release.controller import require_free_port

def test_closed_connection_does_not_block_restart_but_live_service_does():
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        server.bind(('127.0.0.1',0));port=server.getsockname()[1];server.listen()
        with pytest.raises(ValueError,match='already occupied'):require_free_port(port)
        with socket.create_connection(('127.0.0.1',port)) as client:
            conn,_=server.accept()
            # Active close leaves the server end in TIME_WAIT on this port.
            conn.shutdown(socket.SHUT_WR);assert client.recv(1)==b'';conn.close()
    require_free_port(port)
