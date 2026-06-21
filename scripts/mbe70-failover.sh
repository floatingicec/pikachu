#!/bin/sh
# MBE70 6GHz → 5GHz failover watchdog
# Monitors the 6GHz STA uplink; if down, creates a 5GHz STA backup
# Uses concurrent AP+STA on the 5GHz radio (no wifi restart needed)

# Configuration
PRIMARY_STA="ath20"              # 6GHz primary uplink interface
BACKUP_RADIO="wifi1"             # 5GHz radio device name
BACKUP_STA="sta5backup"          # Name for backup STA interface
GATEWAY="192.168.8.8"            # Gateway to ping
SSID="Vroom"                     # WiFi SSID
PASSWORD="rosematcha"            # WiFi password
CHECK_INTERVAL=30                # Seconds between checks
PING_TIMEOUT=5                   # Ping timeout in seconds
PING_RETRIES=3                   # Consecutive failures before failover
RSSI_THRESHOLD=-85               # dBm - if 6GHz signal worse than this, consider failing over

# State tracking
FAIL_COUNT=0
ON_BACKUP=0

log() {
    logger -t mbe70-failover "$1"
    echo "[$(date '+%H:%M:%S')] $1"
}

check_primary() {
    # Check if 6GHz STA is connected and gateway is reachable
    local connected=0
    local rssi=-999

    # Check WiFi link
    local link=$(iw dev "$PRIMARY_STA" link 2>/dev/null)
    if echo "$link" | grep -q "Connected"; then
        connected=1
        # Extract RSSI
        rssi=$(echo "$link" | grep "signal:" | awk '{print $2}' | sed 's/ dBm//')
    fi

    # Check gateway reachability
    local gw_ok=0
    if ping -c 1 -W "$PING_TIMEOUT" "$GATEWAY" >/dev/null 2>&1; then
        gw_ok=1
    fi

    echo "$connected $gw_ok $rssi"
}

connect_backup() {
    log "6GHz uplink DOWN (or RSSI=$RSSI). Switching to 5GHz backup..."

    # Create STA interface on the 5GHz radio
    iw dev "$BACKUP_RADIO" interface add "$BACKUP_STA" type station >/dev/null 2>&1
    if [ $? -ne 0 ]; then
        # Interface might already exist from a previous attempt
        log "Backup STA interface already exists or failed to create"
        return
    fi

    # Bring it up
    ip link set "$BACKUP_STA" up

    # Connect using wpa_supplicant (generate config on the fly)
    cat > /tmp/var/run/wpa_backup.conf <<EOF
network={
    ssid="$SSID"
    psk="$PASSWORD"
    key_mgmt=WPA-PSK
    ieee80211w=2
}
EOF

    # Start wpa_supplicant on the backup interface
    wpa_supplicant -B -i "$BACKUP_STA" -c /tmp/var/run/wpa_backup.conf -D nl80211

    # Wait for connection
    sleep 5

    # Check if connected
    if iw dev "$BACKUP_STA" link 2>/dev/null | grep -q "Connected"; then
        # Add to bridge
        brctl addif br-lan "$BACKUP_STA"
        log "5GHz backup connected to $SSID and added to bridge"
        ON_BACKUP=1
    else
        log "5GHz backup FAILED to connect"
        iw dev "$BACKUP_STA" del 2>/dev/null
        ON_BACKUP=0
    fi
}

disconnect_backup() {
    log "6GHz is back. Disconnecting 5GHz backup..."

    # Remove from bridge
    brctl delif br-lan "$BACKUP_STA" 2>/dev/null

    # Kill wpa_supplicant on backup interface
    kill $(cat /tmp/var/run/wpa_supplicant-"$BACKUP_STA".pid 2>/dev/null) 2>/dev/null

    # Remove interface
    iw dev "$BACKUP_STA" del 2>/dev/null

    ON_BACKUP=0
    log "5GHz backup removed"
}

log "MBE70 failover watchdog started (check every ${CHECK_INTERVAL}s)"

while true; do
    read connected gw_ok rssi <<< $(check_primary)

    if [ "$connected" = "1" ] && [ "$gw_ok" = "1" ]; then
        # Primary is healthy
        FAIL_COUNT=0

        if [ "$ON_BACKUP" = "1" ]; then
            # We're on backup but primary is back
            disconnect_backup
        fi
    else
        # Primary may be down - check signal threshold
        if [ "$connected" = "1" ] && [ -n "$rssi" ] && [ "$rssi" != "-999" ]; then
            rssi_abs=$(echo "$rssi" | sed 's/-//')
            thresh_abs=$(echo "$RSSI_THRESHOLD" | sed 's/-//')
            if [ "$rssi_abs" -lt "$thresh_abs" ]; then
                log "6GHz RSSI ($rssi dBm) below threshold ($RSSI_THRESHOLD dBm)"
            fi
        fi

        FAIL_COUNT=$((FAIL_COUNT + 1))
        if [ "$FAIL_COUNT" -ge "$PING_RETRIES" ] && [ "$ON_BACKUP" = "0" ]; then
            connect_backup
        fi
    fi

    sleep "$CHECK_INTERVAL"
done
