import os
from pathlib import Path
import socket
import struct
import time

MANAGER = "zwlr_foreign_toplevel_manager_v1"
INT = struct.Struct("=I")
HEADER = struct.Struct("=II")
STATE_NAMES = {0: "maximized", 1: "minimized", 2: "active", 3: "fullscreen"}


def integer(value):
    return INT.pack(value)


def integer_at(data, offset=0):
    return INT.unpack_from(data, offset)[0]


def string(value):
    data = value.encode() + b"\0"
    return integer(len(data)) + data + bytes(-len(data) % 4)


def read_string(data, offset=0):
    size = integer_at(data, offset)
    return data[offset + 4:offset + 3 + size].decode(), offset + 4 + (size + 3) // 4 * 4


class WaylandWindows:
    def __init__(self):
        runtime = Path(os.environ["XDG_RUNTIME_DIR"])
        address = runtime / os.environ.get("WAYLAND_DISPLAY", "wayland-0")
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(2)
        self.socket.connect(str(address))
        self.buffer = b""
        self.next_id = 3
        self.globals = {}
        self.windows = {}
        self.manager = None
        self.send(1, 1, integer(2))
        self.sync()
        self.manager = self.bind(MANAGER, 2)
        self.seat = self.bind("wl_seat", 1)
        self.sync()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.socket.close()

    def allocate(self):
        object_id = self.next_id
        self.next_id += 1
        return object_id

    def send(self, object_id, opcode, body=b""):
        size = HEADER.size + len(body)
        self.socket.sendall(HEADER.pack(object_id, size << 16 | opcode) + body)

    def bind(self, interface, requested):
        name, version = self.globals[interface]
        bound = self.allocate()
        self.send(2, 0, integer(name) + string(interface) + integer(min(version, requested)) + integer(bound))
        return bound

    def read(self, length):
        while len(self.buffer) < length:
            chunk = self.socket.recv(16384)
            if not chunk:
                raise ConnectionError("Wayland client disconnected")
            self.buffer += chunk
        data, self.buffer = self.buffer[:length], self.buffer[length:]
        return data

    def sync(self):
        callback = self.allocate()
        self.send(1, 0, integer(callback))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            object_id, packed = HEADER.unpack(self.read(HEADER.size))
            size, opcode = packed >> 16, packed & 65535
            body = self.read(size - HEADER.size)
            if object_id == callback and opcode == 0:
                return
            self.handle_event(object_id, opcode, body)
        raise TimeoutError("Wayland did not complete the round trip")

    def handle_event(self, object_id, opcode, body):
        if object_id == 1 and opcode == 0:
            message, _ = read_string(body, 8)
            raise RuntimeError(f"Wayland: {message}")
        if object_id == 2 and opcode == 0:
            interface, offset = read_string(body, 4)
            self.globals[interface] = (integer_at(body), integer_at(body, offset))
        elif object_id == self.manager and opcode == 0:
            self.windows[integer_at(body)] = {}
        elif object_id in self.windows:
            window = self.windows[object_id]
            if opcode in (0, 1):
                window["title" if opcode == 0 else "app_id"] = read_string(body)[0]
            elif opcode == 4:
                length = integer_at(body)
                window["states"] = [
                    STATE_NAMES.get(value, str(value))
                    for (value,) in INT.iter_unpack(body[4:4 + length])
                ]
            elif opcode == 6:
                del self.windows[object_id]

    def activate_fullscreen(self, object_id):
        self.send(object_id, 3)  # unset_minimized
        self.send(object_id, 8, integer(0))  # set_fullscreen, compositor chooses the output
        self.send(object_id, 4, integer(self.seat))
        self.sync()

    def close_windows(self, object_ids):
        for object_id in object_ids:
            self.send(object_id, 5)
        self.sync()

