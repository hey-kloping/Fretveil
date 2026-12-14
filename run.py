"""Fretveil server entry point. Only local connections are accepted."""
import argparse
import socket

import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--native', action='store_true', help='Emit the listening URL for the Mac window')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    from studio.server import app
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', args.port))
        except OSError:
            if not args.native:
                raise
            sock.bind(('127.0.0.1', 0))
        sock.listen(128)
        print('http://127.0.0.1:%d/' % sock.getsockname()[1], flush=True)
        uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False)).run(sockets=[sock])


if __name__ == '__main__':
    main()
