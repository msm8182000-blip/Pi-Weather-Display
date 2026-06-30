"""
data/lightning.py — Blitzortung WebSocket lightning strike feed.

Connects to a randomly selected Blitzortung WebSocket server, receives
LZ77-compressed JSON strike packets, filters to our map extent, and
pushes validated strikes into BoardState.
"""

import json
import random
import ssl
import time
import traceback

from .. import config
from ..state import BoardState


# ── LZ77 decompressor (ported from homeassistant-blitzortung) ─────────────────

def _lz77_decode(b: str) -> str:
    e = {}
    d = list(b)
    c = d[0]
    f = c
    g = [c]
    h = 256
    o = h
    for i in range(1, len(d)):
        a = ord(d[i])
        a = d[i] if h > a else e.get(a, f + c)
        g.append(a)
        c = a[0]
        e[o] = f + c
        o += 1
        f = a
    return "".join(g)


# ── WebSocket loop (runs in daemon thread) ────────────────────────────────────

def lightning_loop(state: BoardState):
    """Continuously receive lightning strikes from Blitzortung.org WebSocket."""
    try:
        import websocket as _ws
    except ImportError:
        msg = "websocket-client not installed → pip install websocket-client"
        state.fail_lightning(msg)
        print(f"[lightning] {msg}")
        return

    while True:   # outer crash recovery
        try:
            while True:
                host = random.choice(config.LIGHTNING_HOSTS)
                url  = f"wss://{host}.blitzortung.org:443/"

                # ── Connect ────────────────────────────────────────────────────
                try:
                    ws = _ws.create_connection(
                        url, timeout=15,
                        sslopt=config.LIGHTNING_SSL_OPT,
                    )
                except Exception as exc:
                    print(f"[lightning] connect failed ({url}): {exc}")
                    state.log_lightning_conn(url, ok=False, error=str(exc))
                    state.fail_lightning(str(exc))
                    time.sleep(10)
                    continue

                state.log_lightning_conn(url, ok=True)
                print(f"[lightning] connected → {url}")
                with state.lock:
                    state.lightning_error = None

                # ── Handshake ──────────────────────────────────────────────────
                try:
                    ws.send('{"a": 111}')
                except Exception as exc:
                    print(f"[lightning] handshake failed: {exc}")
                    state.fail_lightning(str(exc))
                    try:
                        ws.close()
                    except Exception:
                        pass
                    time.sleep(10)
                    continue

                ws.settimeout(config.LIGHTNING_RECV_TIMEOUT)

                # ── Receive loop ───────────────────────────────────────────────
                try:
                    while True:
                        try:
                            msg = ws.recv()
                        except _ws.WebSocketTimeoutException:
                            print(f"[lightning] {config.LIGHTNING_RECV_TIMEOUT}s "
                                  "silence — reconnecting")
                            break
                        except _ws.WebSocketConnectionClosedException:
                            print("[lightning] server closed — reconnecting")
                            break
                        except Exception as exc:
                            print(f"[lightning] recv error: {exc}")
                            state.fail_lightning(str(exc))
                            break

                        if not msg:
                            continue

                        now_recv = time.time()
                        state.lightning_last_recv  = now_recv
                        state.lightning_msgs_total += 1
                        _raw = (repr(msg[:200]) if isinstance(msg, str)
                                else repr(msg[:200].decode("latin-1", errors="replace")))
                        state.lightning_raw_sample = (now_recv, _raw)

                        # ── Decode ─────────────────────────────────────────────
                        d = None
                        try:
                            d = json.loads(_lz77_decode(msg))
                        except Exception as dec_exc:
                            try:
                                txt = msg if isinstance(msg, str) else msg.decode("utf-8")
                                d   = json.loads(txt)
                            except Exception as fb_exc:
                                err = f"lz77={dec_exc!r}  json={fb_exc!r}"
                                state.lightning_decode_errors.append(
                                    (now_recv, err, _raw)
                                )
                                if len(state.lightning_decode_errors) > 5:
                                    del state.lightning_decode_errors[:-5]
                                continue

                        if not isinstance(d, dict):
                            continue

                        state.lightning_msgs_decoded += 1

                        # ── Validate ───────────────────────────────────────────
                        lat = d.get("lat")
                        lon = d.get("lon")
                        t   = d.get("time")
                        if None in (lat, lon, t):
                            continue

                        try:
                            lat = float(lat)
                            lon = float(lon)
                            t   = float(t)
                        except (TypeError, ValueError):
                            continue

                        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                            continue

                        # Filter to map extent + small buffer
                        if not (config.LAT_S - 3 <= lat <= config.LAT_N + 3 and
                                config.LON_W - 3 <= lon <= config.LON_E + 3):
                            continue

                        # Normalise timestamp to seconds
                        if t > 1e15:
                            ts = t / 1e9
                        elif t > 1e12:
                            ts = t / 1e3
                        else:
                            ts = t

                        if abs(ts - time.time()) > 3600:
                            continue

                        state.add_strike(ts, lat, lon)
                        state.lightning_msgs_accepted += 1

                except Exception as exc:
                    print(f"[lightning] loop error: {exc}")
                    state.fail_lightning(str(exc))

                try:
                    ws.close()
                except Exception:
                    pass

                time.sleep(5)

        except Exception as exc:
            print(f"[lightning] unexpected crash — restarting in 30 s: {exc}\n"
                  + traceback.format_exc())
            time.sleep(30)
