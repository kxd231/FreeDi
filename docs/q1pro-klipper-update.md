# Q1 Pro: reflashing the MCUs after a Klipper update

After some Klipper updates the host and MCU protocols no longer match and Klipper
stops with "MCU Protocol error". Then both MCUs (mainboard and toolhead) need firmware
built from the same Klipper checkout.

This fork works with Klipper before and after commit `21ad5d82` (2026-05-25, part of
0.14.0): `auto_z_offset.py` picks the matching implementation itself.

Sources: [FreeDi wiki: Updating Klipper](https://freedi-wiki.github.io/pages/addons-updates/stay-uptodate/klipper-update/),
upstream issues [#531](https://github.com/Phil1988/FreeDi/issues/531) (baud rates) and
[#563](https://github.com/Phil1988/FreeDi/issues/563) (`.bin`, not `.uf2`).

## Before you start

- Do not do this during a print.
- pyserial: Klipper's `requirements.txt` pins `pyserial==3.4`, FreeDi needs 3.5
  ([#536](https://github.com/Phil1988/FreeDi/issues/536)). `FreeDi.service` now
  reinstalls 3.5 before every start, so the screen comes back by itself after the update.
- The firmware shipped with FreeDi stays in
  `~/FreeDi/mainboard_and_toolhead_firmwares/` as a way back (see the end of this page).

Keep the two `menuconfig` configurations in separate files, so building one MCU
never overwrites the settings of the other:

```sh
cd ~/klipper
make menuconfig KCONFIG_CONFIG=config.q1_mainboard
make menuconfig KCONFIG_CONFIG=config.q1_toolhead
```

## Mainboard (STM32F401)

`menuconfig`:

| Option | Value |
|---|---|
| Enable extra low-level configuration options | on |
| Micro-controller Architecture | STMicroelectronics STM32 |
| Processor model | STM32F401 |
| Bootloader offset | 32KiB bootloader |
| Clock Reference | 8 MHz crystal |
| Communication interface | Serial (on USART1 PA10/PA9) |
| Baud rate for serial port | 500000 |

Build and flash (a FAT32 microSD card must stay in the mainboard slot):

```sh
cd ~/klipper
make clean KCONFIG_CONFIG=config.q1_mainboard
make -j4 KCONFIG_CONFIG=config.q1_mainboard
cp out/klipper.bin out/qd_mcu.bin

sudo systemctl stop klipper
~/klipper/scripts/flash-sdcard.sh -b 500000 -f ~/klipper/out/qd_mcu.bin /dev/ttyS0 qidi-q1-pro
```

`-b 500000` is required: the script defaults to 250000, FreeDi's mainboard firmware
runs at 500000, and without it the script ends with "Unable to connect to MCU".
If the SD card part is slow or fails, `-s` switches SPI to 4 MHz.

Without the script: copy `qd_mcu.bin` to a FAT32 microSD card, power the printer
off for 30 s, insert the card, power on and wait a minute.

## Toolhead (RP2040, Katapult)

`menuconfig`:

| Option | Value |
|---|---|
| Enable extra low-level configuration options | on |
| Micro-controller Architecture | Raspberry Pi RP2040/RP235x |
| Processor model | rp2040 |
| Bootloader offset | 16KiB bootloader |
| Communication Interface | UART0 on GPIO0/GPIO1 |
| Baud rate for serial port | 500000 |
| Optimize stepper code for 'step on both edges' | on |

With a bootloader offset the build produces `out/klipper.bin`, not `klipper.uf2` (#563).

```sh
cd ~/klipper
make clean KCONFIG_CONFIG=config.q1_toolhead
make -j4 KCONFIG_CONFIG=config.q1_toolhead
sudo systemctl stop klipper
```

Klipper on the toolhead runs at 500000, Katapult at 250000. Either in two steps with
Katapult's own tool:

```sh
python3 ~/katapult/scripts/flashtool.py -d /dev/ttyS2 -b 500000 -r
python3 ~/katapult/scripts/flashtool.py -d /dev/ttyS2 -b 250000 -f ~/klipper/out/klipper.bin
```

or in one step with the copy in this repository (`--request-baud`, upstream PR #562):

```sh
python3 ~/FreeDi/helpers/flashtool.py -d /dev/ttyS2 -R 500000 -b 250000 -f ~/klipper/out/klipper.bin
```

A plain `flashtool.py -d /dev/ttyS2 -f ...` ends with
`Error sending command [CONNECT] to Device`.

## Finish

```sh
sudo systemctl start klipper
```

If Mainsail still reports an MCU to update, reboot the printer once and check which
one. Both MCUs must come from the same Klipper version.

## Way back

Klipper must be back on the version the files were built for (FreeDi's `v0.13.0-154`):

```sh
sudo systemctl stop klipper
python3 ~/FreeDi/helpers/flashtool.py -d /dev/ttyS2 -R 500000 -b 250000 \
    -f ~/FreeDi/mainboard_and_toolhead_firmwares/v0.13.0-154/Toolhead_Q1_klipper.bin
```

The mainboard file from the same folder is flashed as above (`flash-sdcard.sh` or microSD).
