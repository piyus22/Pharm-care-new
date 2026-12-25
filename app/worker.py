"""Gunicorn's threaded worker, with a limit on how long a client may dawdle.

A thread waits for as long as a client takes to finish its request's first
lines. Forty connections that sent half a request each stopped the whole site.
Hosts such as Cloud Run take requests in before passing them on; run without
one, the app needs this itself.
"""

from __future__ import annotations

import contextlib
import socket
import threading

from gunicorn.workers.gthread import ThreadWorker

#: Seconds for a request's first lines to arrive.
HEAD_SECONDS = 15
#: Seconds one read or write may stall, in an upload or a page.
STALL_SECONDS = 60


class PatientWorker(ThreadWorker):
    def handle(self, conn):
        conn.sock.settimeout(STALL_SECONDS)

        def hang_up():
            with contextlib.suppress(OSError):
                conn.sock.shutdown(socket.SHUT_RDWR)

        conn.deadline = threading.Timer(HEAD_SECONDS, hang_up)
        conn.deadline.daemon = True
        conn.deadline.start()
        try:
            return super().handle(conn)
        finally:
            conn.deadline.cancel()

    def handle_request(self, req, conn):
        conn.deadline.cancel()  # the first lines are in
        return super().handle_request(req, conn)
