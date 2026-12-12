# Galcon BT Irrigation Blueprint

## Goal

The Galcon BT controller is battery-powered, and keeping Home Assistant updated
with frequent status polls would be battery intensive. Instead of depending on
continuous online status from the controller, this blueprint maintains a shadow
Home Assistant timer for each irrigation zones. The timers estimate
what the controller is doing based on the remaining-time sensors updates from the Galcon controller, and schedules programmed. The shadow timers also cover manual irrigation, if triggered from Home Assistant.

This blueprint also decrements Rain-off days counter at midnight.

## Limitations

- Only the first irrigation window (irregation schedule) per zone is tracked.
- Seasonal adjustment is ignored.

## Installation

### 1. Create the four timers first

Create four timer helpers, one for each zone, **before enabling the blueprint**. Examples:

| Zone | Timer entity | Restore duringwhen HA restarts
| --- | --- | --- |
| Zone 1 | `timer.irrigation_zone_1` | Yes |
| Zone 2 | `timer.irrigation_zone_2` | Yes |
| Zone 3 | `timer.irrigation_zone_3` | Yes |
| Zone 4 | `timer.irrigation_zone_4` | Yes |


### 2. Read or import the gist

Settings -> Automations & scenes -> Blueprints -> Import blueprint -> paste this address

```text
https://gist.githubusercontent.com/elad-eyal/16cc347819a5baf990da4ea8f44ebdcc/raw/galcon_irrigation_zone_sync.yaml
```

Click "Galcon BT Irrigation" to set the automations up.

A single automation instance manages all four zones.

