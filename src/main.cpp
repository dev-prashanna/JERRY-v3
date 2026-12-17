#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Wire.h>
#include <math.h>
#include <stdlib.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/semphr.h>
#include "secrets.h"
#include "DashboardGzip.h"

// Pin map for the installed robot. Never connect a 5 V HC-SR04 ECHO directly to ESP32.
constexpr int motor1Pin1=18, motor1Pin2=19, motor2Pin1=21, motor2Pin2=22;
constexpr int ena=5, enb=23;
constexpr int frontTrig=15, frontEcho=4, backTrig=13, backEcho=14;
constexpr int ldrPin=33, imuSda=26, imuScl=25;
constexpr float SAFE_DISTANCE_CM=15.0f;
constexpr float CLEAR_DISTANCE_CM=20.0f;
constexpr unsigned long MIN_BLOCK_MS=1000;
constexpr unsigned long MIN_SAME_SENSOR_PING_MS=60;
constexpr unsigned long MAX_VALID_AGE_MS=180;
constexpr unsigned long DEFAULT_MOTION_LEASE_MS=900;
constexpr unsigned long ECHO_TIMEOUT_US=25000;
// Each sensor is pinged at least 70 ms apart, while the opposite sensor is
// checked after only 35 ms plus the preceding echo wait.
constexpr unsigned long SONAR_GAP_MS=35;
constexpr unsigned long IMU_INTERVAL_MS=20;

WebServer server(80);
SemaphoreHandle_t motorMutex=nullptr;
TaskHandle_t safetyTaskHandle=nullptr;
int speed1=200, speed2=200;
enum MotionState { STOPPED, FORWARD, BACKWARD, TURN_LEFT, TURN_RIGHT };
MotionState currentMotion=STOPPED;
uint32_t motionLeaseStartMs=0,motionLeaseMs=0;
uint64_t lastUiCommandSeq=0;
struct SensorData {
  int ldrValue=0;
  float pitch=0, roll=0, yaw=0;
  bool emergencyStopTriggered=false;
  bool safetyTaskReady=false;
} sensorData;
struct SonarState {
  float rawCm=-1, displayCm=-1;
  float recent[5]={};
  uint8_t count=0, next=0, clearCount=0;
  bool blocked=true, idleHigh=false, hasValid=false;
  unsigned long echoUs=0, samples=0, lastSampleMs=0, sampleGapMs=0, lastCloseMs=0, lastValidMs=0;
  bool sawClose=false;
} sonar[2];
int safetyCore=-1;
unsigned long lastSensorReadTime=0, lastTime=0;
float axOffset=0, ayOffset=0, azOffset=0, gxOffset=0, gyOffset=0, gzOffset=0;
bool imuReady=false;

