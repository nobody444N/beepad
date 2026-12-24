#!/bin/sh
uptime; echo; free -m; echo; ps aux --sort=-%mem | head -8
