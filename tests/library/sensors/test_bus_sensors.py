"""Sensors on I2C, SPI and 1-Wire, asked as a controller does and checked against datasheets."""

import pytest
from support.circuits import part

from kisim.library.sensors import barometer, onewire_thermometer, thermometer
from kisim.logic.bench import Bench, I2cMaster, OneWireMaster, SpiMaster
from kisim.logic.protocols.onewire import crc8, rom


def bench_of(kind, name, supply=3.3, **values):
    fields = {f"KiSim.{key}": str(value) for key, value in values.items()}
    return Bench(kind, {"KiSim.Part": name, **fields}, supply=supply)


# --- I2C thermometers


@pytest.mark.parametrize(
    ("name", "celsius", "expected"),
    [
        # The TMP102 datasheet's table, 12 bits at the top of 16
        ("TMP102", 125, 0x7D00), ("TMP102", 80, 0x5000), ("TMP102", 0.25, 0x0040),
        ("TMP102", 0, 0), ("TMP102", -0.25, 0xFFC0), ("TMP102", -25, 0xE700),
        # The LM75B's: 11 bits
        ("LM75B", 25, 0x1900), ("LM75B", 0.125, 0x0020),
        ("LM75B", -25, 0xE700), ("LM75B", -54.875, 0xC920), ("LM75C", 25.5, 0x1980),
    ],
)  # fmt: skip
def test_a_thermometers_register_is_the_datasheets(name, celsius, expected):
    bench = bench_of(thermometer.KIND, name, Temperature=celsius)
    assert I2cMaster(bench).registers(0x48, 0, 2) == expected.to_bytes(2, "big")


def test_only_its_own_address_answers_and_pins_set_it():
    bench = bench_of(thermometer.KIND, "LM75B")
    bus = I2cMaster(bench)
    assert [a for a in range(8, 120) if bus.write(a, [])] == [0x48]
    bench.drive("A0", True)
    bench.drive("A2", True)
    assert not bus.write(0x48, [0]) and bus.write(0x4D, [0])
    assert bus.read(0x4D, 2) == b"\x19\x00"


@pytest.mark.parametrize(
    ("net", "address"), [("GND", 0x48), ("V", 0x49), ("DATA", 0x4A), ("CLOCK", 0x4B)]
)
def test_one_address_pin_has_four_places(net, address):
    pins = [("1", "SCL", "CLOCK"), ("2", "GND", "GND"), ("3", "ALERT", None), ("4", "ADD0", net),
            ("5", "V+", "V"), ("6", "SDA", "DATA")]  # fmt: skip
    found = part("U1", "", {"Role": "thermometer", "Part": "TMP102"}, *pins)
    params = thermometer.KIND.params(found)
    model = thermometer.KIND.model(params)
    model.pins = thermometer.KIND.model_pins(params)
    model.pins["ADD0"].high = net == "V"
    assert model.address() == address


def test_a_thermometer_follows_and_shuts_down_and_warns():
    bench = bench_of(thermometer.KIND, "TMP102")
    bus = I2cMaster(bench)
    bench.pull_up("ALERT")
    bench.sense(temperature=30)
    assert bus.registers(0x48, 0, 2) == b"\x1e\x00"
    assert bus.registers(0x48, 1, 2) == b"\x60\xa0"
    bus.write(0x48, [1, 0x61, 0xA0])  # shut down
    bench.sense(temperature=40)
    assert bus.registers(0x48, 0, 2) == b"\x1e\x00"
    bus.write(0x48, [1, 0xE1, 0xA0])  # measure once
    assert bus.registers(0x48, 0, 2) == b"\x28\x00"
    bus.write(0x48, [1, 0x60, 0xA0])
    bus.write(0x48, [3, 0x32, 0x00])  # high limit 50, low limit 45
    bus.write(0x48, [2, 0x2D, 0x00])
    seen = []
    for celsius in (49, 50, 46, 44):
        bench.sense(temperature=celsius)
        seen.append(bench.high("ALERT"))
    assert seen == [True, False, False, True]


# --- BME280 and BMP280


def signed(low, high):
    value = low | high << 8
    return value - 0x10000 if value & 0x8000 else value


