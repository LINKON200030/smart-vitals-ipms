#!/bin/sh
# Copy the generated logins into the container, hash the passwords, then start the broker.
set -e
cp /setup/passwd /mosquitto/config/passwd
cp /setup/acl /mosquitto/config/acl
mosquitto_passwd -U /mosquitto/config/passwd
chown mosquitto:mosquitto /mosquitto/config/passwd /mosquitto/config/acl
chmod 0600 /mosquitto/config/passwd /mosquitto/config/acl
exec mosquitto -c /mosquitto/config/mosquitto.conf
