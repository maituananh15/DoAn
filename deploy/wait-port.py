#!/usr/bin/python3
import argparse
import math
import socket
import sys
import time


def main():
    parser = argparse.ArgumentParser(description='Wait for a TCP port to accept connections.')
    parser.add_argument('host')
    parser.add_argument('port', type=int)
    parser.add_argument('timeout_s', type=float)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('PORT must be between 1 and 65535')
    if not math.isfinite(args.timeout_s) or args.timeout_s <= 0:
        parser.error('TIMEOUT_S must be positive and finite')

    deadline = time.monotonic() + args.timeout_s
    reason = 'connection not established'
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            with socket.create_connection((args.host, args.port), timeout=min(2, remaining)):
                return 0
        except OSError as exc:
            reason = str(exc)
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    print(f'Timeout after {args.timeout_s:g}s waiting for {args.host}:{args.port}: {reason}',
          file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