// Minimal MPU6050 register access. The device must use its default +/-2g, +/-250 dps ranges.
bool writeMpu(uint8_t reg,uint8_t value){
  Wire.beginTransmission(0x68); Wire.write(reg); Wire.write(value);
  return Wire.endTransmission()==0;
}
bool readMpu(uint8_t reg,uint8_t* out,size_t count){
  Wire.beginTransmission(0x68); Wire.write(reg);
  if(Wire.endTransmission(false)!=0)return false;
  if(Wire.requestFrom((uint8_t)0x68,(uint8_t)count)!=(int)count)return false;
  for(size_t i=0;i<count;i++)out[i]=Wire.read();
  return true;
}
bool readMotion6(int16_t& ax,int16_t& ay,int16_t& az,int16_t& gx,int16_t& gy,int16_t& gz){
  uint8_t b[14];
  if(!readMpu(0x3B,b,sizeof(b)))return false;
  ax=(int16_t)((b[0]<<8)|b[1]); ay=(int16_t)((b[2]<<8)|b[3]);
  az=(int16_t)((b[4]<<8)|b[5]); gx=(int16_t)((b[8]<<8)|b[9]);
  gy=(int16_t)((b[10]<<8)|b[11]); gz=(int16_t)((b[12]<<8)|b[13]);
  return true;
}
void calibrateMPU6050(){
  long axSum=0,aySum=0,azSum=0,gxSum=0,gySum=0,gzSum=0;
  Serial.println("Calibrating MPU6050: keep robot still and flat"); delay(1000);
  for(int i=0;i<1000;i++){
    int16_t ax,ay,az,gx,gy,gz;
    if(!readMotion6(ax,ay,az,gx,gy,gz)){
      imuReady=false;Serial.println("MPU6050 read failed during calibration");return;
    }
    axSum+=ax; aySum+=ay; azSum+=az-16384;
    gxSum+=gx; gySum+=gy; gzSum+=gz; delay(2);
  }
  axOffset=axSum/1000.0f;ayOffset=aySum/1000.0f;azOffset=azSum/1000.0f;
  gxOffset=gxSum/1000.0f;gyOffset=gySum/1000.0f;gzOffset=gzSum/1000.0f;
  Serial.println("MPU6050 calibration complete");
}
void updateSensorData(){
  sensorData.ldrValue=analogRead(ldrPin);
  if(!imuReady)return;
  int16_t rawAx,rawAy,rawAz,rawGx,rawGy,rawGz;
  if(!readMotion6(rawAx,rawAy,rawAz,rawGx,rawGy,rawGz))return;
  float ax=rawAx-axOffset,ay=rawAy-ayOffset,az=rawAz-azOffset;
  float gx=(rawGx-gxOffset)/131.0f,gy=(rawGy-gyOffset)/131.0f,gz=(rawGz-gzOffset)/131.0f;
  unsigned long now=millis();float dt=(now-lastTime)/1000.0f;lastTime=now;
  if(dt>0.2f)dt=0.2f;
  float accelPitch=atan2f(ay,sqrtf(ax*ax+az*az))*180.0f/PI;
  float accelRoll=atan2f(-ax,sqrtf(ay*ay+az*az))*180.0f/PI;
  sensorData.pitch=0.98f*(sensorData.pitch+gx*dt)+0.02f*accelPitch;
  sensorData.roll=0.98f*(sensorData.roll+gy*dt)+0.02f*accelRoll;
  if(fabsf(gz)>1.2f)sensorData.yaw+=gz*dt;
}

