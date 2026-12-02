#!/usr/bin/env python3
# Web streaming for Meda-camera (Dual)
# Based on:
# http://picamera.readthedocs.io/en/latest/recipes2.html#web-streaming
# https://github.com/raspberrypi/picamera2-examples/blob/main/examples/mjpeg_server_2.py

import io
import logging
import socketserver
import threading
from http import server
from datetime import datetime
from time import sleep
import json

from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput
from libcamera import controls,Transform

use_w1_therm = True

ds18b20 = False
temp_log = []
stream_sessions = 0

if use_w1_therm:
    from w1thermsensor import W1ThermSensor
    try:
      ds18b20 = W1ThermSensor()
    except:
      ds18b20 = False

class StreamingOutput(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = threading.Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()

class StreamingHandler(server.BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(400)

    def do_GET(self):
        global stream_sessions, i1,i2
        if self.path == '/':
            content = b'Medaka camera API'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', len(content))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/temp/all':
            content = bytes(json.dumps(temp_log), 'utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'Application/json')
            self.send_header('Content-Length', len(content))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/temp/now':
            if ds18b20 is False:
              content = bytes('0', 'utf-8')
            else:
              content = bytes(temp_log[-1]['temp'], 'utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', len(content))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == '/stream_sessions/1':
            self.send_sessions(0)
        elif self.path == '/stream_sessions/2':
            self.send_sessions(1)
        elif self.path == '/stream1.mjpg':
            self.send_stream(0)
        elif self.path == '/stream2.mjpg':
            self.send_stream(1)
        else:
            self.send_error(404)
            self.end_headers()

    def send_sessions(self, i):
        content = bytes(str(camera[i].sessions), 'utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain')
        self.send_header('Content-Length', len(content))
        self.end_headers()
        self.wfile.write(content)
    def send_stream(self, i):
        self.send_response(200)
        self.send_header('Age', 0)
        self.send_header('Cache-Control', 'no-cache, private')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=FRAME')
        self.end_headers()
        camera[i].sessions += 1
        try:
            while True:
                with camera[i].output.condition:
                    camera[i].output.condition.wait()
                    frame = camera[i].output.frame
                self.wfile.write(b'--FRAME\r\n')
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', len(frame))
                self.end_headers()
                self.wfile.write(frame)
                self.wfile.write(b'\r\n')
        except Exception as e:
            camera[i].sessions -= 1
            logging.warning(
                'Removed streaming client %s: %s',
                self.client_address, str(e))

class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True

def temp_logger():
  while True:
    try:
      if ds18b20:
        data = "%.2f" % ds18b20.get_temperature()
        data_time = datetime.now().isoformat(timespec='seconds')
        temp_log.append({'time': data_time, 'temp': data})
        if 60 < len(temp_log):
          del temp_log[0]
      sleep(60)
    except:
      logging.warning("failed to get temperature. wait foe 1 second to try again.")
      sleep(1)

class CameraStreaming():
    def __init__(self, id = 0, af = False):
        self.sessions = 0;
        self.output = None;
        self.camera = Picamera2(id)
        self.output = StreamingOutput()
        config = self.camera.create_video_configuration(main={"size": (800, 600)}, raw={"size": (1640, 1232)})
        self.camera.configure(config)
        if af:
            self.camera.set_controls({"AfMode": controls.AfModeEnum.Continuous})
    def rotation(self, r):
        self.camera.rotation = r
    def start(self):
        self.camera.start_recording(MJPEGEncoder(), FileOutput(self.output))
    def stop(self):
        self.camera.stop_recording()

temp_logger = threading.Thread(target=temp_logger)
temp_logger.start()

camera = []
camera.append(CameraStreaming(id = 1, af=False))
camera[0].start()
camera.append(CameraStreaming(id = 0, af=True))
camera[1].start()
#camera.append(CameraStreaming(id = 1, af=False))

try:
    address = ('', 8000)
    server = StreamingServer(address, StreamingHandler)
    server.serve_forever()
finally:
    camera[0].stop()
    camera[1].stop()
