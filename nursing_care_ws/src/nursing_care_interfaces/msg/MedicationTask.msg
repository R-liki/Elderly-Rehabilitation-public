# Medication reminder work-order state.
std_msgs/Header header
string task_id
string elder_id
string elder_name
string med_name
string slot_color   # red | blue | green | yellow
string state        # scheduled | reminding | confirmed | escalated | failed
string message