// Call only with motorMutex held (or during setup before the task exists).
void stopMotorOutputs(){
  analogWrite(ena,0);analogWrite(enb,0);
  digitalWrite(motor1Pin1,LOW);digitalWrite(motor1Pin2,LOW);
  digitalWrite(motor2Pin1,LOW);digitalWrite(motor2Pin2,LOW);
  currentMotion=STOPPED;
  motionLeaseMs=0;
}
void stopMotorsHardware(){
  if(motorMutex)xSemaphoreTake(motorMutex,portMAX_DELAY);
  stopMotorOutputs();
  if(motorMutex)xSemaphoreGive(motorMutex);
}
bool motionLeaseExpired(uint32_t now){
  return currentMotion!=STOPPED && motionLeaseMs &&
         uint32_t(now-motionLeaseStartMs)>=motionLeaseMs;
}
bool obstacleFor(MotionState motion){
  uint32_t now=millis();
  bool frontUnsafe=sonar[0].blocked || !sonar[0].hasValid ||
                   uint32_t(now-sonar[0].lastValidMs)>MAX_VALID_AGE_MS;
  bool backUnsafe=sonar[1].blocked || !sonar[1].hasValid ||
                  uint32_t(now-sonar[1].lastValidMs)>MAX_VALID_AGE_MS;
  if(motion==FORWARD)return frontUnsafe;
  if(motion==BACKWARD)return backUnsafe;
  // A single blocked side must still permit a pivot to escape the obstacle.
  if(motion==TURN_LEFT || motion==TURN_RIGHT)return frontUnsafe && backUnsafe;
  return false;
}
// The installed drivetrain moves physically forward with both IN1/IN3 low.
// Pivot polarity remains the same as the previous firmware.
bool motorAIn1High(MotionState motion){return motion==BACKWARD || motion==TURN_RIGHT;}
bool motorBIn3High(MotionState motion){return motion==BACKWARD || motion==TURN_LEFT;}
bool startMotion(MotionState motion,unsigned long leaseMs){
  if(!motorMutex)return false;
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  if(!sensorData.safetyTaskReady || obstacleFor(motion)){
    stopMotorOutputs();xSemaphoreGive(motorMutex);return false;
  }
  if(currentMotion==motion){
    // A held button refreshes its lease without cutting PWM on every request.
    motionLeaseStartMs=millis();motionLeaseMs=leaseMs;
    analogWrite(ena,speed1);analogWrite(enb,speed2);
    xSemaphoreGive(motorMutex);
    return true;
  }
  // Disable both enables before changing direction.
  analogWrite(ena,0);analogWrite(enb,0);
  bool in1High=motorAIn1High(motion),in3High=motorBIn3High(motion);
  digitalWrite(motor1Pin1,in1High?HIGH:LOW);digitalWrite(motor1Pin2,in1High?LOW:HIGH);
  digitalWrite(motor2Pin1,in3High?HIGH:LOW);digitalWrite(motor2Pin2,in3High?LOW:HIGH);
  currentMotion=motion;
  motionLeaseStartMs=millis();motionLeaseMs=leaseMs;
  sensorData.emergencyStopTriggered=false;
  analogWrite(ena,speed1);analogWrite(enb,speed2);
  xSemaphoreGive(motorMutex);
  if(safetyTaskHandle)xTaskNotifyGive(safetyTaskHandle);
  return true;
}
float readUltraSonicCM(int trigPin,int echoPin,unsigned long& duration,bool& idleHigh){
  idleHigh=digitalRead(echoPin)==HIGH;
  digitalWrite(trigPin,LOW);delayMicroseconds(2);
  digitalWrite(trigPin,HIGH);delayMicroseconds(10);digitalWrite(trigPin,LOW);
  duration=pulseIn(echoPin,HIGH,ECHO_TIMEOUT_US);
  if(duration==0)return -1.0f;
  float cm=duration*0.0343f/2.0f;
  return cm<2.0f || cm>400.0f?-1.0f:cm;
}
// Called under motorMutex. Raw close readings brake immediately; display uses a median.
void updateSonar(unsigned int index,float cm,unsigned long echoUs,bool idleHigh){
  SonarState& s=sonar[index];
  unsigned long now=millis();
  s.sampleGapMs=s.samples?now-s.lastSampleMs:0;
  s.lastSampleMs=now;
  s.rawCm=cm;s.echoUs=echoUs;s.idleHigh=idleHigh;++s.samples;
  if(cm<=0){
    // A single missed echo may be transient. Stop when the last valid reading
    // is too old; unknown space must not remain driveable indefinitely.
    if(!s.hasValid || now-s.lastValidMs>MAX_VALID_AGE_MS)s.blocked=true;
    s.clearCount=0;s.count=0;s.next=0;s.displayCm=-1;
    return;
  }
  s.lastValidMs=now;s.hasValid=true;
  if(cm<=SAFE_DISTANCE_CM){
    s.blocked=true;s.clearCount=0;s.lastCloseMs=now;s.sawClose=true;
  }
  else if(cm>CLEAR_DISTANCE_CM){
    if(s.clearCount<3)++s.clearCount;
    if(s.clearCount>=3 && (!s.sawClose || now-s.lastCloseMs>=MIN_BLOCK_MS))s.blocked=false;
  }else s.clearCount=0;
  s.recent[s.next]=cm;s.next=(s.next+1)%5;
  if(s.count<5)++s.count;
  if(s.count<3)return;
  float sorted[5];
  for(uint8_t i=0;i<s.count;i++)sorted[i]=s.recent[i];
  for(uint8_t i=1;i<s.count;i++){
    float value=sorted[i];int j=i-1;
    while(j>=0 && sorted[j]>value){sorted[j+1]=sorted[j];--j;}
    sorted[j+1]=value;
  }
  s.displayCm=sorted[s.count/2];
}
void safetyTaskCore0(void*){
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  safetyCore=xPortGetCoreID();
  sensorData.safetyTaskReady=true;
  xSemaphoreGive(motorMutex);
  unsigned int nextSensor=0;
  unsigned long lastPingStart[2]={0,0};
  for(;;){
    unsigned int index=nextSensor;
    unsigned long now=millis();
    if(lastPingStart[index] && now-lastPingStart[index]<MIN_SAME_SENSOR_PING_MS){
      ulTaskNotifyTake(pdTRUE,pdMS_TO_TICKS(MIN_SAME_SENSOR_PING_MS-(now-lastPingStart[index])));
      continue;
    }
    lastPingStart[index]=now;
    nextSensor=1-index;
    unsigned long echoUs=0;bool idleHigh=false;
    float cm=readUltraSonicCM(index==0?frontTrig:backTrig,
                             index==0?frontEcho:backEcho,echoUs,idleHigh);
    xSemaphoreTake(motorMutex,portMAX_DELAY);
    updateSonar(index,cm,echoUs,idleHigh);
    if(obstacleFor(currentMotion)){
      stopMotorOutputs();sensorData.emergencyStopTriggered=true;
    }else if(motionLeaseExpired(millis())){
      stopMotorOutputs();sensorData.emergencyStopTriggered=false;
    }
    xSemaphoreGive(motorMutex);
    ulTaskNotifyTake(pdTRUE,pdMS_TO_TICKS(SONAR_GAP_MS));
  }
}
void handleRoot();
void moveForward();void moveBackward();void turnLeft();void turnRight();void stop();
void setSpeed1();void setSpeed2();void getSensorData();
void setup(){
  Serial.begin(115200);
  for(int pin:{ena,enb,motor1Pin1,motor1Pin2,motor2Pin1,motor2Pin2}){
    digitalWrite(pin,LOW);pinMode(pin,OUTPUT);
  }
  stopMotorOutputs();
  for(int pin:{frontTrig,backTrig}){digitalWrite(pin,LOW);pinMode(pin,OUTPUT);}
  pinMode(frontEcho,INPUT);pinMode(backEcho,INPUT);
  pinMode(ldrPin,INPUT);
  motorMutex=xSemaphoreCreateMutex();
  if(!motorMutex || xTaskCreatePinnedToCore(safetyTaskCore0,"sonar-safety",4096,nullptr,4,&safetyTaskHandle,0)!=pdPASS){
    Serial.println("Safety task failed: motion is disabled");
  }
  Wire.begin(imuSda,imuScl);
  uint8_t who=0;
  imuReady=readMpu(0x75,&who,1) && who==0x68 && writeMpu(0x6B,0x00)
    && writeMpu(0x1A,0x04) && writeMpu(0x1B,0x00) && writeMpu(0x1C,0x00);
  if(imuReady)calibrateMPU6050();else Serial.println("MPU6050 unavailable");
  WiFi.begin(ssid,password);
  unsigned long lastWiFiReport=0;
  while(WiFi.status()!=WL_CONNECTED){
    delay(100);
    if(millis()-lastWiFiReport>=3000){
      Serial.printf("Waiting for Wi-Fi, status=%d\n",(int)WiFi.status());
      lastWiFiReport=millis();
    }
  }
  Serial.print("IP Address: ");Serial.println(WiFi.localIP());
  server.on("/forward",HTTP_GET,moveForward);server.on("/backward",HTTP_GET,moveBackward);
  server.on("/left",HTTP_GET,turnLeft);server.on("/right",HTTP_GET,turnRight);
  server.on("/stop",HTTP_GET,stop);server.on("/getSensorData",HTTP_GET,getSensorData);
  server.on("/setSpeed1",HTTP_GET,setSpeed1);server.on("/setSpeed2",HTTP_GET,setSpeed2);
  server.on("/",handleRoot);server.begin();
  lastTime=lastSensorReadTime=millis();
}
void loop(){
  server.handleClient();
  if(millis()-lastSensorReadTime>=IMU_INTERVAL_MS){
    updateSensorData();lastSensorReadTime=millis();
  }
  delay(1);
}

