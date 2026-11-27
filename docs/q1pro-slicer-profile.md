# Q1 Pro: slicer profile for FreeDi

The stock QIDI profile (QIDI Studio, QIDI Slicer, Orca's QIDI preset) calls macros from
QIDI's own Klipper configuration. FreeDi does not have some of them, so Klipper prints
for example `Unknown command:"LOG_Z"` on every layer. `LOG_Z` saved the Z height for
QIDI's power-loss recovery (`plr.cfg`); FreeDi has no power-loss recovery.

The fork's `macros.cfg` contains a no-op `LOG_Z`, so G-code that was already sliced
prints without that message. New G-code should come from a corrected profile, also
because only then does the screen show the layer number.

Source: FreeDi wiki,
[QIDI Slicer](https://freedi-wiki.github.io/pages/first-steps/slicer-setup/qidislicer/) and
[Orca Slicer](https://freedi-wiki.github.io/pages/first-steps/slicer-setup/orcaslicer/).

## Printer settings → Machine G-code

Replace the whole content of these fields.

Start G-code:

```
SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]
PRINT_START BED_TEMP=[bed_temperature_initial_layer_single] EXTRUDER_TEMP=[nozzle_temperature_initial_layer] CHAMBER_TEMP=[chamber_temperature]
```

End G-code:

```
PRINT_END
; total layers count = [total_layer_count]
```

After layer change G-code (Orca: Layer change G-code):

```
SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}
```

Save the printer profile under a new name, so a profile update from QIDI does not
overwrite it.

## Other settings

- Host type: Klipper (via Moonraker), address of the printer.
- Thumbnails for the Q1 Pro screen: `150x150/PNG, 48x48/PNG`.

## Checking

After a print started from the new profile:

```sh
grep "Unknown command" ~/printer_data/logs/klippy.log | sort | uniq -c
```

Each command still listed comes from a field of the profile that was not replaced.
