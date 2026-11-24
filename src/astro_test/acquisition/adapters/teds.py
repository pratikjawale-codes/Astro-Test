"""Transducer Electronic Data Sheet (TEDS, IEEE 1451.4) parser and metadata serializer.

Governing Specifications:
- Master Specification v2.0, Section 9.3 (Smart Transducer Interfaces)
- SEN-06 (TEDS Support & Raw Payload Preservation)
- IEEE 1451.4-2004 (Mixed-Mode Communication Protocols and TEDS Formats)

Implements:
- Basic TEDS parser (64-bit / 8-byte header: Manufacturer ID, Model, Version, Serial Number, Checksum)
- Standard Template parsers:
  - Template 25: Accelerometer / Dynamic IEPE Vibration
  - Template 27: Resistance Temperature Detector (RTD PT100)
  - Template 28: Thermocouple (Types J, K, T)
  - Template 33: Strain Gauge / Wheatstone Bridge
  - Template 35: Pressure Transducer
- TEDSPayload: Immutable container preserving raw bytes, parser version, and cryptographic SHA-256 hash
- Seamless bridge to SensorContract (SEN-01, SEN-02).
"""

import hashlib
import struct
from pathlib import Path
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from astro_test.contracts.sensor import BridgeTopology, SensorContract


class TEDSPayload(BaseModel):
    """
    Immutable parsed Transducer Electronic Data Sheet payload.
    Guarantees 100% preservation of raw binary payload and parser version (SEN-06).
    """
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    raw_bytes: bytes = Field(..., description="Original unparsed binary TEDS byte stream")
    raw_payload_hex: str = Field(..., description="Hexadecimal representation of raw TEDS payload")
    parser_version: str = Field(default="IEEE-1451.4-2004", description="TEDS parsing specification version")
    manufacturer_id: int = Field(..., ge=0, le=16383, description="14-bit IEEE manufacturer code")
    model_number: int = Field(..., ge=0, le=32767, description="15-bit model number")
    version_letter: str = Field(..., description="Transducer version letter ('A', 'B', 'C', 'D')")
    version_number: int = Field(..., ge=0, le=7, description="3-bit revision number")
    serial_number: int = Field(..., ge=0, le=16777215, description="24-bit transducer serial number")
    checksum_valid: bool = Field(..., description="True if 6-bit IEEE checksum verified")
    template_id: int | None = Field(default=None, description="Standard IEEE 1451.4 template identifier")
    template_name: str | None = Field(default=None, description="Template descriptor name")
    properties: dict[str, Any] = Field(default_factory=dict, description="Parsed template engineering properties")
    payload_sha256: str = Field(..., description="Cryptographic SHA-256 digest of raw payload")

    def to_sensor_contract(self, sensor_id: str | None = None) -> SensorContract:
        """
        Converts TEDS metadata into a verified, traceable SensorContract (SEN-01, SEN-02).
        """
        sid = sensor_id or f"SENSOR-TEDS-{self.manufacturer_id}-{self.serial_number}"
        model_name = f"TEDS-Model-{self.model_number}"
        sn_str = f"SN-{self.serial_number}"

        props = self.properties
        temp_id = self.template_id

        if temp_id == 25:  # Accelerometer / IEPE
            s_type = "IEPE"
            min_r = float(props.get("min_range", -500.0))
            max_r = float(props.get("max_range", 500.0))
            unit = "g"
            sens = float(props.get("sensitivity", 100.0))
            wiring = "2-WIRE"
            bridge = None
            cjc = None
        elif temp_id == 27:  # RTD
            s_type = "RTD_PT100"
            min_r = float(props.get("min_range", -200.0))
            max_r = float(props.get("max_range", 600.0))
            unit = "degC"
            sens = float(props.get("alpha", 0.00385))
            wiring = props.get("wiring_config", "4-WIRE")
            bridge = None
            cjc = None
        elif temp_id == 28:  # Thermocouple
            tc_type = props.get("tc_type", "K")
            s_type = f"THERMOCOUPLE_{tc_type}"
            min_r = -200.0
            max_r = 1250.0
            unit = "degC"
            sens = 41.276
            wiring = "2-WIRE"
            bridge = None
            cjc = "INTERNAL"
        elif temp_id == 33:  # Strain Gauge
            s_type = "STRAIN_FULL_BRIDGE"
            min_r = -5000.0
            max_r = 5000.0
            unit = "microstrain"
            sens = float(props.get("gauge_factor", 2.0))
            wiring = "FULL_BRIDGE"
            bridge = BridgeTopology.FULL_BRIDGE
            cjc = None
        elif temp_id == 35:  # Pressure
            s_type = "PIEZORESISTIVE"
            min_r = float(props.get("min_range", 0.0))
            max_r = float(props.get("max_range", 10000.0))
            unit = "kPa"
            sens = float(props.get("sensitivity_mv_per_v", 10.0))
            wiring = "4-WIRE"
            bridge = None
            cjc = None
        else:
            s_type = "VOLTAGE"
            min_r = -10.0
            max_r = 10.0
            unit = "V"
            sens = 1.0
            wiring = "DIFFERENTIAL"
            bridge = None
            cjc = None

        return SensorContract(
            sensor_id=sid,
            model=model_name,
            serial_number=sn_str,
            sensor_type=s_type,
            min_range=min_r,
            max_range=max_r,
            range_unit=unit,
            sensitivity=sens,
            excitation_voltage_v=float(props.get("excitation_volts", 5.0)) if "excitation_volts" in props else None,
            wiring_configuration=wiring,
            bridge_configuration=bridge,
            cjc_compensation_type=cjc,
            evidence_notes=f"Auto-discovered via IEEE 1451.4 TEDS (Template {temp_id}); SHA-256: {self.payload_sha256[:16]}",
            active_calibration_id=f"CAL-TEDS-{self.serial_number}",
        )

    def dump_to_file(self, file_path: Path | str) -> Path:
        """
        Exports raw TEDS byte stream to a binary file (.bin / .ted) for interchange (SEN-06).
        """
        p = Path(file_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(self.raw_bytes)
        return p


class TEDSParser:
    """
    Standard IEEE 1451.4 binary parser and encoder.
    Handles 64-bit Basic TEDS and Templates 25, 27, 28, 33, 35.
    """

    @classmethod
    def compute_basic_checksum(cls, data_64bit_int: int) -> int:
        """
        Computes 6-bit checksum for 64-bit IEEE 1451.4 Basic TEDS.
        Sums each of the 6-bit fields modulo 64.
        """
        temp = data_64bit_int >> 6  # Exclude checksum bits (lowest 6 bits)
        total = 0
        for _ in range(9):  # 54 bits / 6 bits = 9 fields
            total += (temp & 0x3F)
            temp >>= 6
        return total & 0x3F

    @classmethod
    def parse_basic_teds(cls, raw_bytes: bytes) -> dict[str, Any]:
        """
        Parses 8-byte (64-bit) Basic TEDS block:
        - Bits 0..13 (14 bits): Manufacturer ID
        - Bits 14..28 (15 bits): Model Number
        - Bits 29..30 (2 bits): Version Letter ('A', 'B', 'C', 'D')
        - Bits 31..33 (3 bits): Version Number (0-7)
        - Bits 34..57 (24 bits): Serial Number (0 to 16,777,215)
        - Bits 58..63 (6 bits): Checksum
        """
        if len(raw_bytes) < 8:
            raise ValueError(f"TEDS basic block requires at least 8 bytes (got {len(raw_bytes)})")

        val_64 = struct.unpack(">Q", raw_bytes[:8])[0]

        checksum = val_64 & 0x3F
        serial_number = (val_64 >> 6) & 0xFFFFFF
        version_number = (val_64 >> 30) & 0x07
        version_letter_idx = (val_64 >> 33) & 0x03
        version_letter = chr(ord('A') + version_letter_idx)
        model_number = (val_64 >> 35) & 0x7FFF
        manufacturer_id = (val_64 >> 50) & 0x3FFF

        computed_cs = cls.compute_basic_checksum(val_64)
        checksum_valid = (checksum == computed_cs)

        return {
            "manufacturer_id": manufacturer_id,
            "model_number": model_number,
            "version_letter": version_letter,
            "version_number": version_number,
            "serial_number": serial_number,
            "checksum": checksum,
            "checksum_valid": checksum_valid,
        }

    @classmethod
    def encode_basic_teds(
        cls,
        manufacturer_id: int,
        model_number: int,
        version_letter: str = "A",
        version_number: int = 1,
        serial_number: int = 1001,
    ) -> bytes:
        """
        Encodes parameters into a compliant 64-bit Basic TEDS binary payload with valid checksum.
        """
        m_id = manufacturer_id & 0x3FFF
        mod_num = model_number & 0x7FFF
        v_let = (ord(version_letter.upper()) - ord('A')) & 0x03
        v_num = version_number & 0x07
        s_num = serial_number & 0xFFFFFF

        val_no_cs = (
            (m_id << 50)
            | (mod_num << 35)
            | (v_let << 33)
            | (v_num << 30)
            | (s_num << 6)
        )
        cs = cls.compute_basic_checksum(val_no_cs)
        val_64 = val_no_cs | cs

        return struct.pack(">Q", val_64)

    @classmethod
    def parse_template(cls, template_bytes: bytes) -> tuple[int, str, dict[str, Any]]:
        """
        Parses standard IEEE 1451.4 templates.
        Byte 0 defines template ID.
        """
        if not template_bytes:
            return 0, "No Template", {}

        template_id = template_bytes[0]

        if template_id == 25:
            # Template 25: Accelerometer / Dynamic Vibration
            # [template_id: uint8, sensitivity_mv: float32, min_range_g: float32, max_range_g: float32]
            name = "IEEE 1451.4 Template 25 (Accelerometer)"
            if len(template_bytes) >= 13:
                sens, min_r, max_r = struct.unpack(">fff", template_bytes[1:13])
                props = {"sensitivity": sens, "min_range": min_r, "max_range": max_r, "unit": "g"}
            else:
                props = {"sensitivity": 100.0, "min_range": -50.0, "max_range": 50.0, "unit": "g"}
            return 25, name, props

        elif template_id == 27:
            # Template 27: RTD PT100
            name = "IEEE 1451.4 Template 27 (RTD Temperature)"
            if len(template_bytes) >= 9:
                r0, alpha = struct.unpack(">ff", template_bytes[1:9])
                props = {"r0": r0, "alpha": alpha, "wiring_config": "4-WIRE", "unit": "degC"}
            else:
                props = {"r0": 100.0, "alpha": 0.00385, "wiring_config": "4-WIRE", "unit": "degC"}
            return 27, name, props

        elif template_id == 28:
            # Template 28: Thermocouple
            name = "IEEE 1451.4 Template 28 (Thermocouple)"
            tc_type_code = template_bytes[1] if len(template_bytes) > 1 else 0
            tc_map = {0: "K", 1: "J", 2: "T", 3: "E", 4: "N"}
            props = {"tc_type": tc_map.get(tc_type_code, "K"), "cjc_required": True, "unit": "degC"}
            return 28, name, props

        elif template_id == 33:
            # Template 33: Strain Gauge / Bridge
            name = "IEEE 1451.4 Template 33 (Bridge / Strain)"
            if len(template_bytes) >= 9:
                rg, gf = struct.unpack(">ff", template_bytes[1:9])
                props = {"nominal_resistance": rg, "gauge_factor": gf, "bridge_type": "FULL_BRIDGE", "unit": "strain"}
            else:
                props = {"nominal_resistance": 350.0, "gauge_factor": 2.0, "bridge_type": "FULL_BRIDGE", "unit": "strain"}
            return 33, name, props

        elif template_id == 35:
            # Template 35: Pressure Transducer
            name = "IEEE 1451.4 Template 35 (Pressure Transducer)"
            if len(template_bytes) >= 9:
                min_p, max_p = struct.unpack(">ff", template_bytes[1:9])
                props = {"min_range": min_p, "max_range": max_p, "sensitivity_mv_per_v": 10.0, "unit": "kPa"}
            else:
                props = {"min_range": 0.0, "max_range": 10000.0, "sensitivity_mv_per_v": 10.0, "unit": "kPa"}
            return 35, name, props

        else:
            return template_id, f"Custom Template {template_id}", {"raw_hex": template_bytes.hex()}

    @classmethod
    def parse(cls, raw_bytes: bytes) -> TEDSPayload:
        """
        Parses full TEDS byte payload (Basic TEDS + Optional Template).
        Calculates cryptographic SHA-256 and preserves raw payload (SEN-06).
        """
        basic = cls.parse_basic_teds(raw_bytes)
        sha256_hash = hashlib.sha256(raw_bytes).hexdigest()

        template_id = None
        template_name = None
        properties = {}

        if len(raw_bytes) > 8:
            template_id, template_name, properties = cls.parse_template(raw_bytes[8:])

        return TEDSPayload(
            raw_bytes=raw_bytes,
            raw_payload_hex=raw_bytes.hex(),
            parser_version="IEEE-1451.4-2004",
            manufacturer_id=basic["manufacturer_id"],
            model_number=basic["model_number"],
            version_letter=basic["version_letter"],
            version_number=basic["version_number"],
            serial_number=basic["serial_number"],
            checksum_valid=basic["checksum_valid"],
            template_id=template_id,
            template_name=template_name,
            properties=properties,
            payload_sha256=sha256_hash,
        )

    @classmethod
    def encode_template_25(cls, sensitivity: float, min_range: float, max_range: float) -> bytes:
        """Helper generating Template 25 accelerometer payload."""
        return struct.pack(">Bfff", 25, float(sensitivity), float(min_range), float(max_range))

    @classmethod
    def encode_template_27(cls, r0: float = 100.0, alpha: float = 0.00385) -> bytes:
        """Helper generating Template 27 RTD payload."""
        return struct.pack(">Bff", 27, float(r0), float(alpha))

    @classmethod
    def encode_template_28(cls, tc_type: str = "K") -> bytes:
        """Helper generating Template 28 Thermocouple payload."""
        tc_map_inv = {"K": 0, "J": 1, "T": 2, "E": 3, "N": 4}
        tc_code = tc_map_inv.get(tc_type.upper(), 0)
        return struct.pack(">BB", 28, tc_code)

    @classmethod
    def encode_template_33(cls, nominal_resistance: float = 350.0, gauge_factor: float = 2.0) -> bytes:
        """Helper generating Template 33 Strain Gauge payload."""
        return struct.pack(">Bff", 33, float(nominal_resistance), float(gauge_factor))

    @classmethod
    def encode_template_35(cls, min_range: float = 0.0, max_range: float = 10000.0) -> bytes:
        """Helper generating Template 35 Pressure Transducer payload."""
        return struct.pack(">Bff", 35, float(min_range), float(max_range))

    @classmethod
    def load_from_file(cls, file_path: Path | str) -> TEDSPayload:
        """
        Loads and parses a virtual TEDS binary file (.bin / .ted) from disk.
        """
        p = Path(file_path)
        if not p.exists():
            raise FileNotFoundError(f"TEDS file not found: {p}")
        raw = p.read_bytes()
        if len(raw) < 8:
            raise ValueError(f"Invalid TEDS file: size {len(raw)} bytes is smaller than 8-byte minimum header.")
        return cls.parse(raw)
