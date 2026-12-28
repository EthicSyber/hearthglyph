"""For tests of a :class:`~hearthglyph.term.link.Link` whose clock they move themselves.

A packet from one socket to another on the same computer takes a moment of real time, and on a busy
one several of a test's quick frames could go by first: to the link that's a slow, uneven line. So
here a frame waits until everything sent has arrived, and only the test's own clock counts."""
from __future__ import annotations

import select
import socket
import time

PATIENCE = 2.0                                       # real seconds: what hasn't come by then is lost


class Loopback:
    """One end's socket, and what's waiting to be read from it. ``other`` is the end it hears from."""

    def __init__(self, sock: socket.socket):
        self.sock, self.other, self.port = sock, None, sock.getsockname()[1]
        self.sent = self.arrived = 0
        self.waiting: list[tuple[bytes, tuple]] = []

    def send(self, packet):
        self.sock.send(packet)
        self.sent += 1

    def sendto(self, packet, to):
        self.sock.sendto(packet, to)
        self.sent += 1

    def recvfrom(self, size):
        """The next packet, once all the other end has sent is here (and whatever else has come)."""
        end = time.monotonic() + PATIENCE
        while True:
            try:
                packet, who = self.sock.recvfrom(size)
            except BlockingIOError:
                if self.arrived >= self.other.sent:
                    break
                if not select.select([self.sock], [], [], max(0.0, end - time.monotonic()))[0]:
                    self.arrived = self.other.sent
                    break
            else:
                self.waiting.append((packet, who))
                self.arrived += who[1] == self.other.port
        if not self.waiting:
            raise BlockingIOError
        return self.waiting.pop(0)

    def close(self):
        self.sock.close()


def joined(host, guest):
    """Have these two links, just made, hear each other without delay. Returns both."""
    ends = [Loopback(link._sock) for link in (host, guest)]
    ends[0].other, ends[1].other = ends[1], ends[0]
    host._sock, guest._sock = ends
    return host, guest
