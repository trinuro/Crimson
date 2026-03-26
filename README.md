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

1. **Build the Docker image:**
   ```bash
   docker build -t crimson:1.0 .
   ```

2. **Run the container:**
   ```bash
   docker run -p 5000:5000 crimson:1.0
   ```

3. **Access the application:**
   Open your web browser and navigate to `http://localhost:5000`

## Default Credentials

| Field | Value |
|-------|-------|
| **Username** | crimson |
| **Password** | crimson |

After your first login, it is recommended to change your password using the "Change Password" button on the dashboard for security purposes.

## Features

- **Web-Based Interface**: No command line experience required
- **Extension Build**: Generate PHP extensions with customizable function modifications
- **Extension Download**: Download compiled `.so` files for Linux or `.dll` files for Windows
- **Terminal Output**: View build logs and compilation output
- **User Management**: Secure login and password management

## Architecture

The application consists of:
- **Backend**: Python Flask application
- **Frontend**: HTML/CSS/JavaScript dashboard
- **Build System**: Docker container with PHP development environment and compilation tools
