import paramiko, sys, os
sys.stdout.reconfigure(encoding='utf-8')

KEY = os.path.expanduser('~/.ssh/id_ed25519')

ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect('116.203.166.249', 22, 'mozart', key_filename=KEY, timeout=15, look_for_keys=False, allow_agent=False)
i,o,e = ssh.exec_command('echo zdthmbcfg | sudo -S bash /var/www/falfruit/redeploy.sh 2>&1', timeout=90)
out = o.read().decode('utf-8', errors='replace')
print(out)
ssh.close()