// Small static page; control requests are never queued behind overlapping polls.
void handleRoot(){
  server.sendHeader("Cache-Control","no-store");
  server.sendHeader("Content-Encoding","gzip");
  server.send_P(200,PSTR("text/html"),(PGM_P)DASHBOARD_GZIP,sizeof(DASHBOARD_GZIP));
}

// A rejected movement leaves both motors off; the user must request a new direction.
bool acceptUiMotionSequence(){
  if(!server.hasArg("seq"))return true;
  uint64_t seq=strtoull(server.arg("seq").c_str(),nullptr,10);
  xSemaphoreTake(motorMutex,portMAX_DELAY);
  bool accepted=seq>lastUiCommandSeq;
  if(accepted)lastUiCommandSeq=seq;
  xSemaphoreGive(motorMutex);
  return accepted;
}
void sendMotion(MotionState motion,const char* name){
  if(!acceptUiMotionSequence()){
    server.send(409,"text/plain","Stale movement command ignored");return;
  }
  unsigned long leaseMs=DEFAULT_MOTION_LEASE_MS;
  if(server.hasArg("duration_ms"))leaseMs=constrain(server.arg("duration_ms").toInt(),100L,5000L);
  if(!startMotion(motion,leaseMs)){
    server.send(409,"text/plain","Blocked: obstacle in requested direction or safety task unavailable");return;
  }
  server.send(200,"text/plain",name);
}
void moveForward(){sendMotion(FORWARD,"Moving Forward");}
void moveBackward(){sendMotion(BACKWARD,"Moving Backward");}
void turnLeft(){sendMotion(TURN_LEFT,"Turning Left");}
void turnRight(){sendMotion(TURN_RIGHT,"Turning Right");}
void stop(){
  if(motorMutex)xSemaphoreTake(motorMutex,portMAX_DELAY);
  bool staleStop=false;
  if(server.hasArg("seq")){
    uint64_t seq=strtoull(server.arg("seq").c_str(),nullptr,10);
    staleStop=seq<lastUiCommandSeq;
    if(seq>lastUiCommandSeq)lastUiCommandSeq=seq;
  }
  if(!staleStop){
    stopMotorOutputs();
    sensorData.emergencyStopTriggered=false;
  }
  if(motorMutex)xSemaphoreGive(motorMutex);
  server.send(200,"text/plain",staleStop?"Earlier STOP ignored":"Car Stopped");
}
void setSpeed1(){
  if(server.hasArg("speed")){
    int value=constrain(server.arg("speed").toInt(),0,255);
    if(motorMutex)xSemaphoreTake(motorMutex,portMAX_DELAY);
    speed1=value;
    if(motorMutex)xSemaphoreGive(motorMutex);
  }
  server.send(200,"text/plain","Speed1 set to "+String(speed1));
}
void setSpeed2(){
  if(server.hasArg("speed")){
    int value=constrain(server.arg("speed").toInt(),0,255);
    if(motorMutex)xSemaphoreTake(motorMutex,portMAX_DELAY);
    speed2=value;
    if(motorMutex)xSemaphoreGive(motorMutex);
  }
  server.send(200,"text/plain","Speed2 set to "+String(speed2));
}
void getSensorData(){
  SonarState front,back;bool emergency,ready;MotionState motion;int core;
  if(motorMutex)xSemaphoreTake(motorMutex,portMAX_DELAY);
  front=sonar[0];back=sonar[1];
  emergency=sensorData.emergencyStopTriggered;ready=sensorData.safetyTaskReady;
  motion=currentMotion;core=safetyCore;
  if(motorMutex)xSemaphoreGive(motorMutex);
  uint32_t now=millis();
  bool frontUnsafe=front.blocked || !front.hasValid || uint32_t(now-front.lastValidMs)>MAX_VALID_AGE_MS;
  bool backUnsafe=back.blocked || !back.hasValid || uint32_t(now-back.lastValidMs)>MAX_VALID_AGE_MS;
  String json="{\"ldrValue\":"+String(sensorData.ldrValue);
  json+=",\"frontDist\":"+(front.displayCm>0?String(front.displayCm,1):String("null"));
  json+=",\"backDist\":"+(back.displayCm>0?String(back.displayCm,1):String("null"));
  json+=",\"frontRawDist\":"+(front.rawCm>0?String(front.rawCm,1):String("null"));
  json+=",\"backRawDist\":"+(back.rawCm>0?String(back.rawCm,1):String("null"));
  json+=",\"frontEchoUs\":"+String(front.echoUs);
  json+=",\"backEchoUs\":"+String(back.echoUs);
  json+=",\"frontEchoIdleHigh\":"+String(front.idleHigh?"true":"false");
  json+=",\"backEchoIdleHigh\":"+String(back.idleHigh?"true":"false");
  json+=",\"frontBlocked\":"+String(frontUnsafe?"true":"false");
  json+=",\"backBlocked\":"+String(backUnsafe?"true":"false");
  json+=",\"safetyCore\":"+String(core);
  json+=",\"wifiRssiDbm\":"+String(WiFi.RSSI());
  json+=",\"frontSampleGapMs\":"+String(front.sampleGapMs);
  json+=",\"backSampleGapMs\":"+String(back.sampleGapMs);
  json+=",\"emergencyStop\":"+String(emergency?"true":"false");
  json+=",\"safetyTaskReady\":"+String(ready?"true":"false");
  json+=",\"motion\":"+String((int)motion);
  json+=",\"pitch\":"+String(sensorData.pitch,2);
  json+=",\"roll\":"+String(sensorData.roll,2);
  json+=",\"yaw\":"+String(sensorData.yaw,2)+"}";
  server.sendHeader("Cache-Control","no-store");
  server.send(200,"application/json",json);
}
