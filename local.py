import socket
import subprocess
import os
import sys

def get_local_ip():
    """Detects the local IP address assigned by the router."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # doesn't even have to be reachable
        s.connect(('10.255.255.255', 1))
        IP = s.getsockname()[0]
    except Exception:
        IP = '127.0.0.1'
    finally:
        s.close()
    return IP

def run_server():
    ip = get_local_ip()
    port = "8000"
    
    print("\n" + "="*50)
    print(" 🚀 FALFRUIT PRESENTATION MODE")
    print("="*50)
    print(f"\n 🌐 Local Access:   http://localhost:{port}")
    print(f" 📱 Network Access: http://{ip}:{port}")
    print(f" 📂 Admin Panel:    http://{ip}:{port}/admin/")
    print("\n 💡 Tip: Connect your phone to the SAME Wi-Fi")
    print("    then open the Network Access link above.")
    print("\n" + "="*50 + "\n")

    # Path to virtual environment python
    if os.name == 'nt': # Windows
        python_exe = os.path.join("venv", "Scripts", "python.exe")
    else:
        python_exe = os.path.join("venv", "bin", "python")

    if not os.path.exists(python_exe):
        print(f"❌ Error: Virtual environment not found at {python_exe}")
        print("Please make sure you have a 'venv' folder in this directory.")
        return

    try:
        # Run manage.py runserver on the detected IP
        subprocess.run([python_exe, "manage.py", "runserver", f"0.0.0.0:{port}"])
    except KeyboardInterrupt:
        print("\n👋 Server stopped.")
    except Exception as e:
        print(f"❌ Error starting server: {e}")

if __name__ == "__main__":
    run_server()
