## Design

One automation instance handles all four zones. Entity IDs are derived from
`unit_basename`; with the default `galcon_gl6100`, zone `N` uses:

| Purpose | Entity ID |
| --- | --- |
| Remaining time | `sensor.galcon_gl6100_zone_N_zone_N_remaining` |
| Irrigation switch | `switch.galcon_gl6100_zone_N_zone_N` |
| Program duration | `number.galcon_gl6100_zone_N_zone_N_program_duration` |
| Window 1 hour | `number.galcon_gl6100_zone_N_window_1_hour` |
| Window 1 minute | `number.galcon_gl6100_zone_N_window_1_minute` |
| Weekday switch | `switch.galcon_gl6100_zone_N_<weekday>` |
| Global rain-off | `number.galcon_gl6100_rain_off` |

The weekday part is one of `sunday`, `monday`, `tuesday`, `wednesday`, `thursday`, `friday`, `saturday`.

### R1 - Synchronize timers with Galcon remaining time

For each zone:

1. Monitor its remaining-time sensor.
2. Whenever the state changes to a nonzero numeric value, start or reset the
   corresponding timer.
3. The timer duration must equal the sensor value, interpreted as seconds.
4. Every nonzero update must reset the timer, even if it is already running.
5. A zero value must not start or reset the timer.

### R2 - Scheduled irrigation

For each zone, evaluate the following conditions at the configured Window 1
hour and minute. All conditions must be satisfied:

1. The current weekday's Galcon weekday switch is On.
2. The current hour equals the zone's Window 1 hour setting.
3. The current minute equals the zone's Window 1 minute setting.
4. The global rain-off value allows irrigation: it is not in the range 1
   through 253 inclusive.

When all conditions are satisfied:

- Start the corresponding zone timer.
- Set the duration to the zone's program duration (converting
  minutes to seconds).

Additional requirements:

- Only Window 1 is used; other Galcon program windows are ignored.
- Check rain-off only when scheduled irrigation starts. Changes to rain-off must
  not stop an already-running timer.
- Evaluate schedules at the exact configured hour and minute.
- No recovery or catch-up if Home Assistant misses a scheduled
  event.
- Apply the logic independently to all four zones.

### R3 - Stop timers when irrigation stops

For each zone:

1. Monitor its Galcon irrigation switch.
2. When the switch transitions from On to Off, stop the corresponding timer.
3. Do not affect timers belonging to other zones.

### R5 - Decrement the global rain-off counter at midnight

Every midnight, if the global rain-off value is higher than 1 and lower than
254, decrement it by 1.

## Limitations

- Only the first irrigation window (irregation schedule) per zone is tracked.
- Seasonal adjustment is ignored.
