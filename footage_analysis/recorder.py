import queue
import shutil
import subprocess
import threading
from collections import deque

import cv2


def ffmpeg_exe():
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def even(value):
    return max(2, int(value) // 2 * 2)


def clip_size(frame_width, frame_height, max_width):
    width = even(min(max_width, frame_width))
    return width, even(frame_height * width / frame_width)


class ClipWriter:
    def __init__(self, path, size, fps, crf):
        self.path = path
        self.queue = queue.Queue(maxsize=256)
        self.process = subprocess.Popen(
            [
                ffmpeg_exe(), "-loglevel", "error", "-y",
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(path),
            ],
            stdin=subprocess.PIPE,
        )
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self):
        while (data := self.queue.get()) is not None:
            self.process.stdin.write(data)
        self.process.stdin.close()
        self.process.wait()

    def write(self, frame, copies):
        data = frame.tobytes()
        for _ in range(copies):
            self.queue.put(data)

    def close(self):
        self.queue.put(None)
        return self.thread


class Recorder:
    def __init__(self, settings, fps, frame_width, frame_height, path_for, on_finish):
        self.settings = settings
        self.fps = fps
        self.size = clip_size(frame_width, frame_height, settings["clip_width"])
        self.path_for = path_for
        self.on_finish = on_finish
        self.buffer = deque()
        self.writer = None
        self.clip_start = None
        self.written = 0
        self.hold_until = None
        self.event_ids = []
        self.pending = []

    @property
    def recording(self):
        return self.writer is not None

    def _resize(self, frame):
        if (frame.shape[1], frame.shape[0]) == self.size:
            return frame
        return cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)

    def _write(self, now, frame):
        target = round((now - self.clip_start) * self.fps) + 1
        copies = target - self.written
        if copies > 0:
            self.writer.write(frame, copies)
            self.written = target

    def start(self, now, event_id, label):
        self.hold_until = now + self.settings["post_roll_s"]
        if self.writer is not None:
            self.event_ids.append(event_id)
            return
        self.clip_start = self.buffer[0][0] if self.buffer else now
        path = self.path_for(self.clip_start, "clips", f"{label}.mp4")
        self.writer = ClipWriter(path, self.size, self.fps, self.settings["crf"])
        self.written = 0
        self.event_ids = [event_id]
        for buffered_time, buffered_frame in self.buffer:
            self._write(buffered_time, buffered_frame)
        self.buffer.clear()

    def hold(self, now):
        if self.writer is not None:
            self.hold_until = now + self.settings["post_roll_s"]

    def push(self, now, frame):
        frame = self._resize(frame)
        if self.writer is None:
            self.buffer.append((now, frame))
            while self.buffer and now - self.buffer[0][0] > self.settings["pre_roll_s"]:
                self.buffer.popleft()
            return
        self._write(now, frame)
        if now >= self.hold_until or now - self.clip_start >= self.settings["max_clip_s"]:
            self.finish()

    def finish(self):
        if self.writer is None:
            return
        self.pending = [thread for thread in self.pending if thread.is_alive()]
        self.pending.append(self.writer.close())
        self.on_finish(self.event_ids, str(self.writer.path), self.clip_start)
        self.writer = None
        self.event_ids = []

    def drain(self):
        self.finish()
        for thread in self.pending:
            thread.join()
        self.pending.clear()
