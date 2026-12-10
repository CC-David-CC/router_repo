"""Cancel an upstream HTTP request when a Linux pool gateway loses its caller."""
import select
import socket
from contextlib import contextmanager
from threading import Event, Thread


@contextmanager
def cancel_on_disconnect(client, upstream):
    """Watch the caller even while the relay is waiting for upstream headers."""
    closed = Event()
    wake, signal = socket.socketpair()
    poller = select.poll()
    poller.register(client, select.POLLRDHUP | select.POLLHUP | select.POLLERR)
    poller.register(wake, select.POLLIN)

    def watch():
        ready = dict(poller.poll())
        if wake.fileno() in ready:
            return
        closed.set()
        try:
            upstream.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    monitor = Thread(target=watch, daemon=True)
    monitor.start()
    try:
        yield closed
    finally:
        signal.sendall(b"1")
        monitor.join()
        wake.close()
        signal.close()
