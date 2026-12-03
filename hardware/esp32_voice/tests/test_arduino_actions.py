"""Check firmware selection without running Arduino or accessing USB."""
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

class ArduinoActionsTest(unittest.TestCase):
    def run_action(self, action, pairing=True):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            # Run a copy so compile actions cannot touch credentials or real USB.
            voice = directory/'voice'
            voice.mkdir()
            shutil.copyfile(ROOT/'arduino.sh', voice/'arduino.sh')
            (voice/'.venv/bin').mkdir(parents=True)
            python = voice/'.venv/bin/python'
            python.write_text('#!/bin/sh\nprintf "prepare-cwd:%s\\n" "$PWD"\nprintf "%s\\n" "$@"\n')
            python.chmod(0o755)
            if pairing:
                (voice/'Emily').mkdir()
                (voice/'Emily/pairing.h').touch()
            for name, body in {
                'arduino': '#!/bin/sh\nprintf "%s\\n" "$@"\n',
                'systemctl': '#!/bin/sh\nexit 3\n',
                'fuser': '#!/bin/sh\nexit 1\n',
            }.items():
                p = directory/name
                p.write_text(body)
                p.chmod(0o755)
            env = dict(os.environ, ARDUINO_CLI=str(directory/'arduino'),
                       PATH=tmp+os.pathsep+os.environ['PATH'])
            result = subprocess.run(['bash', str(voice/'arduino.sh'), action,
                                     '/dev/test-robot'],env=env,capture_output=True,text=True,check=True)
            return result.stdout.replace(str(voice), str(ROOT)).splitlines()

    def test_upload_check_selects_diagnostic_binary_and_sketch(self):
        args = self.run_action('upload-check')
        self.assertEqual(args[args.index('--input-dir')+1],str(ROOT/'build-check'))
        self.assertEqual(args[-1],str(ROOT/'Hardware_Check'))
        self.assertEqual(args[args.index('--port')+1],'/dev/test-robot')

    def test_upload_keeps_original_usb_firmware(self):
        args = self.run_action('upload')
        self.assertEqual(args[args.index('--input-dir')+1],str(ROOT/'build'))
        self.assertEqual(args[-1],str(ROOT/'Astrobot_Voice'))

    def test_compile_check_uses_matching_build_directory(self):
        args = self.run_action('compile-check')
        self.assertEqual(args[args.index('--build-path')+1],str(ROOT/'build-check'))
        self.assertEqual(args[-1],str(ROOT/'Hardware_Check'))

    def test_compile_emily_prepares_matching_sketch_and_build(self):
        args = self.run_action('compile-emily')
        self.assertIn('prepare-cwd:'+str(ROOT), args)
        code = args[args.index('-c')+1]
        self.assertIn("prepare_wss(sketch='Emily')", code)
        self.assertLess(args.index('-c'), args.index('compile'))
        self.assertEqual(args[args.index('--build-path')+1], str(ROOT/'.runtime/build-emily'))
        self.assertEqual(args[-1], str(ROOT/'Emily'))

    def test_upload_emily_uses_matching_binary_sketch_and_port(self):
        args = self.run_action('upload-emily')
        self.assertEqual(args[0], 'upload')
        self.assertEqual(args[args.index('--input-dir')+1], str(ROOT/'.runtime/build-emily'))
        self.assertEqual(args[-1], str(ROOT/'Emily'))
        self.assertEqual(args[args.index('--port')+1], '/dev/test-robot')

    def test_upload_emily_requires_prepared_header(self):
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.run_action('upload-emily', pairing=False)
        self.assertEqual(caught.exception.returncode, 1)
        self.assertIn('compile-emily', caught.exception.stdout)


class EmilyMicResumeTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'), 'Cần g++ để kiểm tra host')
    def test_local_audio_completed_during_slow_socket_loop_is_flushed(self):
        # Execute the real coordinator with hardware stubs. No Arduino build,
        # pairing header, credentials, network, or USB are used by this test.
        link_tick = (ROOT/'Emily/link.h').read_text().split(
            'inline void linkTick(uint32_t now)', 1)[1]
        harness = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <string>
