"""Exercise the actual safety policy from the flashable firmware with inert sensors."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/main.cpp"


class SafetyObstaclePolicyTests(unittest.TestCase):
    def test_forward_backward_motor_polarity_is_reversed(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("g++ unavailable")
        source = SOURCE.read_text()
        motion = source[source.index("enum MotionState"):source.index("struct SensorData")]
        polarity = source[source.index("bool motorAIn1High("):source.index("bool startMotion(")]
        probe = "#include <cassert>\n#include <cstdint>\n" + motion + polarity + r'''
int main(){
  assert(!motorAIn1High(FORWARD)&&!motorBIn3High(FORWARD));
  assert(motorAIn1High(BACKWARD)&&motorBIn3High(BACKWARD));
  assert(!motorAIn1High(TURN_LEFT)&&motorBIn3High(TURN_LEFT));
  assert(motorAIn1High(TURN_RIGHT)&&!motorBIn3High(TURN_RIGHT));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / "probe.cpp"
            executable = Path(folder) / "probe"
            cpp.write_text(probe)
            subprocess.run([compiler, "-std=c++17", str(cpp), "-o", str(executable)],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, capture_output=True, text=True)

    def test_motion_lease_expires_even_across_millis_rollover(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("g++ unavailable")
        source = SOURCE.read_text()
        motion = source[source.index("enum MotionState"):source.index("struct SensorData")]
        lease = source[source.index("bool motionLeaseExpired("):source.index("bool obstacleFor(")]
        probe = "#include <cassert>\n#include <cstdint>\n" + motion + lease + r'''
int main(){
  currentMotion=FORWARD;motionLeaseStartMs=100;motionLeaseMs=900;
  assert(!motionLeaseExpired(999));assert(motionLeaseExpired(1000));
  motionLeaseStartMs=0xfffffff0u;motionLeaseMs=100;
  assert(!motionLeaseExpired(0x20u));assert(motionLeaseExpired(0x60u));
  currentMotion=STOPPED;assert(!motionLeaseExpired(0x80u));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / "probe.cpp"
            executable = Path(folder) / "probe"
            cpp.write_text(probe)
            subprocess.run([compiler, "-std=c++17", str(cpp), "-o", str(executable)],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, capture_output=True, text=True)

    def test_directional_stop_and_echo_loss(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("g++ unavailable")
        source = SOURCE.read_text()
        constants = source[source.index("constexpr float SAFE_DISTANCE_CM"):source.index("WebServer server")]
        motion = source[source.index("enum MotionState"):source.index("MotionState currentMotion")]
        sonar = source[source.index("struct SonarState {"):source.index("unsigned long lastSensorReadTime")]
        policy = source[source.index("bool obstacleFor("):source.index("bool startMotion(")]
        update = source[source.index("void updateSonar("):source.index("void safetyTaskCore0(")]
        probe = r'''
#include <cassert>
#include <cstdint>
unsigned long clockMs=0;
unsigned long millis(){return clockMs;}
''' + constants + motion + sonar + policy + update + r'''
void ping(unsigned index,float cm){clockMs+=36;updateSonar(index,cm,cm>0?1000:0,false);}
int main(){
  assert(obstacleFor(FORWARD)&&obstacleFor(BACKWARD));
  ping(0,25);ping(0,25);ping(0,25);
  ping(1,25);ping(1,25);ping(1,25);
  assert(!obstacleFor(FORWARD)&&!obstacleFor(BACKWARD));
  clockMs+=200;
  assert(obstacleFor(FORWARD)&&obstacleFor(BACKWARD));
  ping(0,25);ping(1,25);
  assert(!obstacleFor(FORWARD)&&!obstacleFor(BACKWARD));
  ping(0,10);
  assert(obstacleFor(FORWARD)&&!obstacleFor(BACKWARD));
  assert(!obstacleFor(TURN_LEFT)&&!obstacleFor(TURN_RIGHT));
  ping(0,-1); // Missing echo cannot clear a known nearby obstacle.
  assert(obstacleFor(FORWARD)&&!obstacleFor(TURN_LEFT));
  ping(0,25);ping(0,25);ping(0,25);
  assert(obstacleFor(FORWARD)); // A brief far echo must not release the stop.
  clockMs+=1000;ping(0,25);assert(!obstacleFor(FORWARD));
  ping(1,9);
  assert(obstacleFor(BACKWARD)&&!obstacleFor(FORWARD));
  assert(!obstacleFor(TURN_LEFT)&&!obstacleFor(TURN_RIGHT));
  ping(0,8);
  assert(obstacleFor(FORWARD)&&obstacleFor(BACKWARD));
  assert(obstacleFor(TURN_LEFT)&&obstacleFor(TURN_RIGHT));
  ping(0,25);ping(0,25);ping(0,25);
  assert(obstacleFor(FORWARD));
  clockMs+=1000;ping(0,25);
  assert(!obstacleFor(FORWARD)&&obstacleFor(BACKWARD));
  assert(!obstacleFor(TURN_LEFT)&&!obstacleFor(TURN_RIGHT));
  // One missed echo is tolerated, but an unreadable sensor eventually blocks.
  ping(0,-1);assert(!obstacleFor(FORWARD));
  clockMs+=200;ping(0,-1);assert(obstacleFor(FORWARD));
}
'''
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder) / "probe.cpp"
            executable = Path(folder) / "probe"
            cpp.write_text(probe)
            subprocess.run(
                [compiler, "-std=c++17", "-Wall", "-Wextra", str(cpp), "-o", str(executable)],
                check=True, capture_output=True, text=True,
            )
            subprocess.run([str(executable)], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