def compensate(constants, wet, data):
    """°C, Pa and % by the integer sums in the BME280 datasheet, section 4.2.3, from what a program
    reads: the registers from 0x88, from 0xE1, and from 0xF7."""
    t1 = constants[0] | constants[1] << 8
    t2, t3 = (signed(*constants[i : i + 2]) for i in (2, 4))
    p1 = constants[6] | constants[7] << 8
    p2, p3, p4, p5, p6, p7, p8, p9 = (signed(*constants[i : i + 2]) for i in range(8, 24, 2))
    adc_p = data[0] << 12 | data[1] << 4 | data[2] >> 4
    adc_t = data[3] << 12 | data[4] << 4 | data[5] >> 4

    a = (((adc_t >> 3) - (t1 << 1)) * t2) >> 11
    b = (((((adc_t >> 4) - t1) * ((adc_t >> 4) - t1)) >> 12) * t3) >> 14
    fine = a + b
    celsius = ((fine * 5 + 128) >> 8) / 100

    a = fine - 128000
    b = a * a * p6 + ((a * p5) << 17) + (p4 << 35)
    a = ((a * a * p3) >> 8) + ((a * p2) << 12)
    a = (((1 << 47) + a) * p1) >> 33
    p = (((1048576 - adc_p) << 31) - b) * 3125 // a
    a = (p9 * (p >> 13) * (p >> 13)) >> 25
    p = ((p + a + ((p8 * p) >> 19)) >> 8) + (p7 << 4)

    if wet is None:
        return celsius, p / 256, None
    h1, h2, h3, h6 = constants[25], signed(wet[0], wet[1]), wet[2], wet[6]
    h4, h5 = wet[3] << 4 | wet[4] & 15, wet[5] << 4 | wet[4] >> 4
    adc_h = data[6] << 8 | data[7]
    v = fine - 76800
    v = (((adc_h << 14) - (h4 << 20) - h5 * v + 16384) >> 15) * (
        ((((((v * h6) >> 10) * (((v * h3) >> 11) + 32768)) >> 10) + 2097152) * h2 + 8192) >> 14
    )
    v -= (((v >> 15) * (v >> 15)) >> 7) * h1 >> 4
    return celsius, p / 256, (min(max(v, 0), 419430400) >> 12) / 1024


def bosch(bench):
    """Reading and writing registers, over I2C."""
    bus = I2cMaster(bench, "SDI", "SCK")
    bench.drive("CSB", True)
    return lambda first, count: bus.registers(0x76, first, count), lambda *d: bus.write(0x76, d)


@pytest.mark.parametrize(
    "values", [(25, 1013, 50), (-20.5, 700, 5), (60, 1090, 95), (0, 300, 0), (85, 1100, 100)]
)
def test_a_bme280_reads_as_the_datasheet_works_it_out(values):
    celsius, hectopascals, percent = values
    bench = bench_of(barometer.KIND, "BME280", Temperature=celsius, Pressure=hectopascals,
                     Humidity=percent)  # fmt: skip
    read, write = bosch(bench)
    assert read(0xD0, 1) == b"\x60"
    write(0xF2, 1, 0xF4, 0x27)  # two registers in one go; each value once, over and over
    bench.run(0.05)
    result = compensate(read(0x88, 26), read(0xE1, 7), read(0xF7, 8))
    assert result[0] == pytest.approx(celsius, abs=0.011)
    assert result[1] == pytest.approx(hectopascals * 100, abs=5)
    assert result[2] == pytest.approx(percent, abs=0.1)


def test_a_bmp280_has_no_humidity():
    bench = bench_of(barometer.KIND, "BMP280", Pressure=900)
    read, write = bosch(bench)
    assert read(0xD0, 1) == b"\x58"
    write(0xF4, 0x27)
    bench.run(0.05)
    assert compensate(read(0x88, 26), None, read(0xF7, 6))[1] == pytest.approx(90000, abs=5)
    assert [q.name for q in bench.params["quantities"]] == ["temperature", "pressure"]


def test_a_bme280_measures_when_asked_and_takes_its_time():
    bench = bench_of(barometer.KIND, "BME280")
    read, write = bosch(bench)
    assert read(0xF7, 8) == b"\x80\x00\x00\x80\x00\x00\x80\x00"  # nothing measured yet
    write(0xF4, 0xB5)  # 16 times each, once
    assert read(0xF3, 1) == b"\x08" and read(0xF7, 1) == b"\x80"
    bench.run(0.07)
    assert read(0xF3, 1) == b"\x00" and read(0xF4, 1) == b"\xb4"
    first = read(0xF7, 8)
    assert first[6:] == b"\x80\x00"  # humidity was never turned on
    bench.sense(temperature=50)
    bench.run(0.2)
    assert read(0xF7, 8) == first  # asleep
    write(0xE0, 0xB6)  # reset
    assert read(0xF7, 1) == b"\x80" and read(0xF4, 1) == b"\x00"


