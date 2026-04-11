import paramiko, sys, io
sys.stdout.reconfigure(encoding='utf-8')

DOMAIN = "falfruitnepal.com"
CERT = f"/etc/letsencrypt/live/{DOMAIN}/fullchain.pem"
KEY  = f"/etc/letsencrypt/live/{DOMAIN}/privkey.pem"
pw = "zdthmbcfg"

BLOCK = f"""server {{
    listen 80 default_server;
    listen [::]:80 default_server;
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    server_name _;
    ssl_certificate     {CERT};
    ssl_certificate_key {KEY};
    return 444;
}}
"""

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('116.203.166.249', 22, 'mozart', pw, timeout=15, look_for_keys=False, allow_agent=False)

# Upload to writable temp location
sftp = ssh.open_sftp()
sftp.putfo(io.BytesIO(BLOCK.encode()), '/tmp/block-ip')
sftp.close()

# Move to nginx and enable
cmd = (
    f"echo {pw} | sudo -S cp /tmp/block-ip /etc/nginx/sites-available/block-ip && "
    f"echo {pw} | sudo -S ln -sf /etc/nginx/sites-available/block-ip /etc/nginx/sites-enabled/block-ip && "
    f"echo {pw} | sudo -S nginx -t && "
    f"echo {pw} | sudo -S systemctl reload nginx && "
    "echo 'Done: direct IP access now returns 444'"
)
i, o, e = ssh.exec_command(cmd, timeout=30)
print(o.read().decode('utf-8', errors='replace'))
err = e.read().decode('utf-8', errors='replace').strip()
if err: print("ERR:", err)
ssh.close()
