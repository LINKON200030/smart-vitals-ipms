#!/bin/sh
# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
# Copy the generated logins into the container, hash the passwords, then start the broker.
# Every file is passed through `tr -d '\r'` first: on Windows, Git and Python may save them with CRLF
# line endings, which the shell and Mosquitto cannot read.
set -e
tr -d '\r' < /setup/passwd > /mosquitto/config/passwd
tr -d '\r' < /setup/acl > /mosquitto/config/acl
tr -d '\r' < /mosquitto/config/mosquitto.conf > /tmp/mosquitto.conf
mosquitto_passwd -U /mosquitto/config/passwd
chown mosquitto:mosquitto /mosquitto/config/passwd /mosquitto/config/acl /tmp/mosquitto.conf
chmod 0600 /mosquitto/config/passwd /mosquitto/config/acl
exec mosquitto -c /tmp/mosquitto.conf
