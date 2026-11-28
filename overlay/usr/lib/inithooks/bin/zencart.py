#!/usr/bin/python3
"""Set ZenCart admin password, email and domain to serve

Option:
    --pass=     unless provided, will ask interactively
    --email=    unless provided, will ask interactively
    --domain=   hostname or IP address customers use to open the store;
                unless provided, will ask interactively
"""

import sys
import getopt
import ipaddress
import os
import re
from urllib.parse import urlsplit
from libinithooks import inithooks_cache

from datetime import datetime

from libinithooks.dialog_wrapper import Dialog
from mysqlconf import MySQL
import subprocess

def usage(s=None):
    if s:
        print("Error:", s, file=sys.stderr)
    print("Syntax: %s [options]" % sys.argv[0], file=sys.stderr)
    print(__doc__, file=sys.stderr)
    sys.exit(1)

def store_address(value):
    error = "Enter the hostname or IP address customers use to open the store."
    value = value.strip()
    if value.upper() == 'DEFAULT':
        return None, error
    try:
        address = urlsplit(value if '://' in value else '//' + value)
        host, port = address.hostname, address.port
    except ValueError:
        return None, error
    if (not host or port == 0 or address.scheme not in ('', 'https') or
            address.username or address.password or address.path not in ('', '/') or
            address.query or address.fragment):
        return None, error
    host = host.lower().rstrip('.')
    if host in ('localhost', 'example.com', 'www.example.com'):
        return None, error
    try:
        ip = ipaddress.ip_address(host)
        host = f'[{ip}]' if ip.version == 6 else str(ip)
    except ValueError:
        if (len(host) > 253 or not all(re.fullmatch(
                r'(?!-)[a-z0-9-]{1,63}(?<!-)', label) for label in host.split('.'))):
            return None, error
    return host + (f':{port}' if port and port != 443 else ''), None


def current_admin_email():
    mysql = MySQL()
    try:
        with mysql.connection.cursor() as cursor:
            cursor.execute('SELECT admin_email FROM zencart.zen_admin WHERE admin_name=%s', ('admin',))
            row = cursor.fetchone()
            return row['admin_email'] if row else None
    finally:
        mysql.connection.close()

def main():
    try:
        opts, args = getopt.gnu_getopt(sys.argv[1:], "h",
                                       ['help', 'pass=', 'email=', 'domain='])
    except getopt.GetoptError as e:
        usage(e)

    email = ""
    domain = ""
    password = ""
    for opt, val in opts:
        if opt in ('-h', '--help'):
            usage()
        elif opt == '--pass':
            password = val
        elif opt == '--email':
            email = val
        elif opt == '--domain':
            domain = val

    reconfigure = bool(os.environ.get('_TURNKEY_RECONFIGURE'))
    current_email = current_admin_email() if reconfigure else None
    missing_admin = reconfigure and current_email is None
    if missing_admin:
        d = Dialog('TurnKey Linux - First boot configuration')
        d.msgbox('Zen Cart administrator',
                 "The original 'admin' account is unavailable. Manage administrator "
                 "accounts in Zen Cart. You can still change the store address here.")

    if not password and not missing_admin:
        d = Dialog('TurnKey Linux - First boot configuration')
        password = d.get_password(
            "ZenCart Password",
            "Enter new password for the ZenCart 'admin' account.")

    if not email and not missing_admin:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')

        email = d.get_email(
            "ZenCart Email",
            "Enter email address for the ZenCart 'admin' account.",
            current_email or inithooks_cache.read('APP_EMAIL') or "admin@example.com")

    if domain.upper() == 'DEFAULT' and os.environ.get('_TURNKEY_INIT') and sys.stdin.isatty():
        domain = ''
    if not domain:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')

        current, _ = store_address(inithooks_cache.read('APP_DOMAIN') or '')
        while True:
            value = d.get_input(
                "Zen Cart address",
                "Enter the hostname or IP address customers use to open the store. "
                "Change it later in Advanced Menu > Reconfigure.", current or '')
            domain, error = store_address(value)
            if not error:
                break
            d.error(error)
    else:
        domain, error = store_address(domain)
        if error:
            print('Invalid Zen Cart address: ' + error, file=sys.stderr)
            sys.exit(1)

    if not missing_admin:
        hashpass = subprocess.run(
            ["php", "-r", "echo password_hash(stream_get_contents(STDIN), PASSWORD_DEFAULT);"],
            input=password,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        m = MySQL()
        m.execute('UPDATE zencart.zen_admin SET admin_pass=%s WHERE admin_name=\"admin\";', (hashpass,))
        m.execute('UPDATE zencart.zen_admin SET admin_email=%s WHERE admin_name=\"admin\";', (email,))

        if not reconfigure:
            m.execute(
                "UPDATE zencart.zen_configuration SET configuration_value=%s "
                "WHERE configuration_key='STORE_OWNER_EMAIL_ADDRESS' "
                "AND configuration_value='root@localhost';", (email,))

        # Avoid requiring a password reset after first-boot setup.
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        m.execute('UPDATE zencart.zen_admin SET pwd_last_change_date=%s WHERE admin_name=\"admin\";', (date,))
        m.execute('UPDATE zencart.zen_admin SET last_login_date=%s WHERE admin_name=\"admin\";', (date,))

    # set domain
    conf = "/var/www/zencart/includes/configure.php"
    subprocess.run(["sed", "-i", "s|'HTTP_SERVER.*|'HTTP_SERVER', 'https://%s');|" % domain, conf], check=True)
    subprocess.run(["sed", "-i", "s|'HTTPS_SERVER.*|'HTTPS_SERVER', 'https://%s');|" % domain, conf], check=True)

    conf = "/var/www/zencart/manage/includes/configure.php"
    subprocess.run(["sed", "-i", "s|'HTTP_SERVER.*|'HTTP_SERVER', 'https://%s');|" % domain, conf], check=True)
    subprocess.run(["sed", "-i", "s|'HTTP_CATALOG_SERVER.*|'HTTP_CATALOG_SERVER', 'https://%s');|" % domain, conf], check=True)
    subprocess.run(["sed", "-i", "s|'HTTPS_CATALOG_SERVER.*|'HTTPS_CATALOG_SERVER', 'https://%s');|" % domain, conf], check=True)

    htaccess_rules = "######### Turnkey overlay: redirect to domain ######### \n" 
    htaccess_rules = htaccess_rules + "RewriteEngine On \n" 
    htaccess_rules = htaccess_rules + "RewriteCond %{HTTP_HOST} !^" + re.escape(domain) + "$ [NC] \n"
    htaccess_rules = htaccess_rules + "RewriteRule ^(.*)$ https://" + domain + "/$1 [R=301,L] \n"
    htaccess_rules = htaccess_rules + "####################################################### \n\n"

    with open('/var/www/zencart/.htaccess','w') as f:
        f.write(htaccess_rules)

    if not missing_admin:
        inithooks_cache.write('APP_EMAIL', email)
    inithooks_cache.write('APP_DOMAIN', domain)

if __name__ == "__main__":
    main()
