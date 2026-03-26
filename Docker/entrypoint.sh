#!/bin/bash

# Activate virtual environment and start Flask server in background
source /opt/venv/bin/activate
python3 /app/app.py &

# Start Apache server in foreground
source /etc/apache2/envvars
exec apache2 -D FOREGROUND