@pytest.mark.parametrize("mode", [0, 3])
def test_a_bme280_speaks_spi_once_it_is_selected(mode):
    bench = bench_of(barometer.KIND, "BME280", Temperature=30)
    spi = SpiMaster(bench, "CSB", "SCK", "SDI", "SDO", mode=mode)
    assert spi.transfer([0xD0, 0])[1] == 0x60
    spi.transfer([0x72, 1, 0x74, 0x27])  # registers to write have their top bit low
    bench.run(0.05)
    assert spi.transfer([0xF2, 0, 0, 0])[1] == 1
    constants, wet = spi.transfer([0x88] + [0] * 26)[1:], spi.transfer([0xE1] + [0] * 7)[1:]
    result = compensate(constants, wet, spi.transfer([0xF7] + [0] * 8)[1:])
    assert result == pytest.approx((30, 101300, 50), rel=2e-3)
    bench.release("SDO")
    bench.drive("CSB", True)
    assert not I2cMaster(bench, "SDI", "SCK").write(0x76, [])  # until its power is off


# --- 1-Wire


def test_a_numbers_checksum_is_the_makers():
    # Maxim's application note 27: family 02, serial 00 00 00 01 B8 1C
    assert crc8(bytes.fromhex("021CB801000000")) == 0xA2
    assert rom(0x28, 1)[-1] == crc8(rom(0x28, 1)[:7])


@pytest.mark.parametrize(
    ("celsius", "expected"),
    [(125, 0x07D0), (85, 0x0550), (25.0625, 0x0191), (0.5, 0x0008), (0, 0),
     (-0.5, 0xFFF8), (-25.0625, 0xFE6F), (-55, 0xFC90)],
)  # fmt: skip
def test_a_ds18b20s_reading_is_the_datasheets(celsius, expected):
    bench = bench_of(onewire_thermometer.KIND, "DS18B20", supply=5.0, Temperature=celsius)
    wire = OneWireMaster(bench)

    def scratchpad():
        assert wire.reset()
        wire.put(0xCC, 0xBE)
        data = wire.get(9)
        assert crc8(data[:8]) == data[8]
        return data

    assert scratchpad()[:2] == b"\x50\x05"  # 85 °C until it has measured
    wire.reset()
    wire.put(0xCC, 0x44)
    assert wire.get_bit() == 0  # busy
    bench.run(0.74)
    assert wire.get_bit() == 0
    bench.run(0.01)
    assert wire.get_bit() == 1
    assert int.from_bytes(scratchpad()[:2], "little") == expected


def test_fewer_bits_are_quicker_and_can_be_kept():
    bench = bench_of(onewire_thermometer.KIND, "DS18B20", supply=5.0, Temperature=20.9375)
    wire = OneWireMaster(bench)
    wire.reset()
    wire.put(0xCC, 0x4E, 30, 10, 0x1F)  # alarms at 30 and 10, 9 bits
    wire.reset()
    wire.put(0xCC, 0x44)
    bench.run(0.095)
    assert wire.get_bit() == 1
    wire.reset()
    wire.put(0xCC, 0xBE)
    assert wire.get(5) == bytes([0x48, 0x01, 30, 10, 0x1F])  # 20.5
    wire.reset()
    wire.put(0xCC, 0x48)  # keep them, then change them and call them back
    bench.run(0.02)
    wire.reset()
    wire.put(0xCC, 0x4E, 1, 2, 0x7F)
    wire.reset()
    wire.put(0xCC, 0xB8)
    wire.reset()
    wire.put(0xCC, 0xBE)
    assert wire.get(5)[2:] == bytes([30, 10, 0x1F])


def test_a_ds18b20_says_its_number_and_answers_only_to_it():
    bench = bench_of(onewire_thermometer.KIND, "DS18B20", supply=5.0)
    wire = OneWireMaster(bench)
    wire.reset()
    wire.put(0x33)
    number = wire.get(8)
    assert number == bench.params["rom"] and number[0] == 0x28
    wire.put(0xBE)  # and then takes a command
    assert wire.get(2) == b"\x50\x05"
    wire.reset()
    wire.put(0x55, *number, 0xBE)
    assert wire.get(2) == b"\x50\x05"
    wire.reset()
    wire.put(0x55, *number[:7], number[7] ^ 1, 0xBE)
    assert wire.get(2) == b"\xff\xff"


def test_a_search_finds_it_bit_by_bit():
    bench = bench_of(onewire_thermometer.KIND, "DS1822", supply=5.0)
    wire = OneWireMaster(bench)
    wire.reset()
    wire.put(0xF0)
    bits = []
    for _ in range(64):
        bit, opposite = wire.get_bit(), wire.get_bit()
        assert bit != opposite
        bits.append(bit)
        wire.put_bit(bit)
    found = bytes(sum(b << i for i, b in enumerate(bits[n : n + 8])) for n in range(0, 64, 8))
    assert found == bench.params["rom"] and found[0] == 0x22
    wire.reset()
    wire.put(0xF0)
    wire.get_bit(), wire.get_bit(), wire.put_bit(1 - bits[0])  # another device is meant
    assert (wire.get_bit(), wire.get_bit()) == (1, 1)