using String = std::string;
constexpr int WL_CONNECTED = 3;
constexpr uint32_t AUDIO_WINDOW = 262144;
constexpr char DEVICE_TOKEN[] = "host-fixture", ROOT_CA[] = "host-fixture";
struct { int status() { return WL_CONNECTED; } } WiFi;
struct { void println(const char*) {} } Serial;
struct Value { template<class T> Value& operator=(T) { return *this; } };
struct JsonDocument { Value value; Value& operator[](const char*) { return value; } };
struct AudioStatus {
  bool active = false, complete = false, failed = false;
  uint32_t turn = 0, consumed = 0, total = 0, lastData = 0;
  bool ended = false;
};
bool serverReady = true, localActive = true, networkActive = false;
bool finishLocalInSocketLoop = true;
uint32_t playbackGeneration = 1, flushes = 0, sends = 0;
uint32_t millis() { return 1000; }
uint32_t esp_random() { return 1; }
void micFlush() { ++flushes; }
bool audioNetworkActive() { return networkActive; }
bool audioLocalActive() { return localActive; }
uint32_t audioPlaybackGeneration() { return playbackGeneration; }
AudioStatus audioStatus() { return {}; }
namespace emily_link {
bool started = true, connected = true, micOn = true, sendingMic = true;
uint32_t connectedAt = 0, lastReceive = 1000, lastPing = 1000;
uint32_t reported = 0, lastProgress = 0, micAudioGeneration = 0;
String authHeaders, session;
void reset() {}
void event() {}
bool sendControl(const char*) { return true; }
bool sendJSON(JsonDocument&) { return true; }
void sendMicrophone() { ++sends; }
struct Socket {
  void loop() { if (finishLocalInSocketLoop) localActive = false; }
  void disconnect() {}
  template<class... T> void beginSslWithCA(T...) {}
  void setExtraHeaders(const char*) {}
  template<class T> void onEvent(T) {}
  void setReconnectInterval(uint32_t) {}
  void enableHeartbeat(int, int, int) {}
} ws;
}
'''
        checks = r'''
int main() {
  linkTick(1000); // A beep started AND finished since the preceding loop.
  assert(flushes == 1 && sends == 1);
  linkTick(1000); // The same source must not keep discarding fresh speech.
  assert(flushes == 1 && sends == 2);
  ++playbackGeneration;
  linkTick(1000);
  assert(flushes == 2 && sends == 3);
  finishLocalInSocketLoop = false;
  localActive = true;
  linkTick(1000);
  assert(flushes == 3 && sends == 3);
  localActive = false;
  linkTick(1000);
  assert(flushes == 4 && sends == 4);
  networkActive = true;
  linkTick(1000);
  assert(flushes == 5 && sends == 4);
  networkActive = false;
  linkTick(1000);
  assert(flushes == 6 && sends == 5);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source, executable = Path(tmp)/'mic_resume.cpp', Path(tmp)/'mic_resume'
            source.write_text(harness + 'inline void linkTick(uint32_t now)' +
                              link_tick + checks)
            build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra',
                                    '-o', str(executable), str(source)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


class EmilyDisplayPriorityTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'), 'Cần g++ để kiểm tra host')
    def test_no_wifi_placeholder_does_not_cover_pair_code_or_volume(self):
        render = (ROOT/'Emily/display.h').read_text().split(
            'inline void displayRender(', 1)[1]
        harness = r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>
enum class NetError { None, E1, E2, E3, E4, E5 };
enum class Screen { NoWifi, Qr1, Qr2, Hidden };
enum class FaceState { Idle };
constexpr int u8g2_font_6x12_tf = 0, u8g2_font_logisoso24_tf = 1;
std::vector<std::string> lines;
namespace emily_display {
uint32_t lastDraw = 0, volumeAt = 100, pairErrorAt = 0;
bool volumeVisible = true, pairVisible = false, pairError = false;
char pairCode[] = "000000";
struct Canvas {
  void clearBuffer() { lines.clear(); }
  void setDrawColor(int) {}
  void setFont(int) {}
  void drawBox(int,int,int,int) {}
  void drawFrame(int,int,int,int) {}
  void drawDisc(int,int,int) {}
  void sendBuffer() {}
} oled;
void center(const char* text, int) { lines.emplace_back(text); }
void drawQR(Screen, const char*) { lines.emplace_back("QR"); }
}
bool displayPairVisible(uint32_t) { return emily_display::pairVisible; }
void drawFace(emily_display::Canvas&, FaceState, uint32_t, uint16_t, uint16_t) {}
'''
        checks = r'''
void render(uint32_t now, Screen screen, NetError error = NetError::None) {
  displayRender(now, error, screen, "", false, FaceState::Idle, 6, 0, 0);
}
int main() {
  render(100, Screen::NoWifi);
  assert(!lines.empty() && lines.front() == "AM LUONG 6");
  emily_display::pairVisible = true;
  render(200, Screen::NoWifi);
  assert(!lines.empty() && lines.front() == "LIEN KET");
  render(300, Screen::Qr2);
  assert(!lines.empty() && lines.front() == "QR");
  render(400, Screen::Qr2, NetError::E2);
  assert(!lines.empty() && lines.front() == "E2");
  emily_display::pairVisible = emily_display::volumeVisible = false;
  render(500, Screen::NoWifi);
  assert(!lines.empty() && lines.front() == "CHUA CO WIFI");
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source, executable = Path(tmp)/'display.cpp', Path(tmp)/'display'
            source.write_text(harness + 'inline void displayRender(' + render + checks)
            build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra',
                                    '-o', str(executable), str(source)],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
