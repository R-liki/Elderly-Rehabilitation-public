# Health alert state change event.
std_msgs/Header header
string alert_id
string elder_id
string level         # warning | emergency
string state         # pending_confirm | acknowledged | escalated | resolved
string kind          # vitals | device (device = monitoring loss, e.g. band offline)
float32 heart_rate
float32 spo2
string message
