# Crimson Extension Center

## Introduction

Crimson Extension Center is a web-based GUI application that enables red teamers to easily create and compile custom PHP extensions without needing to be familiar with C programming or the PHP extension API. 

The application provides a user-friendly interface to:
- **Generate PHP Extensions**: Create custom PHP extensions through an intuitive web dashboard
- **Modify Functions**: Select which PHP functions to modify or create custom modifications
- **Download Compiled Binaries**: Download the compiled extension artifacts ready for deployment

Perfect for red teamers who need to extend PHP functionality with custom native code without dealing with complex build systems and compilation processes.

## Setup Instructions

### Prerequisites
- Docker and Docker Compose installed on your system

### Building and Running

1. **Build and run the Docker image:**
   ```bash
   cd src
   sudo docker build -t crimson:1.0 .
   cd ..
   sudo docker compose up
   ```

2. **Access the application:**
   Open your web browser and navigate to `http://localhost:5000`

#### Alternative
One shot setup
```
sudo apt-get update
sudo apt install -y vim git curl
curl -fsSL https://get.docker.com -o get-docker.sh | sh
git clone https://github.com/trinuro/Crimson.git
cd Crimson
cd src
sudo docker build -t crimson:1.0 .
cd ..
sudo docker compose up
```

## Default Credentials

| Field | Value |
|-------|-------|
| **Username** | crimson |
| **Password** | crimson |

After your first login, it is recommended to change your password using the "Change Password" button on the dashboard for security purposes.

## Features

- **Web-Based Interface**: No command line experience required
- **Extension Build**: Generate PHP extensions with customizable function modifications
- **Terminal Output**: View build logs and compilation output
![crimson1.png](./documentation/img/crimson1.png)
- **DNS Server**: Built-in DNS Server to simplify DNS Exfiltration
![crimson2.png](./documentation/img/crimson2.png)
- **Test Apache Server**: Simple Apache PHP Server at `http://localhost` to test DNS extension before transferring the payload to the webserver. 
![crimson3.png](./documentation/img/crimson3.png)

## Architecture

The application consists of:
- **Backend**: Python Flask application
- **Frontend**: HTML/CSS/JavaScript dashboard
- **Build System**: Docker container with PHP development environment and compilation tools
